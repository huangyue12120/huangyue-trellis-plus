from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from agent_memory.diagnostics import HookDiagnostic
from agent_memory.workflow_trace import (
    MAX_BYTES, MAX_RUNS, WorkflowTrace, TraceSpan, body_hash, main, trace_report, traced_memory_main,
)


class WorkflowTraceCases(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="workflow-trace-")
        self.root = Path(self.temporary.name)
        self.store = self.root / "store"
        self.run = str(uuid.uuid4())
        self.environment = patch.dict(os.environ, {
            "AGENT_MEMORY_TRACE_STORE": str(self.store),
            "AGENT_MEMORY_TRACE": "1",
            "AGENT_MEMORY_TRACE_RUN_ID": self.run,
            "AGENT_MEMORY_TRACE_TASK_ID": "synthetic-task",
        })
        self.environment.start()
        self.previous = os.environ.pop("AGENT_MEMORY_TRACE_PARENT_ID", None)

    def tearDown(self) -> None:
        self.environment.stop()
        self.temporary.cleanup()

    def events(self) -> list[dict]:
        return [json.loads(line) for line in (self.store / "workflow-traces" / self.run / "events.jsonl").read_text().splitlines()]

    def command(self, *arguments: str) -> int:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return main(["--store", str(self.store), *arguments])

    def test_nested_parent_terminal_and_nonzero_timeout(self) -> None:
        with TraceSpan("task", "task.current") as parent:
            with TraceSpan("tool", "tool.invoke", attempt=2) as child:
                child.result = 3
            self.assertEqual(os.environ["AGENT_MEMORY_TRACE_PARENT_ID"], parent.event_id)
        self.assertNotIn("AGENT_MEMORY_TRACE_PARENT_ID", os.environ)
        records = self.events()
        self.assertIsNone(records[0]["parent_event_id"])
        self.assertIsNone(records[-1]["parent_event_id"])
        self.assertEqual(records[1]["parent_event_id"], parent.event_id)
        self.assertEqual(records[2]["parent_event_id"], parent.event_id)
        self.assertEqual(records[2]["reason_code"], "nonzero_exit")
        self.assertEqual(records[2]["attempt"], 2)
        self.assertEqual(child.event_id, records[2]["event_id"])
        with self.assertRaises(subprocess.TimeoutExpired):
            with TraceSpan("agent", "agent.invoke"):
                raise subprocess.TimeoutExpired("synthetic", 0.01)
        self.assertEqual(self.events()[-1]["reason_code"], "timeout")
        self.assertEqual([entry["sequence"] for entry in self.events()], list(range(1, 7)))
        self.assertNotEqual(records[0]["scope_hashes"]["task"], body_hash("unknown"))

    def test_writer_failure_and_unlock_never_break_business_or_parent_restore(self) -> None:
        with patch.object(Path, "rmdir", side_effect=OSError("synthetic")):
            self.assertTrue(WorkflowTrace.from_environment().emit("hook", "host.boundary", "unknown"))
        (self.store / "workflow-traces" / ".write-lock").rmdir()
        with TraceSpan("tool", "tool.invoke") as span:
            with patch.object(WorkflowTrace, "emit", side_effect=RuntimeError("synthetic")):
                span.__exit__(None, None, None)
            self.assertNotIn("AGENT_MEMORY_TRACE_PARENT_ID", os.environ)
        with patch.object(WorkflowTrace, "emit", side_effect=RuntimeError("synthetic")):
            with TraceSpan("tool", "tool.invoke"):
                self.assertNotIn("AGENT_MEMORY_TRACE_PARENT_ID", os.environ)

    def test_cli_timeout_kills_descendants_before_they_write(self) -> None:
        marker = self.root / "descendant-survived"
        ready = self.root / "descendant-ready"
        descendant = (
            f"from pathlib import Path; import time; Path({str(ready)!r}).touch(); "
            f"time.sleep(0.7); Path({str(marker)!r}).touch()"
        )
        parent = (
            f"import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', {descendant!r}]); "
            "time.sleep(10)"
        )
        started = time.monotonic()
        self.assertEqual(self.command("run", "--component", "agent", "--timeout", "0.4",
                                      "--", sys.executable, "-c", parent), 1)
        self.assertLess(time.monotonic() - started, 3)
        self.assertTrue(ready.exists())
        time.sleep(0.8)
        self.assertFalse(marker.exists())
        self.assertEqual(self.events()[-1]["reason_code"], "timeout")

    def test_disabled_unknown_schema_and_in_tree_store_do_not_write(self) -> None:
        os.environ["AGENT_MEMORY_TRACE"] = "0"
        self.assertIsNone(WorkflowTrace.from_environment())
        self.assertFalse(self.store.exists())
        os.environ.pop("AGENT_MEMORY_TRACE")
        self.assertIsNone(WorkflowTrace.from_environment())
        self.assertFalse(self.store.exists())
        self.assertEqual(self.command("enable"), 0)
        base = self.store / "workflow-traces"
        config = json.loads((base / "config.json").read_text())
        config["schema_version"] = 99
        (base / "config.json").write_text(json.dumps(config))
        os.environ["AGENT_MEMORY_TRACE"] = "1"
        self.assertIsNone(WorkflowTrace.from_environment())
        os.environ["AGENT_MEMORY_TRACE_STORE"] = str(Path.cwd() / "should-not-create-trace")
        self.assertIsNone(WorkflowTrace.from_environment())
        self.assertFalse((Path.cwd() / "should-not-create-trace").exists())

    def test_max_runs_is_enforced_by_writer_and_max_bytes_never_grows(self) -> None:
        for unused in range(MAX_RUNS):
            trace = WorkflowTrace(self.store / "workflow-traces", str(uuid.uuid4()))
            self.assertTrue(trace.emit("hook", "host.boundary", "unknown"))
        trace = WorkflowTrace.from_environment()
        self.assertFalse(trace.emit("hook", "host.boundary", "unknown"))
        base = self.store / "workflow-traces"
        self.assertEqual(len([child for child in base.iterdir() if child.is_dir()]), MAX_RUNS)
        first = next(base.iterdir())
        filename = first / "events.jsonl"
        filename.write_bytes(b" " * MAX_BYTES)
        self.assertFalse(WorkflowTrace(base, first.name).emit("hook", "host.boundary", "unknown"))
        self.assertEqual(filename.stat().st_size, MAX_BYTES)

    def test_reports_missing_terminal_observations_and_sanitizes_malformed_data(self) -> None:
        trace = WorkflowTrace.from_environment()
        trace.emit("agent", "agent.invoke", "started")
        self.assertEqual(trace_report(trace.base, trace.run_id)["outcomes"][0]["reason_code"], "missing_terminal")
        filename = trace.base / trace.run_id / "events.jsonl"
        for value in [[], "private sentinel", {"schema_version": 99}, {"schema_version": 1, "run_id": self.run, "event_id": []}]:
            filename.write_text(json.dumps(value) + "\n")
            result = trace_report(trace.base, trace.run_id)
            self.assertEqual(result["status"], "unknown")
            self.assertNotIn("private sentinel", json.dumps(result))
        filename.write_text(json.dumps({"schema_version": 1, "run_id": self.run, "event_id": str(uuid.uuid4()), "component": []}) + "\n")
        self.assertEqual(trace_report(trace.base, trace.run_id)["status"], "unknown")
        filename.write_bytes(b"\xff\n")
        self.assertEqual(trace_report(trace.base, trace.run_id)["reason_code"], "malformed_trace")
        filename.unlink()
        diagnostic = HookDiagnostic(self.root / "memory", {"hook_event_name": "PreCompact", "session_id": "synthetic"})
        for stage in ["store_initializing", "lock_pending", "lock_acquired", "capture_pending", "persisted", "complete"]:
            diagnostic.mark(stage)
        records = self.events()
        self.assertEqual(sum(record["status"] == "started" for record in records), 1)
        self.assertTrue(all(record["event_kind"] == "observation" for record in records[1:-1]))
        report = trace_report(trace.base, trace.run_id)
        self.assertFalse(any(entry["reason_code"] == "missing_terminal" for entry in report["outcomes"]))
        self.assertEqual(report["unknown_spans"], 0)
        self.assertGreater(report["unknown_observations"], 0)
        self.assertEqual(report["unknown"], report["unknown_observations"])
        self.assertTrue(all(entry["source"] == "observed" for entry in report["outcomes"]))
        trace.emit("skill", "host.boundary", "unknown", source="host_unavailable", event_kind="observation")
        unavailable = trace_report(trace.base, trace.run_id)
        self.assertEqual(unavailable["host_gaps"][0]["component"], "skill")
        self.assertEqual(unavailable["host_gaps"][0]["source"], "host_unavailable")
        self.assertEqual(unavailable["status"], "unknown")
        records[-1]["reason_code"] = "private sentinel"
        filename.write_text(json.dumps(records[-1]) + "\n")
        self.assertEqual(trace_report(trace.base, trace.run_id)["outcomes"][0]["reason_code"], "unknown")

    def test_hook_binding_and_other_workflow_boundaries_share_stable_scope(self) -> None:
        identifiers = {
            "AGENT_MEMORY_TRACE_SESSION_ID": "synthetic-session-关联",
            "AGENT_MEMORY_TRACE_PROJECT_ID": "synthetic-project",
            "AGENT_MEMORY_TRACE_WORKTREE_ID": "synthetic-worktree",
        }
        with patch.dict(os.environ, identifiers):
            trace = WorkflowTrace.from_environment()
            trace.emit("task", "task.current", "passed")
            diagnostic = HookDiagnostic(self.root / "memory", {"hook_event_name": "SessionStart", "session_id": identifiers["AGENT_MEMORY_TRACE_SESSION_ID"]})
            diagnostic.metadata.update({"project_id_hash": "different-bound-identity", "worktree_id_hash": "different-bound-identity"})
            with patch.dict(os.environ, {"AGENT_MEMORY_TRACE_PROJECT_ID": "changed-during-hook"}):
                diagnostic.mark("complete")
            trace.emit("memory", "memory.sync", "passed")
        scopes = [record["scope_hashes"] for record in self.events()]
        self.assertTrue(all(scope == scopes[0] for scope in scopes))
        self.assertEqual(scopes[0]["session"], body_hash(identifiers["AGENT_MEMORY_TRACE_SESSION_ID"]))
        self.assertEqual(scopes[0]["project"], body_hash(identifiers["AGENT_MEMORY_TRACE_PROJECT_ID"]))
        self.assertNotIn("synthetic-session", json.dumps(self.events()))

    def test_body_free_disable_cleanup_and_ownership_guards(self) -> None:
        self.assertEqual(self.command("enable"), 0)
        trace = WorkflowTrace.from_environment()
        self.assertTrue(trace.emit("hook", "host.boundary", "unknown", input_value={"secret": "PRIVATE_BODY_SENTINEL"}))
        filename = trace.base / self.run / "events.jsonl"
        self.assertNotIn("PRIVATE_BODY_SENTINEL", filename.read_text())
        self.assertEqual(self.command("disable"), 0)
        self.assertEqual(self.command("cleanup", "--run", self.run), 1)
        os.environ["AGENT_MEMORY_TRACE"] = "0"
        memory = self.store / "events.sqlite"
        memory.write_text("durable sentinel")
        self.assertEqual(self.command("cleanup", "--run", self.run), 0)
        self.assertEqual(memory.read_text(), "durable sentinel")
        self.assertFalse(filename.exists())
        victim = self.root / "victim"
        victim.mkdir()
        (trace.base / str(uuid.uuid4())).symlink_to(victim, target_is_directory=True)
        self.assertEqual(self.command("cleanup", "--keep", "0"), 1)
        self.assertTrue(victim.exists())
        self.assertEqual(self.command("cleanup", "--run", "../victim"), 1)

    def test_fifo_and_hardlinks_are_refused_without_reading_or_writing(self) -> None:
        base = self.store / "workflow-traces"
        base.mkdir(parents=True)
        filename = base / "config.json"
        os.mkfifo(filename)
        self.assertIsNone(WorkflowTrace.from_environment())
        filename.unlink()
        victim = self.root / "victim"
        victim.write_text("private sentinel")
        filename.hardlink_to(victim)
        self.assertIsNone(WorkflowTrace.from_environment())
        filename.unlink()
        directory = base / self.run
        directory.mkdir()
        (directory / "events.jsonl").hardlink_to(victim)
        self.assertFalse(WorkflowTrace.from_environment().emit("tool", "tool.invoke", "passed"))
        self.assertEqual(victim.read_text(), "private sentinel")

    def test_path_normalization_does_not_escape_or_follow_symlinks(self) -> None:
        outside = self.root / "external-store"
        escaped = Path(f"/tmp/..{Path.cwd().resolve()}")
        os.environ["AGENT_MEMORY_TRACE_STORE"] = str(escaped)
        self.assertIsNone(WorkflowTrace.from_environment())
        os.environ["AGENT_MEMORY_TRACE_STORE"] = str(outside)
        trace = WorkflowTrace.from_environment()
        self.assertIsNotNone(trace)
        self.assertTrue(trace.emit("hook", "host.boundary", "unknown"))
        symlink = self.root / "store-link"
        symlink.symlink_to(outside, target_is_directory=True)
        os.environ["AGENT_MEMORY_TRACE_STORE"] = str(symlink)
        self.assertIsNone(WorkflowTrace.from_environment())
        dangling = self.root / "dangling-store-link"
        dangling.symlink_to(self.root / "missing-store", target_is_directory=True)
        os.environ["AGENT_MEMORY_TRACE_STORE"] = str(dangling)
        self.assertIsNone(WorkflowTrace.from_environment())
        (self.root / "nested-link").symlink_to(self.root, target_is_directory=True)
        symlink_escape = self.root / "nested-link" / ".." / "external-store"
        os.environ["AGENT_MEMORY_TRACE_STORE"] = str(symlink_escape)
        self.assertIsNone(WorkflowTrace.from_environment())

    def test_memory_parser_values_and_help_are_not_misclassified(self) -> None:
        @traced_memory_main
        def fake_main(arguments: list[str]) -> int:
            return 0
        fake_main(["--store", "checkpoint", "--scope=capture", "sync"])
        self.assertEqual(self.events()[0]["operation"], "memory.sync")
        from agent_memory.__main__ import main as memory_main
        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                memory_main(["--help"])
        self.assertEqual(caught.exception.code, 0)
        self.assertEqual(self.events()[-1]["status"], "skipped")


if __name__ == "__main__":
    unittest.main()

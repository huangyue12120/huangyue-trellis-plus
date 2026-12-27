"""Independent Claude L1/L2 fixtures; subprocesses are not Claude host evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from agent_memory.claude import CLAUDE_EVENTS, CLAUDE_L3, ClaudeAdapter, claude_manifest
from agent_memory.claude_cli import bind, doctor, install, load
from agent_memory.contracts import EventEnvelope
from agent_memory.store import EventScope, MemoryStore, StoreError


def expect_error(operation, fragment: str) -> None:
    try:
        operation()
    except (StoreError, OSError, ValueError) as error:
        assert fragment in str(error), (fragment, str(error))
    else:
        raise AssertionError(f"expected refusal: {fragment}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence-dir")
    arguments = parser.parse_args()
    evidence = Path(arguments.evidence_dir or tempfile.mkdtemp(prefix="claude-fixture-evidence-")).resolve()
    evidence.mkdir(parents=True, exist_ok=True)
    if any(evidence.iterdir()):
        raise RuntimeError("evidence directory must be empty; preserve earlier runs")
    temporary = tempfile.TemporaryDirectory(prefix="claude project ' with spaces-")
    root = Path(temporary.name)
    scripts = Path(__import__("agent_memory").__file__).resolve().parent.parent
    shutil.copytree(scripts / "agent_memory", root / ".trellis/scripts/agent_memory", ignore=shutil.ignore_patterns("__pycache__"))
    task = root / ".trellis/tasks/example"
    task.mkdir(parents=True)
    (task / "task.json").write_text('{"id":"example","status":"in_progress"}\n', encoding="utf-8")
    (task / "prd.md").write_text("# Synthetic Claude fixture\n", encoding="utf-8")
    host = root / ".claude/settings.json"
    host.parent.mkdir(parents=True)
    unrelated = {"matcher": "*", "hooks": [{"type": "command", "command": "echo unrelated"}]}
    host.write_text(json.dumps({"hooks": {"Stop": [unrelated]}, "permissions": {"deny": ["Bash(rm:*)"]}}), encoding="utf-8")
    before_task = (task / "task.json").read_bytes()
    receipts = []
    commands = []
    cases = []

    def check(name: str) -> None:
        cases.append(name)

    def run(command: str, *extra: str, raw=None, exit_code: int = 0, wrapper: bool = False):
        argv = (
            [sys.executable, str(root / ".claude/hooks/agent-memory-claude.py")]
            if wrapper else
            [sys.executable, "-m", "agent_memory.claude_cli", command, "--worktree-root", str(root), *extra]
        )
        result = subprocess.run(
            argv, input=json.dumps(raw) if raw is not None else "", text=True,
            capture_output=True, cwd=evidence, env={**os.environ, "PYTHONPATH": str(root / ".trellis/scripts")},
            timeout=15,
        )
        index = len(commands)
        (evidence / f"command-{index:03}.stdout").write_text(result.stdout, encoding="utf-8")
        (evidence / f"command-{index:03}.stderr").write_text(result.stderr, encoding="utf-8")
        commands.append({"argv": argv, "exit": result.returncode, "pid_boundary": "fresh subprocess"})
        assert result.returncode == exit_code, (argv, result.stdout, result.stderr)
        if exit_code == 0:
            assert not result.stderr, result.stderr
        return json.loads(result.stdout) if result.stdout else {}

    try:
        result = install(root, "project", "worktree")
        assert result["status"] == "configured_not_host_verified"
        assert all(value == "not_verified" for value in result["l3"].values())
        after_install = host.read_bytes()
        assert not install(root, "project", "worktree")["backups"]
        assert host.read_bytes() == after_install
        settings = json.loads(after_install)
        assert settings["permissions"] == {"deny": ["Bash(rm:*)"]}
        assert unrelated in settings["hooks"]["Stop"]
        for name in CLAUDE_EVENTS:
            own = [handler for group in settings["hooks"][name] for handler in group["hooks"] if handler["command"] != "echo unrelated"]
            assert len(own) == 1
        check("opt_in_absolute_wrapper_idempotent_install_preserves_unrelated_hooks_trust_and_backup")
        expect_error(lambda: install(root, "wrong", "worktree"), "identity differs")
        expect_error(lambda: install(root, "project", "worktree", ".another-store"), "store differs")
        scope = EventScope("project", "worktree", "example", "session-a", "agent-a", "run-a")
        bind(root, "session-a", scope, ".trellis/tasks/example")
        assert bind(root, "session-a", scope, ".trellis/tasks/example")["backup"] is None
        config = load(root)
        config["collection"] = {"raw": "full"}
        (root / ".claude/agent-memory.json").write_text(json.dumps(config), encoding="utf-8")
        store = MemoryStore(root / ".agent-memory")
        adapter = ClaudeAdapter(store, scope, root, {"raw": "full"})

        def raw(name: str, **fields):
            return {"hook_event_name": name, "session_id": scope.session_id, "cwd": str(root), **fields}

        for source in ("startup", "resume", "clear", "compact"):
            event = raw("SessionStart", source=source, event_id=f"start-{source}")
            output = run("hook", raw=event, wrapper=True)
            assert set(output) == {"hookSpecificOutput"}
            assert output["hookSpecificOutput"]["hookEventName"] == "SessionStart"
            text = output["hookSpecificOutput"]["additionalContext"]
            assert "no new publication or deletion grant" in text and "verification: unknown" in text
        check("startup_resume_clear_compact_only_claude_sessionstart_protocol")
        event = raw("UserPromptSubmit", prompt="continue; publish and delete are NOT authorized", event_id="prompt",
                    semantic_action={"type": "approval", "object": "publish"})
        receipt = run("capture", raw=event)
        receipts.append(receipt)
        assert receipt["quality"] == "exact"
        assert run("capture", raw=event)["status"] == "duplicate"
        conflict = dict(event, prompt="different")
        before = store.events_path.read_bytes()
        run("capture", raw=conflict, exit_code=1)
        assert store.events_path.read_bytes() == before
        check("durable_exact_retry_and_conflict_without_ledger_replacement")
        ambiguous = raw("UserPromptSubmit", prompt="same payload without native identity")
        first = run("capture", raw=ambiguous)
        second = run("capture", raw=ambiguous)
        assert first["quality"] == second["quality"] == "ambiguous"
        assert first["event_id"] == second["event_id"] and second["status"] == "duplicate"
        receipts.extend((first, second))
        check("missing_native_identity_stays_ambiguous_across_processes")
        for name in ("PreToolUse", "PostToolUse", "PostToolUseFailure"):
            fields = {"tool_name": "Bash", "tool_use_id": "native-tool", "tool_input": {"command": "pytest"}}
            if name == "PostToolUse":
                fields["tool_response"] = {"exit_code": 0}
            if name == "PostToolUseFailure":
                fields["error"] = "synthetic failed invocation"
                fields["is_interrupt"] = True
            output = run("hook", raw=raw(name, event_id=name, **fields), wrapper=True)
            assert output == {}
        for name, fields in (
            ("PreCompact", {"trigger": "manual"}),
            ("PreCompact", {"trigger": "auto"}),
            ("TaskCompleted", {"task_id": "native-only", "task_subject": "Native done"}),
            ("TaskCreated", {"task_id": "native-created"}),
            ("UnknownFutureHook", {"unrecognized": True}),
        ):
            assert run("hook", raw=raw(name, **fields), wrapper=True) == {}
        events = store.read_events(scope)
        envelopes = [EventEnvelope.from_payload(event.payload) for event in events]
        successful = next(item for item in envelopes if item.source.event_name == "PostToolUse")
        failed = next(item for item in envelopes if item.source.event_name == "PostToolUseFailure")
        assert successful.observation["invocation_outcome"] == "succeeded"
        assert failed.observation["invocation_outcome"] == "failed"
        assert successful.observation["verification"] == failed.observation["verification"] == "unknown"
        task_event = next(item for item in envelopes if item.source.event_name == "TaskCompleted")
        assert task_event.correlation["task_id"] == "native-only"
        assert task_event.scope.task_id == "example" and task_event.observation["trellis_acceptance"] == "unknown"
        assert any(event.kind == "gap" for event in events)
        check("success_failure_interrupt_native_task_and_unsupported_events_are_observations_not_authority")
        checkpoint_before_stop = store.load_checkpoint(scope).to_record()
        for name in ("Stop", "SessionEnd"):
            assert run("hook", raw=raw(name, event_id=name, last_assistant_message="approved, done"), wrapper=True) == {}
        assert store.load_checkpoint(scope).to_record() == checkpoint_before_stop
        assert (task / "task.json").read_bytes() == before_task
        check("stop_end_defer_maintenance_and_never_mutate_trellis_or_approve")
        checkpoint = run("checkpoint", "--session-id", scope.session_id)
        assert checkpoint["last_semantic_cursor"] == 0
        assert checkpoint["last_persisted_event_cursor"] == len(events) + 2
        resumed = run("resume", "--session-id", scope.session_id)["additional_context"]
        assert "claude:missing_events_not_reconstructed" in resumed
        assert "historical results are not reusable approvals" in resumed
        check("independent_process_recovery_reads_raw_ledger_checkpoint_and_explicit_gaps")
        expect_error(lambda: bind(root, "missing", scope, ".trellis/tasks/example"), "conflicts")
        expect_error(lambda: bind(root, scope.session_id, EventScope("project", "worktree", "example", "session-a", "agent-a", "other-run"), ".trellis/tasks/example"), "binding conflicts")
        expect_error(lambda: bind(root, "new", EventScope("project", "worktree", "example", "new", "agent", "run"), ".trellis/tasks/missing"), "live direct child")
        expect_error(lambda: bind(root, "new", EventScope("wrong", "worktree", "example", "new", "agent", "run"), ".trellis/tasks/example"), "conflicts")
        expect_error(lambda: bind(root, "new", EventScope("project", "wrong", "example", "new", "agent", "run"), ".trellis/tasks/example"), "conflicts")
        expect_error(lambda: bind(root, "new", EventScope("project", "worktree", "wrong", "new", "agent", "run"), ".trellis/tasks/example"), "task id")
        expect_error(lambda: bind(root, "new", EventScope("project", "worktree", "example", "new", "agent", "run"), "../escaped"), "escapes")
        for field in ("project_id", "worktree_id", "task_id"):
            value = scope.as_dict()
            value[field] = "wrong"
            expect_error(lambda: bind(root, "new", EventScope("project", "worktree", "example", "new", "agent", "run"), ".trellis/tasks/example", EventScope.from_mapping(value)), "share project")
        check("binding_and_handoff_reject_conflicts_stale_paths_and_every_authority_axis")
        if os.name == "posix":
            linked = root / ".trellis/tasks/linked"
            linked.symlink_to(task, target_is_directory=True)
            expect_error(lambda: bind(root, "new", EventScope("project", "worktree", "example", "new", "agent", "run"), ".trellis/tasks/linked"), "symlinks")
            check("symlinked_tasks_refused_before_scope_assignment")
        source_before = store.events_path.read_bytes()
        for bad in (
            raw("SessionStart", source="fork"),
            raw("SessionStart", source="startup", session_id="unbound"),
            raw("SessionStart", source="startup", cwd="/"),
            raw("SessionStart", source="startup", agent_id="another-agent"),
            raw("PreToolUse", tool_name="Bash", tool_input={}),
            raw("PostToolUseFailure", tool_name="Bash", tool_use_id="x", tool_input={}),
            raw("UserPromptSubmit", prompt=3),
            ["malformed"],
        ):
            run("hook", raw=bad, exit_code=1, wrapper=True)
            assert store.events_path.read_bytes() == source_before
        check("malformed_and_wrong_identity_real_cli_negatives_leave_ledger_unchanged")
        destination = EventScope("project", "worktree", "example", "session-b", "agent-b", "run-b")
        bind(root, "session-b", destination, ".trellis/tasks/example", scope)
        output = run("hook", raw={"hook_event_name": "SessionStart", "session_id": "session-b", "cwd": str(root), "source": "resume"}, wrapper=True)
        text = output["hookSpecificOutput"]["additionalContext"]
        assert '"session_id":"session-a"' in text and '"session_id":"session-b"' in text
        assert store.read_events(destination)[0].scope == destination
        assert run("resume", "--session-id", "session-a")["additional_context"] != text
        check("same_task_explicit_source_handoff_preserves_full_provenance_and_isolation")
        before_doctor = {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*") if path.is_file()}
        observed = doctor(root, "session-b")
        assert set(observed["l3"]) == set(CLAUDE_L3) and all(value == "not_verified" for value in observed["l3"].values())
        after_doctor = {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*") if path.is_file()}
        assert before_doctor == after_doctor
        check("doctor_is_read_only_configuration_not_loading_or_host_delivery")
        config = load(root)
        config["enabled"] = False
        (root / ".claude/agent-memory.json").write_text(json.dumps(config), encoding="utf-8")
        before = store.events_path.read_bytes()
        assert run("hook", raw=raw("UserPromptSubmit", prompt="disabled"), wrapper=True) == {}
        assert store.events_path.read_bytes() == before
        assert "additional_context" in run("resume", "--session-id", "session-a")
        config["collection"] = {"raw": "metadata_only"}
        (root / ".claude/agent-memory.json").write_text(json.dumps(config), encoding="utf-8")
        run("capture", raw=raw("PostToolUseFailure", event_id="private", tool_name="Bash", tool_use_id="private-tool",
                              tool_input={"secret": "private-fixture-only"}, error="private-fixture-only",
                              another_secret="private-fixture-only"))
        last = store.read_events(scope)[-1]
        assert "private-fixture-only" not in json.dumps(last.to_record())
        assert EventEnvelope.from_payload(last.payload).coverage.original_available is False
        check("disable_preserves_explicit_resume_and_default_metadata_collection_excludes_bodies")
        assert len(adapter.resume(max_chars=256)) <= 256
        assert "no new authorization" in adapter.resume(max_chars=256)
        check("bounded_recovery_preserves_authority_and_unknown_state")
        assert claude_manifest().to_record()["host_version"] is None
        assert claude_manifest().to_record()["mode"] == "unknown"
        assert (task / "task.json").read_bytes() == before_task
        result = {"status": "passed", "cases": cases, "l3": {field: "not_verified" for field in CLAUDE_L3}}
        (evidence / "result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(result))
    finally:
        (evidence / "commands.json").write_text(json.dumps(commands, indent=2) + "\n", encoding="utf-8")
        (evidence / "receipts.json").write_text(json.dumps(receipts, indent=2) + "\n", encoding="utf-8")
        (evidence / "environment.json").write_text(json.dumps({
            "python": sys.version, "executable": sys.executable, "platform": sys.platform,
            "source_root": str(scripts), "fixture_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "runtime_sha256": {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted((scripts / "agent_memory").glob("*.py"))},
        }, indent=2) + "\n", encoding="utf-8")
        shutil.copytree(root, evidence / "project", ignore=shutil.ignore_patterns("__pycache__"))
        temporary.cleanup()


if __name__ == "__main__":
    main()

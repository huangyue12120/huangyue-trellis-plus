"""Independent Antigravity explicit L1/L2 fixtures; not native Hook evidence."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

from agent_memory.adapters import CodexTrellisAdapter
from agent_memory.antigravity_cli import bind, install, load
from agent_memory.contracts import EventEnvelope, ScopeBinding, SourceRef
from agent_memory.store import EventScope, MemoryEvent, MemoryStore, StoreError


def expect_error(operation: Callable[[], Any], fragment: str) -> None:
    try:
        operation()
    except (StoreError, OSError, ValueError, TypeError) as error:
        assert fragment in str(error), (fragment, str(error))
    else:
        raise AssertionError(f"expected refusal: {fragment}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence-dir")
    arguments = parser.parse_args()
    evidence = Path(arguments.evidence_dir or tempfile.mkdtemp(prefix="antigravity-fixture-evidence-")).resolve()
    evidence.mkdir(parents=True, exist_ok=True)
    if any(evidence.iterdir()):
        raise RuntimeError("evidence directory must be empty; preserve earlier runs")
    temporary = tempfile.TemporaryDirectory(prefix="antigravity project ' with spaces-")
    root = Path(temporary.name)
    scripts = Path(__import__("agent_memory").__file__).resolve().parent.parent
    shutil.copytree(
        scripts / "agent_memory",
        root / ".trellis/scripts/agent_memory",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    task = root / ".trellis/tasks/example"
    task.mkdir(parents=True)
    task_file = task / "task.json"
    task_file.write_text('{"id":"example","status":"in_progress"}\n', encoding="utf-8")
    (task / "prd.md").write_text("# Synthetic Antigravity fixture\n", encoding="utf-8")
    unrelated_workflow = root / ".agent/workflows/custom.md"
    unrelated_workflow.parent.mkdir(parents=True)
    unrelated_workflow.write_text("# User workflow\n", encoding="utf-8")
    unrelated_skill = root / ".agent/skills/custom/SKILL.md"
    unrelated_skill.parent.mkdir(parents=True)
    unrelated_skill.write_text("# User skill\n", encoding="utf-8")
    commands: list[dict[str, Any]] = []
    cases: list[str] = []
    store_path = root / ".agent-memory"
    destination = EventScope("project", "worktree", "example", "session-destination", "agent-destination", "run-destination")
    source = EventScope("project", "worktree", "example", "session-source", "agent-source", "run-source")

    def check(name: str) -> None:
        cases.append(name)

    def run(command: str, *extra: str, exit_code: int = 0) -> dict[str, Any]:
        argv = [
            sys.executable,
            "-m",
            "agent_memory.antigravity_cli",
            command,
            "--worktree-root",
            str(root),
            *extra,
        ]
        result = subprocess.run(
            argv,
            text=True,
            capture_output=True,
            cwd=evidence,
            env={**os.environ, "PYTHONPATH": str(root / ".trellis/scripts")},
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
        configured = install(root, "project", "worktree")
        assert configured["status"] == "explicit_configured_not_host_verified"
        assert all(value == "not_verified" for value in configured["l3"].values())
        config_path = root / ".trellis/agent-memory-antigravity.json"
        config = json.loads(config_path.read_text(encoding="utf-8"))
        config["future_config"] = {"kept": True}
        config_path.write_text(json.dumps(config, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")
        before_install_retry = config_path.read_bytes()
        assert install(root, "project", "worktree")["backups"] == []
        assert json.loads(config_path.read_text(encoding="utf-8"))["future_config"] == {"kept": True}
        assert config_path.read_bytes() == before_install_retry
        assert not (root / ".agent/workflows/agent-memory-antigravity.md").exists()
        assert not (root / ".agents/hooks.json").exists()
        check("opt_in_install_is_idempotent_preserves_unknown_config_and_writes_no_hooks")

        expect_error(lambda: install(root, "other-project", "worktree"), "identity differs")
        expect_error(lambda: install(root, "project", "worktree", ".another-store"), "store differs")
        assert install(root, "project", "worktree")["backups"] == []

        first_bind = bind(root, destination.session_id, destination, ".trellis/tasks/example", source)
        assert first_bind["status"] == "bound"
        assert bind(root, destination.session_id, destination, ".trellis/tasks/example", source)["backup"] is None
        expect_error(
            lambda: bind(root, destination.session_id, destination, ".trellis/tasks/other", source),
            "binding conflicts",
        )
        for field in ("project_id", "worktree_id", "task_id", "session_id", "agent_id", "run_id"):
            bad = destination.as_dict()
            bad[field] = "wrong" if field != "session_id" else "different-session"
            expect_error(
                lambda bad_scope=EventScope(**bad): bind(
                    root, destination.session_id, bad_scope, ".trellis/tasks/example", source,
                ),
                "conflicts",
            )
        incomplete_scope = destination.as_dict()
        incomplete_scope.pop("run_id")
        run(
            "bind",
            "--session-id",
            "session-incomplete",
            "--scope",
            json.dumps(incomplete_scope),
            "--task-path",
            ".trellis/tasks/example",
            exit_code=1,
        )
        expect_error(
            lambda: bind(
                root,
                "session-missing",
                EventScope("project", "worktree", "example", "session-missing", "agent", "run"),
                "../outside",
            ),
            "escapes",
        )
        for field in ("project_id", "worktree_id", "task_id"):
            source_scope = source.as_dict()
            source_scope[field] = "elsewhere"
            bad_source = EventScope(**source_scope)
            expect_error(
                lambda bad_source=bad_source: bind(
                    root,
                    f"session-other-source-{field}",
                    EventScope("project", "worktree", "example", f"session-other-source-{field}", "agent", "run"),
                    ".trellis/tasks/example",
                    bad_source,
                ),
                "share project, worktree and task",
            )
        check("six_identity_axes_source_scope_and_binding_conflicts_are_rejected")

        if hasattr(os, "symlink"):
            link = root / ".trellis/tasks/linked"
            try:
                link.symlink_to(task, target_is_directory=True)
            except OSError:
                pass
            else:
                expect_error(
                    lambda: bind(
                        root,
                        "session-symlink",
                        EventScope("project", "worktree", "example", "session-symlink", "agent", "run"),
                        ".trellis/tasks/linked",
                    ),
                    "symlink",
                )
        (root / ".trellis/tasks/other").mkdir()
        (root / ".trellis/tasks/other/task.json").write_text(
            '{"id":"wrong-id","status":"in_progress"}\n', encoding="utf-8",
        )
        (root / ".trellis/tasks/other/prd.md").write_text("# Wrong task\n", encoding="utf-8")
        expect_error(
            lambda: bind(
                root,
                "session-wrong-task",
                EventScope("project", "worktree", "example", "session-wrong-task", "agent", "run"),
                ".trellis/tasks/other",
            ),
            "task id",
        )
        check("task_symlink_and_mismatched_task_authority_are_rejected")

        persisted = load(root)
        persisted["sessions"][destination.session_id]["binding_revision"] = True
        config_path.write_text(json.dumps(persisted, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")
        assert not store_path.exists()
        run("checkpoint", "--session-id", destination.session_id, exit_code=1)
        assert not store_path.exists()
        persisted["sessions"][destination.session_id]["binding_revision"] = 1
        task_file.write_text('{"id":"different","status":"in_progress"}\n', encoding="utf-8")
        config_path.write_text(json.dumps(persisted, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")
        run("checkpoint", "--session-id", destination.session_id, exit_code=1)
        assert not store_path.exists()
        task_file.write_text('{"id":"example","status":"in_progress"}\n', encoding="utf-8")
        persisted["sessions"][destination.session_id]["source_scope"]["task_id"] = "foreign-task"
        config_path.write_text(json.dumps(persisted, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")
        run("resume", "--session-id", destination.session_id, exit_code=1)
        assert not store_path.exists()
        persisted["sessions"][destination.session_id]["source_scope"] = ["invalid"]
        config_path.write_text(json.dumps(persisted, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")
        run("resume", "--session-id", destination.session_id, exit_code=1)
        assert not store_path.exists()
        persisted["sessions"][destination.session_id]["source_scope"] = source.as_dict()
        config_path.write_text(json.dumps(persisted, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")
        check("persisted_invalid_bindings_and_stale_task_fail_before_memory_store_creation")

        foreign_store = MemoryStore(store_path)
        source_ref = SourceRef(
            "claude-code", "0.1", host_version="synthetic", mode="hook",
            event_name="Stop", native_event_id="synthetic-foreign-event",
        )
        envelope = EventEnvelope(
            scope=source,
            binding=ScopeBinding(source, 1, source_ref=source_ref),
            source=source_ref,
            kind="agent_observation",
            observation={"semantic_action": {"type": "next_step", "value": "AGY_FOREIGN_NEXT_2F19"}},
            payload={
                "hook": {
                    "hook_event_name": "Stop",
                    "last_assistant_message": "Synthetic foreign observation",
                    "semantic_action": {"type": "next_step", "value": "AGY_FOREIGN_NEXT_2F19"},
                }
            },
            idempotency_key="fixture:foreign-event",
        )
        receipt = foreign_store.capture(envelope)
        assert receipt.status == "persisted"
        CodexTrellisAdapter(foreign_store, source).sync_checkpoint(
            next_steps=({"source": "agent", "value": "AGY_FOREIGN_NEXT_2F19"},),
        )
        projection = CodexTrellisAdapter(foreign_store, destination).recovery_view(
            source_scope=source, worktree_root=root,
        )
        assert any(
            item.get("kind") == "next_step"
            and item.get("source_adapter") == "claude-code"
            and item.get("value", {}).get("value") == "AGY_FOREIGN_NEXT_2F19"
            for item in projection.task_memory
        )
        run("checkpoint", "--session-id", destination.session_id)
        restored = run("resume", "--session-id", destination.session_id)
        assert restored["source_scope"] == source.as_dict()
        assert restored["destination_scope"] == destination.as_dict()
        assert "AGY_FOREIGN_NEXT_2F19" in restored["context"]
        assert any(item["source_adapter"] == "claude-code" for item in restored["evidence"])
        assert any(
            item["source"] and item["source"]["adapter_id"] == "claude-code"
            for item in restored["evidence"]
        )
        assert restored["verification"] == "unknown"
        assert restored["user_approval"] == "unknown"
        assert restored["trellis_acceptance"] == "unknown"
        assert "antigravity:explicit_source_handoff" in restored["gaps"]
        assert len(restored["context"]) <= 6000
        check("fresh_process_cross_host_resume_preserves_scope_foreign_provenance_and_authority_unknown")

        no_checkpoint = EventScope("project", "worktree", "example", "session-no-checkpoint", "agent", "run")
        bind(root, no_checkpoint.session_id, no_checkpoint, ".trellis/tasks/example")
        missing = run("resume", "--session-id", no_checkpoint.session_id)
        assert missing["checkpoint_available"] is False
        assert "checkpoint_missing" in missing["gaps"]
        assert missing["gaps"]
        check("missing_checkpoint_and_machine_gaps_remain_visible")

        original_config = config_path.read_bytes()
        config = json.loads(original_config)
        config["future_config"]["changed"] = True
        config_path.write_text(json.dumps(config, ensure_ascii=True, indent=2) + "\n", encoding="utf-8")
        failed_config = config_path.read_bytes()
        import agent_memory.install as install_module

        original_replace = install_module.os.replace

        def fail_replace(source_path, target_path):
            raise OSError("synthetic replace failure")

        install_module.os.replace = fail_replace
        try:
            failing_scope = EventScope("project", "worktree", "example", "session-failed-save", "agent", "run")
            expect_error(
                lambda: bind(root, failing_scope.session_id, failing_scope, ".trellis/tasks/example"),
                "synthetic replace failure",
            )
        finally:
            install_module.os.replace = original_replace
        assert config_path.read_bytes() == failed_config
        assert all(not name.startswith("tmp") for name in os.listdir(config_path.parent))
        check("atomic_replacement_failure_preserves_existing_config_and_cleans_temporary_file")

        report = {
            "adapter": "antigravity-explicit-candidate",
            "python": sys.version,
            "cases": cases,
            "commands": commands,
            "l3": {name: "not_verified" for name in (
                "loading", "trust", "delivery", "output", "identity", "recovery", "cancellation", "kill",
            )},
            "native_hook_claim": False,
        }
        (evidence / "result.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"cases": cases, "commands": len(commands), "l3": report["l3"]}, sort_keys=True))
    finally:
        temporary.cleanup()


if __name__ == "__main__":
    main()

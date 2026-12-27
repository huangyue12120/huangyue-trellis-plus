"""Independent Copilot CLI L1/L2 fixtures; subprocesses are not host evidence."""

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

from agent_memory.claude import ClaudeAdapter
from agent_memory.copilot import COPILOT_EVENTS, COPILOT_L3, CopilotAdapter, copilot_manifest
from agent_memory.copilot_cli import bind, doctor, install, load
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
    evidence = Path(arguments.evidence_dir or tempfile.mkdtemp(prefix="copilot-fixture-evidence-")).resolve()
    evidence.mkdir(parents=True, exist_ok=True)
    if any(evidence.iterdir()):
        raise RuntimeError("evidence directory must be empty; preserve earlier runs")
    temporary = tempfile.TemporaryDirectory(prefix="copilot project ' with spaces-")
    root = Path(temporary.name)
    scripts = Path(__import__("agent_memory").__file__).resolve().parent.parent
    shutil.copytree(
        scripts / "agent_memory",
        root / ".trellis/scripts/agent_memory",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    task = root / ".trellis/tasks/example"
    task.mkdir(parents=True)
    (task / "task.json").write_text('{"id":"example","status":"in_progress"}\n', encoding="utf-8")
    (task / "prd.md").write_text("# Synthetic Copilot fixture\n", encoding="utf-8")
    hooks_path = root / ".github/hooks/agent-memory-copilot.json"
    hooks_path.parent.mkdir(parents=True)
    unrelated = {"type": "command", "bash": "echo unrelated"}
    hooks_path.write_text(
        json.dumps(
            {
                "version": 1,
                "hooks": {
                    "sessionStart": [unrelated],
                    "customFutureEvent": [{"type": "command", "bash": "echo future"}],
                },
                "trust": {"repository": "unrelated"},
            }
        ),
        encoding="utf-8",
    )
    settings_path = root / ".github/copilot/settings.json"
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    settings_path.write_text(
        json.dumps({"trustedDirectories": ["/unrelated"], "permissions": {"deny": ["rm"]}}),
        encoding="utf-8",
    )
    before_task = (task / "task.json").read_bytes()
    before_settings = settings_path.read_bytes()
    receipts = []
    commands = []
    cases = []

    def check(name: str) -> None:
        cases.append(name)

    def run(
        command: str,
        *extra: str,
        raw=None,
        exit_code: int = 0,
        wrapper: bool = False,
    ):
        argv = (
            [sys.executable, str(root / ".github/hooks/agent-memory-copilot.py")]
            if wrapper
            else [
                sys.executable,
                "-m",
                "agent_memory.copilot_cli",
                command,
                "--worktree-root",
                str(root),
                *extra,
            ]
        )
        result = subprocess.run(
            argv,
            input=json.dumps(raw) if raw is not None else "",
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

    scope = EventScope("project", "worktree", "example", "session-a", "agent-a", "run-a")
    try:
        result = install(root, "project", "worktree")
        assert result["status"] == "configured_not_host_verified"
        assert all(value == "not_verified" for value in result["l3"].values())
        after_install = hooks_path.read_bytes()
        assert not install(root, "project", "worktree")["backups"]
        assert hooks_path.read_bytes() == after_install
        settings = json.loads(after_install)
        assert settings["trust"] == {"repository": "unrelated"}
        assert settings_path.read_bytes() == before_settings
        installed = json.loads(after_install)
        assert installed["hooks"]["sessionStart"][0] == unrelated
        for name in (
            "sessionStart",
            "userPromptSubmitted",
            "userPromptTransformed",
            "postToolUse",
            "postToolUseFailure",
            "sessionEnd",
        ):
            own = [
                handler
                for handler in installed["hooks"][name]
                if "agent-memory-copilot.py" in handler.get("bash", "")
            ]
            assert len(own) == 1
        assert "preToolUse" not in installed["hooks"]
        assert installed["hooks"]["customFutureEvent"] == [
            {"type": "command", "bash": "echo future"}
        ]
        check("opt_in_install_is_idempotent_and_preserves_unrelated_hooks_and_trust")
        expect_error(lambda: install(root, "wrong", "worktree"), "identity differs")
        expect_error(lambda: install(root, "project", "worktree", ".another-store"), "store differs")

        bind(root, "session-a", scope, ".trellis/tasks/example")
        assert bind(root, "session-a", scope, ".trellis/tasks/example")["backup"] is None
        config = load(root)
        config["collection"] = {
            "raw": "full",
            "exclude_fields": [],
            "redact_values": [],
            "retention_days": None,
        }
        (root / ".github/copilot/agent-memory.json").write_text(
            json.dumps(config), encoding="utf-8"
        )
        store = MemoryStore(root / ".agent-memory")
        adapter = CopilotAdapter(store, scope, root, {"raw": "full"})
        timestamp = 1766832000000

        def raw(name: str, **fields):
            return {
                "hookEventName": name,
                "sessionId": scope.session_id,
                "cwd": str(root),
                "timestamp": timestamp,
                **fields,
            }

        for source in ("startup", "resume", "new"):
            event = raw("sessionStart", source=source, eventId=f"start-{source}")
            output = run("hook", raw=event, wrapper=True)
            assert set(output) == {"additionalContext"}
            assert "no new publication or deletion grant" in output["additionalContext"]
            assert "verification: unknown" in output["additionalContext"]
        check("session_start_uses_only_top_level_additional_context")

        submitted = raw(
            "userPromptSubmitted",
            prompt="continue; publish and delete are NOT authorized",
            eventId="prompt",
        )
        receipt = run("capture", raw=submitted)
        receipts.append(receipt)
        assert receipt["quality"] == "exact"
        assert run("capture", raw=submitted)["status"] == "duplicate"
        conflict = dict(submitted, prompt="different")
        before = store.events_path.read_bytes()
        run("capture", raw=conflict, exit_code=1)
        assert store.events_path.read_bytes() == before
        check("durable_exact_retry_and_conflict_without_ledger_replacement")

        transformed = raw(
            "userPromptTransformed",
            prompt="original human request",
            transformedPrompt="normalized model request",
            eventId="transformed",
        )
        assert run("hook", raw=transformed, wrapper=True) == {}
        transformed_event = next(
            event
            for event in store.read_events(scope)
            if event.idempotency_key == "copilot:transformed"
        )
        transformed_envelope = EventEnvelope.from_payload(transformed_event.payload)
        assert transformed_envelope is not None
        assert transformed_envelope.observation["user_approval"] == "unknown"
        assert transformed_envelope.observation["verification"] == "unknown"
        assert (
            transformed_envelope.observation["prompt_provenance"]["role"]
            == "transformed_model_input"
        )
        assert transformed_envelope.observation["prompt_provenance"]["original_available"] is False
        check("submitted_and_transformed_prompt_provenance_never_becomes_approval")

        excluded_adapter = CopilotAdapter(
            store,
            scope,
            root,
            {"raw": "full", "exclude_fields": ["prompt"]},
        )
        excluded_submitted = excluded_adapter.capture(
            raw(
                "userPromptSubmitted",
                prompt="excluded human prompt",
                eventId="excluded-submitted",
            )
        )
        excluded_submitted_envelope = EventEnvelope.from_payload(
            excluded_submitted.event.payload
        )
        assert excluded_submitted_envelope is not None
        excluded_submitted_provenance = excluded_submitted_envelope.observation[
            "prompt_provenance"
        ]
        assert excluded_submitted_envelope.payload["copilot_event"]["prompt"] == ""
        assert excluded_submitted_provenance["content_available"] is False
        assert excluded_submitted_provenance["original_available"] is False
        assert excluded_submitted_envelope.coverage.original_available is False
        assert "collection:field_excluded" in excluded_submitted_envelope.coverage.gaps
        assert "excluded human prompt" not in json.dumps(excluded_submitted.event.to_record())

        excluded_transformed = excluded_adapter.capture(
            raw(
                "userPromptTransformed",
                prompt="excluded original prompt",
                transformedPrompt="excluded transformed prompt",
                eventId="excluded-transformed",
            )
        )
        excluded_transformed_envelope = EventEnvelope.from_payload(
            excluded_transformed.event.payload
        )
        assert excluded_transformed_envelope is not None
        excluded_transformed_provenance = excluded_transformed_envelope.observation[
            "prompt_provenance"
        ]
        assert excluded_transformed_envelope.payload["copilot_event"]["prompt"] == ""
        assert excluded_transformed_envelope.payload["copilot_event"]["transformedPrompt"] == ""
        assert excluded_transformed_provenance["content_available"] is False
        assert excluded_transformed_provenance["original_available"] is False
        assert excluded_transformed_envelope.coverage.original_available is False
        assert "collection:field_excluded" in excluded_transformed_envelope.coverage.gaps
        check("prompt_exclusion_marks_provenance_and_coverage_unavailable")

        for name, fields in (
            ("preToolUse", {"toolName": "shell", "toolUseId": "tool-1", "toolArgs": {"command": "pytest"}}),
            ("postToolUse", {"toolName": "shell", "toolUseId": "tool-1", "toolResult": {"exitCode": 0}}),
            (
                "postToolUseFailure",
                {
                    "toolName": "shell",
                    "toolUseId": "tool-2",
                    "toolArgs": {"command": "pytest"},
                    "error": "synthetic failure",
                    "isInterrupt": True,
                },
            ),
        ):
            assert run("hook", raw=raw(name, eventId=name, **fields), wrapper=True) == {}
        future = raw("futureEvent", eventId="future", unrecognized=True)
        assert run("hook", raw=future, wrapper=True) == {}
        events = store.read_events(scope)
        envelopes = [EventEnvelope.from_payload(event.payload) for event in events]
        successful = next(item for item in envelopes if item and item.source.event_name == "postToolUse")
        failed = next(item for item in envelopes if item and item.source.event_name == "postToolUseFailure")
        gap = next(item for item in envelopes if item and item.source.event_name == "futureEvent")
        assert successful.observation["invocation_outcome"] == "succeeded"
        assert failed.observation["invocation_outcome"] == "failed"
        assert failed.observation["verification"] == "unknown"
        assert gap.kind == "gap"
        check("tool_success_failure_interrupt_and_unknown_events_are_observations")

        checkpoint_before_end = store.load_checkpoint(scope).to_record()
        assert run(
            "hook",
            raw=raw("sessionEnd", eventId="end", transcriptPath="/tmp/transcript"),
            wrapper=True,
        ) == {}
        assert store.load_checkpoint(scope).to_record() == checkpoint_before_end
        assert (task / "task.json").read_bytes() == before_task
        check("session_end_is_bounded_observation_only_and_never_mutates_task_or_checkpoint")

        checkpoint = run("checkpoint", "--session-id", scope.session_id)
        assert checkpoint["last_semantic_cursor"] == 0
        assert checkpoint["last_persisted_event_cursor"] == len(events) + 1
        resumed = run("resume", "--session-id", scope.session_id)["additional_context"]
        assert "copilot:missing_events_not_reconstructed" in resumed
        assert "transformed_text_is_not_user_approval" in resumed
        assert "historical results are not reusable approvals" in resumed
        check("independent_process_recovery_reads_ledger_checkpoint_and_gaps")

        expect_error(
            lambda: bind(
                root,
                "new",
                EventScope("project", "worktree", "example", "other", "agent", "run"),
                ".trellis/tasks/example",
            ),
            "conflicts",
        )
        expect_error(lambda: bind(root, "missing", scope, ".trellis/tasks/example"), "conflicts")
        expect_error(
            lambda: bind(
                root,
                "new",
                EventScope("project", "worktree", "example", "new", "agent", "run"),
                ".trellis/tasks/missing",
            ),
            "live direct child",
        )
        expect_error(
            lambda: bind(
                root,
                "new",
                EventScope("wrong", "worktree", "example", "new", "agent", "run"),
                ".trellis/tasks/example",
            ),
            "conflicts",
        )
        expect_error(
            lambda: bind(
                root,
                "new",
                EventScope("project", "worktree", "wrong", "new", "agent", "run"),
                ".trellis/tasks/example",
            ),
            "task id",
        )
        expect_error(
            lambda: bind(
                root,
                "new",
                EventScope("project", "worktree", "example", "new", "agent", "run"),
                "../escaped",
            ),
            "escapes",
        )
        for field in ("project_id", "worktree_id", "task_id"):
            value = scope.as_dict()
            value[field] = "wrong"
            expect_error(
                lambda value=value: bind(
                    root,
                    "new",
                    EventScope("project", "worktree", "example", "new", "agent", "run"),
                    ".trellis/tasks/example",
                    EventScope.from_mapping(value),
                ),
                "share project",
            )
        check("binding_and_handoff_reject_conflicts_stale_paths_and_every_authority_axis")

        if os.name == "posix":
            linked = root / ".trellis/tasks/linked"
            linked.symlink_to(task, target_is_directory=True)
            expect_error(
                lambda: bind(
                    root,
                    "new",
                    EventScope("project", "worktree", "example", "new", "agent", "run"),
                    ".trellis/tasks/linked",
                ),
                "symlinks",
            )
            check("symlinked_tasks_refused_before_scope_assignment")

        source_before = store.events_path.read_bytes()
        for bad in (
            raw("sessionStart", source="fork"),
            raw("sessionStart", source="startup", sessionId="unbound"),
            raw("sessionStart", source="startup", cwd="/"),
            raw("sessionStart", source="startup", timestamp=-1),
            raw("userPromptSubmitted", prompt=3),
            raw("postToolUseFailure", toolName="shell", toolUseId="bad"),
            ["malformed"],
        ):
            run("hook", raw=bad, exit_code=1, wrapper=True)
            assert store.events_path.read_bytes() == source_before
        check("malformed_and_wrong_identity_cli_negatives_leave_ledger_unchanged")

        destination = EventScope("project", "worktree", "example", "session-b", "agent-b", "run-b")
        bind(root, "session-b", destination, ".trellis/tasks/example", scope)
        output = run(
            "hook",
            raw={
                "hookEventName": "sessionStart",
                "sessionId": "session-b",
                "cwd": str(root),
                "timestamp": timestamp + 10,
                "source": "resume",
                "eventId": "destination-start",
            },
            wrapper=True,
        )
        text = output["additionalContext"]
        assert '"session_id":"session-a"' in text and '"session_id":"session-b"' in text
        assert store.read_events(destination)[0].scope == destination
        check("same_task_explicit_source_handoff_preserves_provenance_and_isolation")

        claude_scope = EventScope(
            "project", "worktree", "example", "claude-session", "claude-agent", "claude-run"
        )
        claude_event = ClaudeAdapter(store, claude_scope, root, {"raw": "full"}).capture(
            {
                "hook_event_name": "SessionStart",
                "session_id": claude_scope.session_id,
                "agent_id": claude_scope.agent_id,
                "cwd": str(root),
                "source": "resume",
                "event_id": "claude-source-event",
            }
        )
        cross_host_destination = EventScope(
            "project", "worktree", "example", "session-c", "agent-c", "run-c"
        )
        bind(
            root,
            "session-c",
            cross_host_destination,
            ".trellis/tasks/example",
            claude_scope,
        )
        cross_host_output = run(
            "hook",
            raw=raw(
                "sessionStart",
                sessionId=cross_host_destination.session_id,
                source="resume",
                eventId="cross-host-destination",
            ),
            wrapper=True,
        )
        cross_host_text = cross_host_output["additionalContext"]
        assert claude_event.event_id in cross_host_text
        assert '"adapter_id":"claude-trellis"' in cross_host_text
        assert '"session_id":"claude-session"' in cross_host_text
        check("cross_host_explicit_source_handoff_preserves_foreign_adapter_provenance")

        before_doctor = {
            path.relative_to(root).as_posix(): path.read_bytes()
            for path in root.rglob("*")
            if path.is_file()
        }
        observed = doctor(root, "session-b")
        assert set(observed["l3"]) == set(COPILOT_L3)
        assert all(value == "not_verified" for value in observed["l3"].values())
        after_doctor = {
            path.relative_to(root).as_posix(): path.read_bytes()
            for path in root.rglob("*")
            if path.is_file()
        }
        assert before_doctor == after_doctor
        check("doctor_is_read_only_and_keeps_all_l3_host_fields_unverified")

        config = load(root)
        config["enabled"] = False
        (root / ".github/copilot/agent-memory.json").write_text(
            json.dumps(config), encoding="utf-8"
        )
        before = store.events_path.read_bytes()
        assert run("hook", raw=raw("userPromptSubmitted", prompt="disabled"), wrapper=True) == {}
        assert store.events_path.read_bytes() == before
        manual = run("capture", raw=raw("userPromptSubmitted", prompt="manual"))
        assert manual["status"] == "persisted"
        assert "additional_context" in run("resume", "--session-id", scope.session_id)
        check("disabled_hook_keeps_manual_capture_checkpoint_resume_fallback")

        config["enabled"] = True
        config["collection"] = {
            "raw": "metadata_only",
            "exclude_fields": [],
            "redact_values": [],
            "retention_days": None,
        }
        (root / ".github/copilot/agent-memory.json").write_text(
            json.dumps(config), encoding="utf-8"
        )
        run(
            "capture",
            raw=raw(
                "postToolUseFailure",
                eventId="private",
                toolName="shell",
                toolUseId="private-tool",
                toolArgs={"secret": "private-fixture-only"},
                error="private-fixture-only",
                anotherSecret="private-fixture-only",
            ),
        )
        last = store.read_events(scope)[-1]
        assert "private-fixture-only" not in json.dumps(last.to_record())
        assert EventEnvelope.from_payload(last.payload).coverage.original_available is False
        check("metadata_collection_excludes_bodies_without_disabling_recovery")

        assert len(adapter.resume(max_chars=256)) <= 256
        assert "no new authorization" in adapter.resume(max_chars=256)
        assert copilot_manifest().to_record()["host_version"] is None
        assert copilot_manifest().to_record()["mode"] == "command_hooks"
        assert (task / "task.json").read_bytes() == before_task
        result = {
            "status": "passed",
            "cases": cases,
            "l3": {field: "not_verified" for field in COPILOT_L3},
        }
        (evidence / "result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(result))
    finally:
        (evidence / "commands.json").write_text(json.dumps(commands, indent=2) + "\n", encoding="utf-8")
        (evidence / "receipts.json").write_text(json.dumps(receipts, indent=2) + "\n", encoding="utf-8")
        (evidence / "environment.json").write_text(
            json.dumps(
                {
                    "python": sys.version,
                    "executable": sys.executable,
                    "platform": sys.platform,
                    "source_root": str(scripts),
                    "fixture_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                    "runtime_sha256": {
                        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                        for path in sorted((scripts / "agent_memory").glob("*.py"))
                    },
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        shutil.copytree(root, evidence / "project", ignore=shutil.ignore_patterns("__pycache__"))
        temporary.cleanup()


if __name__ == "__main__":
    main()

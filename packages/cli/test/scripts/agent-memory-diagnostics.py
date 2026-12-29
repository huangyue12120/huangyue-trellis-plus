"""Synthetic invocation diagnostics, including kills before and after capture."""

from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
import errno
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

from agent_memory.__main__ import main as cli_main
from agent_memory.adapters import CodexTrellisAdapter
from agent_memory.diagnostics import HookDiagnostic, RETENTION_LIMITS, diagnostic_summary, identity_hash
from agent_memory.runtime import HookSettings, automatic_hook
from agent_memory.store import MemoryStore, StoreError


def records(root: Path) -> list[list[dict]]:
    return [
        [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        for path in (root / ".agent-memory/diagnostics").glob("*.jsonl")
    ]


def run() -> None:
    secret = "SYNTHETIC-PRIVATE-BODY"
    with TemporaryDirectory(prefix="agent-memory-diagnostics-") as directory:
        root = Path(directory)
        task = root / ".trellis/tasks/test"
        task.mkdir(parents=True)
        (task / "task.json").write_text('{"id":"t","status":"in_progress"}', encoding="utf-8")
        (task / "prd.md").write_text("Synthetic diagnostics task", encoding="utf-8")
        config = {
            "schema_version": 1, "project_id": "p", "worktree_id": "w", "enabled": True,
            "sessions": {"s": {"task_path": ".trellis/tasks/test"}},
        }
        (root / ".codex").mkdir()
        (root / ".codex/agent-memory.json").write_text(json.dumps(config), encoding="utf-8")
        settings = HookSettings.load(root)
        envelope = {
            "hook_event_name": "PreToolUse", "session_id": "s", "agent_id": None,
            "event_id": "normal", "tool_use_id": "synthetic-tool",
            "tool_name": "Bash", "tool_input": {"command": secret}, "cwd": str(root),
        }
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            assert automatic_hook(settings, envelope) == {}
        assert not stdout.getvalue() and not stderr.getvalue()
        normal = records(root)[0]
        assert normal[-1]["stage"] == "complete"
        assert {record["invocation"] for record in normal} == {normal[0]["invocation"]}
        for record in normal:
            offset = datetime.fromisoformat(record["timestamp"]).utcoffset()
            assert offset is not None and offset.total_seconds() == 0
            assert record["pid"] > 0
            assert record["handler"] == "PreToolUse"
            assert record["identity_hashes"]["tool_use_id"] == hashlib.sha256(b"synthetic-tool").hexdigest()
            assert record["identity_hashes"]["agent_id"] == hashlib.sha256(b"s").hexdigest()

        injected = OSError(errno.EIO, secret, secret)
        with patch("agent_memory.runtime.MemoryStore", side_effect=injected):
            with redirect_stderr(stderr):
                try:
                    automatic_hook(settings, dict(envelope, event_id="failure"))
                except OSError as error:
                    assert error is injected
                else:
                    raise AssertionError("diagnostics must not swallow the original error")
        failed = next(stream for stream in records(root) if stream[-1]["stage"] == "failed_unknown")
        assert failed[-1]["failed_stage"] == "store_initializing"
        assert failed[-1]["error_type"] == "OSError"
        assert failed[-1]["reason_code"] == "unknown"
        assert failed[-1]["errno"] == errno.EIO
        assert failed[-1]["invocation"] in stderr.getvalue()
        assert str(root / ".agent-memory/diagnostics") in stderr.getvalue()

        reason_cases = (
            (StoreError("store lock timeout; persistence unknown"), "store_lock_timeout"),
            (StoreError("store lock timeout; event not persisted by this transaction"), "store_lock_timeout"),
            (StoreError("store deadline exceeded; event persistence unknown"), "store_deadline_exceeded"),
            (StoreError(secret), "unknown"),
            (StoreError({"message": secret}), "unknown"),
            (StoreError(secret, "extra"), "unknown"),
        )
        with patch.object(StoreError, "__str__", side_effect=AssertionError("must not stringify")):
            for index, (reason_error, expected_reason) in enumerate(reason_cases):
                event_id = f"reason-{index}"
                with patch("agent_memory.runtime.MemoryStore", side_effect=reason_error):
                    with redirect_stdout(stdout), redirect_stderr(stderr):
                        try:
                            automatic_hook(settings, dict(envelope, event_id=event_id))
                        except StoreError as error:
                            assert error is reason_error
                        else:
                            raise AssertionError("reason classification must preserve the original error")
                classified = next(
                    stream[-1] for stream in records(root)
                    if stream[0]["identity_hashes"]["event_id"] == hashlib.sha256(event_id.encode()).hexdigest()
                )
                assert classified["stage"] == "failed_unknown"
                assert classified["failed_stage"] == "store_initializing"
                assert classified["reason_code"] == expected_reason
                assert f"reason_code={expected_reason}" in stderr.getvalue()

        with patch("agent_memory.adapters.CodexTrellisAdapter.capture_trellis_task", side_effect=injected):
            with redirect_stdout(stdout), redirect_stderr(stderr):
                result = automatic_hook(settings, dict(
                    envelope, event_id="lag", hook_event_name="SessionStart", source="startup",
                ))
        assert "checkpoint lag" in result["hookSpecificOutput"]["additionalContext"]
        lag = next(record for stream in records(root) for record in stream if record["stage"] == "checkpoint_lag")
        assert lag["durable"] is True
        assert lag["failed_stage"] == "snapshot_pending"
        assert lag["errno"] == errno.EIO
        lag_stream = next(stream for stream in records(root) if stream[0]["invocation"] == lag["invocation"])
        assert lag_stream[-1]["stage"] == "complete_with_lag"
        assert not any(record["stage"] == "complete" for record in lag_stream)
        assert lag_stream[-1]["host_delivery"] == "unknown"
        assert lag_stream[-1]["recovery_output_chars"] == len(result["hookSpecificOutput"]["additionalContext"])

        with redirect_stdout(stdout), redirect_stderr(stderr):
            automatic_hook(settings, dict(envelope, event_id="duplicate"))
            automatic_hook(settings, dict(envelope, event_id="duplicate"))
        duplicate_streams = [
            stream for stream in records(root)
            if stream[0]["identity_hashes"]["event_id"] == hashlib.sha256(b"duplicate").hexdigest()
        ]
        assert len(duplicate_streams) == 2
        assert {stream[-1]["receipt_status"] for stream in duplicate_streams} == {"persisted", "duplicate"}
        assert len({stream[-1]["receipt_event_hash"] for stream in duplicate_streams}) == 1
        for stream in duplicate_streams:
            terminal = stream[-1]
            assert terminal["idempotency_key_hash"] == identity_hash("codex:duplicate")
            assert terminal["semantic_replay"] == "not_run"
            assert terminal["organization_mode"] == "explicit"
            assert terminal["semantic_cursor"] == 0
            assert terminal["semantic_backlog"] > 0
            assert terminal["scope_hash"] == identity_hash(settings.scope("s", "s", "t").as_dict())
            assert terminal["remaining_budget_ms"] >= 0
            assert all(record["stage_duration_ms"] >= 0 for record in stream)

        with redirect_stdout(stdout), redirect_stderr(stderr):
            automatic_hook(settings, dict(envelope, hook_event_name="SessionEnd", event_id="ended"))
        ended = next(stream for stream in records(root) if stream[0]["handler"] == "SessionEnd")
        assert ended[-1]["stage"] == "deferred_with_lag"
        assert ended[-1]["budget_ms"] == 3000
        assert ended[-1]["durable"] is True

        original_open = Path.open
        failed_paths: set[Path] = set()

        def failing_open(path: Path, *args, **kwargs):
            if root / ".agent-memory/diagnostics" in path.parents:
                failed_paths.add(path)
                raise OSError(errno.EACCES, secret)
            return original_open(path, *args, **kwargs)

        with patch.object(Path, "open", failing_open):
            with redirect_stdout(stdout), redirect_stderr(stderr):
                assert automatic_hook(settings, dict(envelope, event_id="diagnostic-io")) == {}
            with patch("agent_memory.runtime.MemoryStore", side_effect=injected):
                with redirect_stderr(stderr):
                    try:
                        automatic_hook(settings, dict(envelope, event_id="diagnostic-io-error"))
                    except OSError as error:
                        assert error is injected
                    else:
                        raise AssertionError("diagnostic I/O must preserve the original failure")
        assert any(path.parent.name == "diagnostics" for path in failed_paths)
        assert any(path.parent.name == "failures" for path in failed_paths)
        assert "log=unavailable" in stderr.getvalue()

        request = root / "request.json"
        request.write_text(json.dumps(dict(envelope, event_id="cli-failure")), encoding="utf-8")
        cli_stdout, cli_stderr = io.StringIO(), io.StringIO()
        with patch("agent_memory.runtime.MemoryStore", side_effect=injected):
            with redirect_stdout(cli_stdout), redirect_stderr(cli_stderr):
                assert cli_main([
                    "auto-hook", "--worktree-root", str(root), "--input", str(request),
                ]) == 1
        assert cli_stdout.getvalue() == ""
        assert "invocation=" in cli_stderr.getvalue()
        assert secret not in cli_stderr.getvalue()
        request.write_text(json.dumps(dict(envelope, event_id="locked")), encoding="utf-8")
        store = MemoryStore(settings.store)
        started = time.monotonic()
        with store.transaction():
            locked = subprocess.run(
                [sys.executable, "-m", "agent_memory", "auto-hook", "--worktree-root", str(root),
                 "--input", str(request)], capture_output=True, text=True, timeout=12,
            )
        assert locked.returncode == 1 and locked.stdout == ""
        assert time.monotonic() - started < 12
        lock_failure = next(
            stream[-1] for stream in records(root)
            if stream[0]["identity_hashes"]["event_id"] == hashlib.sha256(b"locked").hexdigest()
        )
        assert lock_failure["stage"] == "failed_unknown"
        assert lock_failure["failed_stage"] == "store_initializing"
        assert lock_failure["error_type"] == "StoreError"
        assert lock_failure["reason_code"] in {"store_lock_timeout", "store_deadline_exceeded"}
        assert f"reason_code={lock_failure['reason_code']}" in locked.stderr
        assert lock_failure["invocation"] in locked.stderr
        assert not any(event.idempotency_key == "codex:locked" for event in store.read_events(settings.scope("s", "s", "t")))

        maintenance_child = subprocess.Popen(
            [sys.executable, __file__, "--child", str(root), "maintenance"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        try:
            maintenance_event = hashlib.sha256(b"kill-maintenance").hexdigest()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                streams = [
                    stream for stream in records(root)
                    if stream and stream[0]["identity_hashes"]["event_id"] == maintenance_event
                ]
                if streams and streams[0][-1]["stage"] == "persisted":
                    break
                if maintenance_child.poll() is not None:
                    raise AssertionError(maintenance_child.communicate())
                time.sleep(0.01)
            else:
                raise AssertionError("maintenance child did not reach persisted")
            maintenance_request = root / "maintenance-request.json"
            maintenance_request.write_text(
                json.dumps(dict(envelope, event_id="maintenance-contender", tool_use_id="maintenance-contender")),
                encoding="utf-8",
            )
            started = time.monotonic()
            contender = subprocess.run(
                [sys.executable, "-m", "agent_memory", "auto-hook", "--worktree-root", str(root),
                 "--input", str(maintenance_request)], capture_output=True, text=True, timeout=12,
            )
            assert contender.returncode == 0 and contender.stdout == "{}\n" and contender.stderr == "", (
                contender.returncode, contender.stdout, contender.stderr,
            )
            assert time.monotonic() - started < 4
        finally:
            if maintenance_child.poll() is None:
                maintenance_child.kill()
            maintenance_child_stdout, maintenance_child_stderr = maintenance_child.communicate(timeout=3)
            assert not maintenance_child_stdout and not maintenance_child_stderr

        baseline_events = store.read_events(settings.scope("s", "s", "t"))
        baseline_cursor = max((event.store_sequence or 0 for event in baseline_events), default=0)
        baseline_checkpoint = store.load_checkpoint(settings.scope("s", "s", "t"))
        baseline_semantic_cursor = baseline_checkpoint.last_semantic_cursor if baseline_checkpoint else 0
        for boundary, stage in (("before", "store_initializing"), ("after", "persisted")):
            child = subprocess.Popen(
                [sys.executable, __file__, "--child", str(root), boundary],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
            try:
                expected = hashlib.sha256(f"kill-{boundary}".encode()).hexdigest()
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    streams = [
                        stream for stream in records(root)
                        if stream and stream[0]["identity_hashes"]["event_id"] == expected
                    ]
                    if streams and streams[0][-1]["stage"] == stage:
                        break
                    if child.poll() is not None:
                        raise AssertionError(child.communicate())
                    time.sleep(0.01)
                else:
                    raise AssertionError(f"child did not reach {stage}")
                child.kill()
                child_stdout, child_stderr = child.communicate(timeout=3)
                assert child.returncode != 0
                assert not child_stdout and not child_stderr
                killed = next(
                    stream for stream in records(root)
                    if stream and stream[0]["identity_hashes"]["event_id"] == expected
                )
                assert killed[-1]["stage"] == stage
                assert not any(record["stage"] in {"complete", "failed_unknown"} for record in killed)
                present = any(
                    event.idempotency_key == f"codex:kill-{boundary}"
                    for event in store.read_events(settings.scope("s", "s", "t"))
                )
                assert present == (boundary == "after")
                recovered = CodexTrellisAdapter(
                    MemoryStore(settings.store), settings.scope("s", "s", "t")
                ).recovery_view(worktree_root=root)
                rendered = recovered.render(max_chars=6000)
                recovered_checkpoint = recovered.checkpoint
                assert recovered.source_scope == settings.scope("s", "s", "t")
                assert recovered.persisted_cursor == baseline_cursor + (1 if boundary == "after" else 0)
                assert recovered_checkpoint is not None
                assert recovered_checkpoint.last_persisted_event_cursor == baseline_checkpoint.last_persisted_event_cursor
                assert recovered_checkpoint.last_semantic_cursor == baseline_semantic_cursor
                assert "authority:" in rendered
                assert "verification: unknown" in rendered
                assert "first_action:" in rendered
                if boundary == "before":
                    assert not present
                    assert recovered.persisted_cursor == baseline_cursor
                    assert recovered_checkpoint.last_persisted_event_cursor == baseline_checkpoint.last_persisted_event_cursor
                    assert recovered_checkpoint.last_semantic_cursor == baseline_semantic_cursor
                    assert "first_action: reconcile gaps" in rendered
                else:
                    assert present
                    assert recovered.persisted_cursor == baseline_cursor + 1
                    assert recovered_checkpoint.last_persisted_event_cursor < recovered.persisted_cursor
                    assert recovered_checkpoint.last_semantic_cursor < recovered.persisted_cursor
                    assert "semantic_backlog" in recovered.gaps
                    assert "first_action: reconcile gaps" in rendered
            finally:
                if child.poll() is None:
                    child.kill()
                    child.communicate(timeout=3)

        diagnostic_root = root / ".agent-memory/diagnostics"
        failure_summary = diagnostic_root / "failures" / f'{failed[-1]["invocation"]}.jsonl'
        retained_failure = failure_summary.read_bytes()
        retained_lag = diagnostic_root / "failures" / f'{lag["invocation"]}.jsonl'
        for index in range(129):
            with redirect_stdout(stdout), redirect_stderr(stderr):
                assert automatic_hook(settings, dict(envelope, event_id=f"retention-{index}")) == {}
        assert len(list(diagnostic_root.glob("*.jsonl"))) == 128
        assert not (diagnostic_root / f'{failed[-1]["invocation"]}.jsonl').exists()
        assert failure_summary.read_bytes() == retained_failure
        assert retained_lag.exists()
        assert (diagnostic_root / "failures" / f'{ended[-1]["invocation"]}.jsonl').exists()
        assert len(list((diagnostic_root / "failures").glob("*.jsonl"))) <= RETENTION_LIMITS["failures"]
        summary = diagnostic_summary(settings.store)
        assert summary["unknown_count"] == 3
        assert summary["derived_lag_count"] >= 1
        assert summary["retention"]["observed_evictions_lower_bound"]["recent"] > 0
        assert summary["retention"]["history_complete"] is False
        assert all(item["host_delivery"] == "unknown" for item in summary["invocations"])
        before_report = {path: path.read_bytes() for path in diagnostic_root.rglob("*.jsonl")}
        report_stdout = io.StringIO()
        with redirect_stdout(report_stdout):
            assert cli_main(["diagnostics", "--worktree-root", str(root)]) == 0
        assert json.loads(report_stdout.getvalue()) == summary
        assert before_report == {path: path.read_bytes() for path in diagnostic_root.rglob("*.jsonl")}
        diagnostics = "".join(
            path.read_text(encoding="utf-8") for path in diagnostic_root.rglob("*.jsonl")
        )
        assert secret not in diagnostics + stderr.getvalue() + locked.stderr
        assert not stdout.getvalue()
    with TemporaryDirectory(prefix="agent-memory-retention-") as directory:
        root = Path(directory)
        pending = HookDiagnostic(root, {"hook_event_name": "PreCompact", "session_id": "s"})
        for _index in range(130):
            completed = HookDiagnostic(root, {"hook_event_name": "Stop", "session_id": "s"})
            completed.mark("complete")
        assert pending.pending_path.exists()
        summary = diagnostic_summary(root)
        assert summary["unknown_count"] == 1
        assert any(item["invocation"] == pending.invocation and item["started"] for item in summary["invocations"])
        with patch.dict(RETENTION_LIMITS, {"pending": 2, "failures": 2}):
            for _index in range(4):
                HookDiagnostic(root, {"hook_event_name": "PreCompact", "session_id": "s"})
                failed = HookDiagnostic(root, {"hook_event_name": "Stop", "session_id": "s"})
                with redirect_stderr(io.StringIO()):
                    failed.mark("failed_unknown", error=OSError("synthetic"))
        assert len(list((root / "diagnostics/pending").glob("*.jsonl"))) <= 2
        assert len(list((root / "diagnostics/failures").glob("*.jsonl"))) <= 2
        summary = diagnostic_summary(root)
        assert summary["retention"]["observed_evictions_lower_bound"]["pending"] > 0
        assert summary["retention"]["observed_evictions_lower_bound"]["failures"] > 0


def child(root: Path, boundary: str) -> None:
    target = "agent_memory.runtime.MemoryStore" if boundary == "before" else "agent_memory.runtime._maintain_hook"
    with patch(target, side_effect=lambda *args, **kwargs: time.sleep(30)):
        automatic_hook(HookSettings.load(root), {
            "hook_event_name": "PreToolUse", "session_id": "s",
            "event_id": f"kill-{boundary}", "tool_use_id": f"kill-{boundary}",
            "tool_name": "Bash", "tool_input": {"command": "synthetic-kill"},
            "cwd": str(root),
        })


if __name__ == "__main__":
    if len(sys.argv) > 1:
        child(Path(sys.argv[2]), sys.argv[3])
    else:
        run()

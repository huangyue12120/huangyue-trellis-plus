"""Opt-in, bounded, body-free workflow traces, independent of durable memory."""

from __future__ import annotations

import argparse
import functools
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

OWNER = "agent-memory-workflow-trace"
MAX_BYTES = 1024 * 1024
MAX_RUNS = 20
STATUSES = {"started", "passed", "failed", "skipped", "not_triggered", "not_delivered", "unknown"}
COMPONENTS = {"task", "hook", "skill", "tool", "agent", "compact", "memory", "checkpoint", "recovery", "release"}
SOURCES = {"observed", "synthetic", "host_unavailable"}
TASK_COMMANDS = {"create", "start", "current", "finish", "archive", "rename", "set-meta", "set-branch",
                 "set-base-branch", "set-scope", "add-subtask", "remove-subtask", "list", "list-archive",
                 "add-context", "validate", "list-context"}
MEMORY_COMMANDS = {"capture", "sync", "semantic", "checkpoint", "recover", "hook", "auto-hook", "doctor", "capabilities",
                   "diagnostics", "install", "trellis", "engineering-record", "engineering-transition",
                   "engineering-handoff", "engineering-resume", "engineering-status", "engineering-recover",
                   "verification-start", "verification-terminal", "verification-failure",
                   "verification-assess", "verification-reevaluate", "deliberation-record",
                   "intent-view", "intent-render", "correction-view", "correction-render", "manifest",
                   "project-create", "project-review", "project-lifecycle", "project-conflict",
                   "project-resolve-conflict", "project-retrieve", "project-render", "project-status",
                   "disclosure-preview", "disclosure-authorize", "disclosure-audit",
                   "purge-preview", "purge-execute", "purge-restore", "retention"}
HOOK_STAGES = {"started", "disabled", "store_initializing", "lock_pending", "lock_acquired", "binding_pending",
               "capture_pending", "persisted", "snapshot_pending", "snapshot", "checkpoint_pending",
               "checkpoint", "recovery_pending", "recovery", "checkpoint_lag", "derived_work_deferred",
               "deferred_with_lag", "complete", "complete_with_lag", "failed_unknown"}
OPERATIONS = {f"task.{name}" for name in TASK_COMMANDS} | {f"memory.{name}" for name in MEMORY_COMMANDS}
OPERATIONS |= {f"hook.{name}" for name in HOOK_STAGES}
OPERATIONS |= {"trace.run", "skill.invoke", "tool.invoke", "agent.invoke", "compact.pre", "compact.post",
               "host.boundary", "opencode.debug", "release.plan", "release.build", "release.pack",
               "release.install", "release.update", "release.rollback", "release.evidence", "unknown"}
REASONS = {"observed", "completed", "nonzero_exit", "exception", "timeout", "host_unavailable",
           "missing_terminal", "disabled", "deferred", "unknown"}
INHERIT_PARENT = object()


def body_hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), default=str).encode()).hexdigest()


def _uuid(value: Any) -> str:
    if not isinstance(value, str) or str(uuid.UUID(value)) != value:
        raise ValueError("invalid trace identifier")
    return value


def _safe(path: Path) -> Path:
    absolute = path.expanduser().absolute()
    if any(item.is_symlink() for item in (absolute, *absolute.parents)):
        raise ValueError("trace symlinks are not allowed")
    return Path(os.path.abspath(absolute))


def _base(store: str | Path, worktree: str | Path = ".") -> Path:
    base = _safe(Path(store)) / "workflow-traces"
    root = Path(worktree).resolve()
    for parent in (root, *root.parents):
        if (parent / ".git").exists() or (parent / ".trellis").is_dir():
            root = parent
            break
    if base == root or root in base.parents:
        raise ValueError("trace storage must be outside the worktree")
    return _safe(base)


def _read_config(base: Path) -> dict[str, Any]:
    filename = _safe(base / "config.json")
    if not filename.exists():
        return {"schema_version": 1, "owner": OWNER, "enabled": False}
    if not filename.is_file() or filename.stat().st_nlink != 1 or filename.stat().st_size > 4096:
        raise ValueError("invalid trace configuration")
    value = json.loads(filename.read_text(encoding="utf8"))
    if not isinstance(value, dict) or value.get("schema_version") != 1 or value.get("owner") != OWNER:
        raise ValueError("unsupported trace configuration")
    if type(value.get("enabled")) is not bool:
        raise ValueError("invalid trace mode")
    if set(value) - {"schema_version", "owner", "enabled", "run_id"}:
        raise ValueError("unsupported trace configuration fields")
    if value.get("run_id") is not None:
        _uuid(value["run_id"])
    return value


def _atomic(filename: Path, value: dict[str, Any]) -> None:
    _safe(filename)
    descriptor, temporary = tempfile.mkstemp(dir=filename.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf8") as stream:
            stream.write(json.dumps(value, sort_keys=True) + "\n")
        os.replace(temporary, filename)
    finally:
        Path(temporary).unlink(missing_ok=True)


@contextmanager
def _write_lock(base: Path) -> Any:
    lock = _safe(base / ".write-lock")
    lock.mkdir(mode=0o700)
    try:
        yield
    finally:
        try:
            lock.rmdir()
        except OSError:
            pass


def _scope_values(scope: dict[str, Any] | None) -> dict[str, Any]:
    root = Path.cwd().resolve()
    for parent in (root, *root.parents):
        if (parent / ".git").exists() or (parent / ".trellis").is_dir():
            root = parent
            break
    values = {
        "project": os.environ.get("AGENT_MEMORY_TRACE_PROJECT_ID", str(root)),
        "worktree": os.environ.get("AGENT_MEMORY_TRACE_WORKTREE_ID", str(root)),
        "task": os.environ.get("AGENT_MEMORY_TRACE_TASK_ID", "unknown"),
        "session": os.environ.get("AGENT_MEMORY_TRACE_SESSION_ID")
        or os.environ.get("CODEX_THREAD_ID") or os.environ.get("CLAUDE_CODE_SESSION_ID") or "unknown",
    }
    values.update({key: value for key, value in (scope or {}).items() if value is not None})
    return values


class WorkflowTrace:
    def __init__(self, base: Path, run_id: str) -> None:
        self.base = _safe(base)
        self.run_id = _uuid(run_id)
        self.scope = _scope_values(None)

    @classmethod
    def from_environment(cls) -> WorkflowTrace | None:
        if os.environ.get("AGENT_MEMORY_TRACE") == "0" or not os.environ.get("AGENT_MEMORY_TRACE_STORE"):
            return None
        try:
            base = _base(os.environ["AGENT_MEMORY_TRACE_STORE"])
            config = _read_config(base)
            mode = os.environ.get("AGENT_MEMORY_TRACE")
            if mode not in (None, "1") or (mode != "1" and not config["enabled"]):
                return None
            run_id = os.environ.get("AGENT_MEMORY_TRACE_RUN_ID") or config.get("run_id")
            if not isinstance(run_id, str):
                return None
            return cls(base, run_id)
        except (OSError, ValueError, TypeError):
            return None

    def emit(self, component: str, operation: str, status: str, *, event_id: str | None = None,
             parent_event_id: Any = INHERIT_PARENT, duration_ms: float = 0, input_value: Any = None,
             output_value: Any = None, scope: dict[str, Any] | None = None, reason_code: str = "observed",
             source: str = "observed", attempt: int = 1, event_kind: str = "span") -> bool:
        try:
            _safe(self.base).mkdir(parents=True, exist_ok=True, mode=0o700)
            with _write_lock(self.base):
                directory = _safe(self.base / self.run_id)
                if not directory.exists() and len(_runs(self.base)) >= MAX_RUNS:
                    return False
                directory.mkdir(exist_ok=True, mode=0o700)
                filename = _safe(directory / "events.jsonl")
                size = filename.stat().st_size if filename.exists() else 0
                if size >= MAX_BYTES or (filename.exists() and (not filename.is_file() or filename.stat().st_nlink != 1)):
                    return False
                parent = os.environ.get("AGENT_MEMORY_TRACE_PARENT_ID") if parent_event_id is INHERIT_PARENT else parent_event_id
                identities = {**self.scope, **{key: value for key, value in (scope or {}).items() if value is not None}}
                record = {
                    "schema_version": 1, "run_id": self.run_id,
                    "event_id": _uuid(event_id) if event_id else str(uuid.uuid4()),
                    "parent_event_id": _uuid(parent) if parent else None,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "sequence": (filename.read_bytes().count(b"\n") if size else 0) + 1,
                    "component": component if component in COMPONENTS else "hook",
                    "operation": operation if operation in OPERATIONS else "unknown",
                    "event_kind": event_kind if event_kind in {"span", "observation"} else "observation",
                    "status": status if status in STATUSES else "unknown",
                    "duration_ms": round(max(0, min(float(duration_ms), 86400000)), 3),
                    "attempt": max(1, min(int(attempt), 100)),
                    "scope_hashes": {key: body_hash(identities[key])
                                     for key in ("project", "worktree", "task", "session")},
                    "input_hash": body_hash(input_value) if input_value is not None else None,
                    "output_hash": body_hash(output_value) if output_value is not None else None,
                    "reason_code": reason_code if reason_code in REASONS else "unknown",
                    "source": source if source in SOURCES else "host_unavailable",
                    "artifact_refs": [], "redaction": "body_free",
                }
                encoded = (json.dumps(record, sort_keys=True) + "\n").encode()
                if len(encoded) > 4096 or size + len(encoded) > MAX_BYTES:
                    return False
                descriptor = os.open(filename, os.O_WRONLY | os.O_APPEND | os.O_CREAT |
                                     getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0), 0o600)
                with os.fdopen(descriptor, "ab") as stream:
                    stream.write(encoded)
                return True
        except Exception:
            return False


class TraceSpan:
    def __init__(self, component: str, operation: str, *, input_value: Any = None,
                 source: str = "observed", attempt: int = 1) -> None:
        self.trace = WorkflowTrace.from_environment()
        self.component, self.operation, self.source = component, operation, source
        self.event_id = str(uuid.uuid4())
        self.previous = os.environ.get("AGENT_MEMORY_TRACE_PARENT_ID")
        self.started = time.monotonic()
        self.result = 0
        self.attempt = attempt
        try:
            if self.trace and self.trace.emit(component, operation, "started", event_id=self.event_id,
                                              parent_event_id=self.previous, input_value=input_value,
                                              source=source, attempt=attempt):
                os.environ["AGENT_MEMORY_TRACE_PARENT_ID"] = self.event_id
            else:
                self.trace = None
        except Exception:
            self.trace = None

    def __enter__(self) -> TraceSpan:
        return self

    def __exit__(self, error_type: Any, error: Any, traceback: Any) -> None:
        if not self.trace:
            return
        exit_code = error.code if isinstance(error, SystemExit) else self.result
        failed = bool(exit_code) if isinstance(error, SystemExit) else bool(error_type or exit_code)
        reason = "timeout" if isinstance(error, subprocess.TimeoutExpired) else "nonzero_exit" if isinstance(error, SystemExit) and failed else "exception" if error_type and not isinstance(error, SystemExit) else "nonzero_exit" if failed else "completed"
        try:
            self.trace.emit(self.component, self.operation, "failed" if failed else "skipped" if isinstance(error, SystemExit) else "passed",
                            event_id=self.event_id, parent_event_id=self.previous,
                            duration_ms=(time.monotonic() - self.started) * 1000,
                            reason_code=reason, output_value={"exit_code": exit_code},
                            source=self.source, attempt=self.attempt)
        except Exception:
            pass
        finally:
            if self.previous is None:
                os.environ.pop("AGENT_MEMORY_TRACE_PARENT_ID", None)
            else:
                os.environ["AGENT_MEMORY_TRACE_PARENT_ID"] = self.previous


def traced_memory_main(function: Any) -> Any:
    @functools.wraps(function)
    def invoke(argv: list[str] | None = None) -> int:
        arguments = sys.argv[1:] if argv is None else argv
        position = 0
        while position < len(arguments):
            item = arguments[position]
            if item in {"--store", "--scope"}:
                position += 2
            elif item.startswith(("--store=", "--scope=")):
                position += 1
            else:
                break
        command = arguments[position] if position < len(arguments) and arguments[position] in MEMORY_COMMANDS else "unknown"
        component = "checkpoint" if command in {"checkpoint", "engineering-resume"} else "recovery" if command in {"recover", "engineering-recover"} else "memory"
        with TraceSpan(component, f"memory.{command}", input_value=arguments) as span:
            span.result = function(argv)
            return span.result
    return invoke


def _runs(base: Path) -> list[Path]:
    runs = []
    for child in base.iterdir():
        _safe(child)
        if child.name == "config.json" and child.is_file():
            continue
        if child.name == ".write-lock" and child.is_dir():
            continue
        _uuid(child.name)
        if not child.is_dir() or any(item.name != "events.jsonl" or not _safe(item).is_file() or item.stat().st_nlink != 1 for item in child.iterdir()):
            raise ValueError("unowned or busy trace directory")
        runs.append(child)
    return sorted(runs, key=lambda item: item.stat().st_mtime_ns)


def trace_report(base: Path, run_id: str) -> dict[str, Any]:
    filename = _safe(base / _uuid(run_id) / "events.jsonl")
    if not filename.exists():
        return {"status": "unknown", "reason_code": "missing_trace", "events": 0}
    if not filename.is_file() or filename.stat().st_nlink != 1 or filename.stat().st_size > MAX_BYTES:
        raise ValueError("invalid or oversized trace")
    terminals: dict[str, dict[str, Any]] = {}
    counts: dict[str, int] = {}
    total = 0
    contents = filename.read_bytes()
    try:
        lines = contents.decode("utf8").splitlines()
    except UnicodeError:
        return {"status": "unknown", "reason_code": "malformed_trace", "events": 0}
    for line in lines:
        try:
            record = json.loads(line)
            if not isinstance(record, dict) or record.get("schema_version") != 1 or record.get("run_id") != run_id:
                return {"status": "unknown", "reason_code": "unsupported_schema", "events": total}
            event_id = _uuid(record.get("event_id"))
            status = record.get("status") if record.get("status") in STATUSES else "unknown"
            reason = record.get("reason_code") if record.get("reason_code") in REASONS else "unknown"
            component_value = record.get("component")
            component = component_value if isinstance(component_value, str) and component_value in COMPONENTS else "unknown"
            operation_value = record.get("operation")
            operation = operation_value if isinstance(operation_value, str) and operation_value in OPERATIONS else "unknown"
            source_value = record.get("source")
            source = source_value if isinstance(source_value, str) and source_value in SOURCES else "host_unavailable"
            kind = record.get("event_kind", "span")
            if kind not in {"span", "observation"}:
                return {"status": "unknown", "reason_code": "unsupported_schema", "events": total}
        except (ValueError, TypeError):
            return {"status": "unknown", "reason_code": "malformed_trace", "events": total}
        terminals[event_id] = {
            "event_id": event_id, "event_kind": kind, "component": component,
            "operation": operation, "source": source,
            "status": "unknown" if status == "started" else status,
            "reason_code": "missing_terminal" if status == "started" else reason,
        }
        counts[component] = counts.get(component, 0) + 1
        total += 1
    outcomes = list(terminals.values())
    unknown_spans = sum(item["status"] == "unknown" for item in outcomes if item["event_kind"] == "span")
    unknown_observations = sum(item["status"] == "unknown" for item in outcomes if item["event_kind"] == "observation")
    host_gaps = [item for item in outcomes if item["source"] == "host_unavailable" or item["status"] == "not_delivered"]
    return {"schema_version": 1, "run_id": run_id, "events": total, "components": counts,
            "status": "unknown" if unknown_spans or unknown_observations or host_gaps else "observed",
            "coverage": "repository_boundaries_only", "host_gaps": host_gaps,
            "outcomes": outcomes, "unknown": unknown_spans + unknown_observations,
            "unknown_spans": unknown_spans, "unknown_observations": unknown_observations,
            "observations": sum(item["event_kind"] == "observation" for item in outcomes),
            "sha256": hashlib.sha256(contents).hexdigest(),
            "limitations": ["Only repository-owned boundaries are observed; absent live host events are not successes."]}


def _run_bounded(arguments: list[str], timeout: float) -> int:
    process = subprocess.Popen(arguments, start_new_session=os.name == "posix")
    try:
        return process.wait(timeout=timeout)
    except BaseException:
        try:
            if os.name == "posix":
                os.killpg(process.pid, signal.SIGKILL)
            else:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)],
                               capture_output=True, timeout=5, check=False)
        except (OSError, subprocess.TimeoutExpired):
            pass
        try:
            process.kill()
        except OSError:
            pass
        try:
            process.wait(timeout=1)
        except (OSError, subprocess.TimeoutExpired):
            pass
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True)
    parser.add_argument("--worktree-root", default=".")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("enable")
    commands.add_parser("disable")
    commands.add_parser("status")
    report = commands.add_parser("report"); report.add_argument("--run")
    cleanup = commands.add_parser("cleanup"); cleanup.add_argument("--run"); cleanup.add_argument("--keep", type=int, default=10)
    event = commands.add_parser("event")
    event.add_argument("--component", required=True, choices=sorted(COMPONENTS))
    event.add_argument("--operation", default="host.boundary", choices=sorted(OPERATIONS))
    event.add_argument("--status", required=True, choices=sorted(STATUSES - {"started"}))
    event.add_argument("--source", default="host_unavailable", choices=sorted(SOURCES))
    command = commands.add_parser("run")
    command.add_argument("--component", required=True, choices=sorted(COMPONENTS))
    command.add_argument("--operation", default="trace.run", choices=sorted(OPERATIONS))
    command.add_argument("--source", default="observed", choices=sorted(SOURCES))
    command.add_argument("--timeout", type=float, default=60)
    command.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    try:
        base = _base(args.store, args.worktree_root)
        config = _read_config(base)
        if args.command in {"enable", "disable"}:
            base.mkdir(parents=True, exist_ok=True, mode=0o700)
            with _write_lock(base):
                config = _read_config(base)
                if args.command == "enable":
                    if len(_runs(base)) >= MAX_RUNS:
                        raise ValueError("trace retention limit reached; disable and cleanup old runs")
                    config["run_id"] = str(uuid.uuid4())
                config["enabled"] = args.command == "enable"
                _atomic(base / "config.json", config)
            result = config
        elif args.command == "status":
            result = config
        elif args.command == "report":
            run_id = args.run if isinstance(args.run, str) else config.get("run_id")
            result = trace_report(base, run_id) if isinstance(run_id, str) else {
                "status": "unknown", "reason_code": "missing_trace", "events": 0,
            }
        elif args.command == "cleanup":
            if args.keep < 0 or args.keep > MAX_RUNS:
                raise ValueError("invalid retention count")
            selected = []
            if base.exists():
                with _write_lock(base):
                    config = _read_config(base)
                    runs = _runs(base)
                    selected = [base / _uuid(args.run)] if args.run else runs[:max(0, len(runs) - args.keep)]
                    if config["enabled"] and any(item.name == config.get("run_id") for item in selected):
                        raise ValueError("disable the selected run before cleanup")
                    if os.environ.get("AGENT_MEMORY_TRACE") == "1":
                        active = os.environ.get("AGENT_MEMORY_TRACE_RUN_ID") or config.get("run_id")
                        if any(item.name == active for item in selected):
                            raise ValueError("disable the environment-selected run before cleanup")
                    for directory in selected:
                        if directory not in runs:
                            raise ValueError("unowned trace directory")
                    for directory in selected:
                        shutil.rmtree(directory)
            result = {"deleted_runs": len(selected), "memory_deleted": False}
        else:
            os.environ["AGENT_MEMORY_TRACE_STORE"] = str(Path(args.store).expanduser().absolute())
            trace = WorkflowTrace.from_environment()
            if not trace:
                raise ValueError("trace is disabled or incompatible")
            if args.command == "event":
                if not trace.emit(args.component, args.operation, args.status, source=args.source,
                                  event_kind="observation",
                                  reason_code="host_unavailable" if args.source == "host_unavailable" else "observed"):
                    raise ValueError("trace write unavailable")
                result = {"recorded": True}
            else:
                arguments = args.arguments[1:] if args.arguments[:1] == ["--"] else args.arguments
                if not arguments or not 0 < args.timeout <= 300:
                    raise ValueError("bounded command required")
                with TraceSpan(args.component, args.operation, input_value=arguments, source=args.source) as span:
                    span.result = _run_bounded(arguments, args.timeout)
                    return span.result
        print(json.dumps(result, sort_keys=True))
        return 0
    except (OSError, ValueError, TypeError, subprocess.TimeoutExpired) as error:
        print(f"workflow-trace: operation unavailable ({type(error).__name__})", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Bounded, body-free hook phase records; missing terminal means unknown."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .store import StoreError
from .workflow_trace import WorkflowTrace

TERMINALS = {"complete", "complete_with_lag", "deferred_with_lag", "failed_unknown", "disabled"}
RETENTION_LIMITS = {"recent": 128, "pending": 512, "failures": 256, "retention": 128}
MAX_RECORD_BYTES = 65536


def identity_hash(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode()).hexdigest()


class HookDiagnostic:
    def __init__(self, root: Path, envelope: dict[str, Any]) -> None:
        self.started = time.monotonic()
        self.invocation = str(uuid.uuid4())
        self.workflow_trace = WorkflowTrace.from_environment()
        self.trace_parent = os.environ.get("AGENT_MEMORY_TRACE_PARENT_ID")
        self.directory = root / "diagnostics"
        self.path = self.directory / f"{self.invocation}.jsonl"
        self.failure_path = self.directory / "failures" / self.path.name
        self.pending_path = self.directory / "pending" / self.path.name
        self.log_path: Path | None = None
        self.stage = "started"
        self.last_mark = self.started
        self.history: list[dict[str, Any]] = []
        self.has_lag = False
        self.has_failure = False
        self.metadata: dict[str, Any] = {
            "organization_mode": "explicit", "semantic_replay": "not_run",
            "host_delivery": "unknown",
            "recovery_attempted": False, "recovery_output_state": "not_generated",
            "budget_ms": 3000 if envelope.get("hook_event_name") == "SessionEnd" else 9000,
            "event_identity_source": "native" if envelope.get("event_id") else "envelope_fingerprint",
            "envelope_hash": identity_hash(envelope),
            "agent_role": "subagent" if envelope.get("agent_id") not in (None, envelope.get("session_id")) else "root",
        }
        for name, allowed in (
            ("source", {"startup", "resume", "compact", "clear", "unknown"}),
            ("trigger", {"auto", "manual", "automatic", "unknown"}),
        ):
            value = envelope.get(name)
            self.metadata[name] = value if isinstance(value, str) and value in allowed else "unknown"
        handler = envelope.get("hook_event_name")
        self.handler = handler if isinstance(handler, str) and handler in {
            "SessionStart", "SubagentStart", "UserPromptSubmit", "PreToolUse",
            "PostToolUse", "PreCompact", "PostCompact", "Stop", "SubagentStop", "SessionEnd",
        } else "unknown"
        identities = {name: envelope.get(name) for name in (
            "session_id", "agent_id", "event_id", "tool_use_id", "parent_agent_id",
        )}
        identities["agent_id"] = identities["agent_id"] or identities["session_id"]
        self.identity = {
            name: hashlib.sha256(str(value if value is not None else "unknown").encode()).hexdigest()
            for name, value in identities.items()
        }
        self.mark("started")
        self._retain(self.directory, RETENTION_LIMITS["recent"], "recent")
        self._retain(self.pending_path.parent, RETENTION_LIMITS["pending"], "pending")

    def mark(self, stage: str, *, durable: bool | None = None,
             cursor: int | None = None, quality: str | None = None,
             error: BaseException | None = None) -> None:
        if stage == "checkpoint_lag" or stage == "derived_work_deferred":
            self.has_lag = True
        if stage == "complete" and self.has_lag:
            stage = "complete_with_lag"
        now = time.monotonic()
        record = {
            "schema_version": 2,
            "invocation": self.invocation, "stage": stage,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "pid": os.getpid(), "handler": self.handler,
            "elapsed_ms": round((now - self.started) * 1000, 3),
            "previous_stage": self.stage,
            "stage_duration_ms": round((now - self.last_mark) * 1000, 3),
            "remaining_budget_ms": round(max(0, self.metadata["budget_ms"] - (now - self.started) * 1000), 3),
            "identity_hashes": self.identity,
            **self.metadata,
        }
        self.last_mark = now
        if error is not None:
            record["failed_stage"] = self.stage
            record["error_type"] = type(error).__name__
            reason_code = "unknown"
            if isinstance(error, StoreError) and len(error.args) == 1 and type(error.args[0]) is str:
                reason_code = {
                    "store lock timeout; persistence unknown": "store_lock_timeout",
                    "store lock timeout; event not persisted by this transaction": "store_lock_timeout",
                    "store deadline exceeded; event persistence unknown": "store_deadline_exceeded",
                    "derived work budget exhausted": "derived_budget_exhausted",
                }.get(error.args[0], "unknown")
            record["reason_code"] = reason_code
            if isinstance(error, OSError) and type(error.errno) is int:
                record["errno"] = error.errno
        self.stage = stage
        for name, value in (("durable", durable), ("cursor", cursor), ("quality", quality)):
            if value is not None:
                record[name] = value
                self.metadata[name] = value
        record["terminal"] = stage in TERMINALS
        if self.workflow_trace:
            component = "compact" if self.handler in {"PreCompact", "PostCompact"} else "tool" if self.handler in {"PreToolUse", "PostToolUse"} else "agent" if self.handler in {"SubagentStart", "SubagentStop"} else "checkpoint" if "checkpoint" in stage else "recovery" if "recovery" in stage else "memory" if stage in {"capture_pending", "persisted", "snapshot"} else "hook"
            status = "started" if stage == "started" else "skipped" if stage == "disabled" else "passed" if stage in {"complete", "complete_with_lag", "persisted", "snapshot", "checkpoint", "recovery"} else "unknown"
            self.workflow_trace.emit(component, f"hook.{stage}", status,
                                     event_id=self.invocation if stage == "started" or stage in TERMINALS else None,
                                     parent_event_id=self.trace_parent if stage == "started" or stage in TERMINALS else self.invocation,
                                     event_kind="span" if stage == "started" or stage in TERMINALS else "observation",
                                     duration_ms=record["elapsed_ms"], input_value=self.metadata["envelope_hash"],
                                     reason_code="exception" if error else "deferred" if self.has_lag else "observed")
        record["derived_lag"] = self.has_lag
        self.history.append(record)
        primary_written = self._write_record(self.path, record)
        if primary_written:
            self.log_path = self.path
        pending_written = self._write_record(self.pending_path, record)
        failure_written = False
        if error is not None or self.has_lag or self.has_failure:
            new_failure = not self.has_failure
            self.has_failure = True
            written = True
            for item in self.history if new_failure else [record]:
                written = self._write_record(self.failure_path, item) and written
            if written:
                self.log_path = self.failure_path
                failure_written = True
        if error is not None:
            try:
                locator = json.dumps(str(self.log_path)) if self.log_path is not None else "unavailable"
                print(f"agent-memory: stage={stage} error_type={type(error).__name__} "
                      f"reason_code={record['reason_code']} "
                      f"invocation={self.invocation} log={locator}", file=sys.stderr)
            except (OSError, ValueError):
                pass
        if stage in TERMINALS:
            if pending_written:
                try:
                    if (primary_written and not self.has_failure) or failure_written:
                        self.pending_path.unlink(missing_ok=True)
                except OSError:
                    pass
            self._retain(self.directory, RETENTION_LIMITS["recent"], "recent")
            self._retain(self.failure_path.parent, RETENTION_LIMITS["failures"], "failures")

    def _write_record(self, path: Path, record: dict[str, Any]) -> bool:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            encoded = json.dumps(record, sort_keys=True) + "\n"
            if path.exists() and path.stat().st_size + len(encoded.encode()) > MAX_RECORD_BYTES:
                return False
            with path.open("a", encoding="utf-8") as stream:
                stream.write(encoded)
        except (OSError, ValueError):
            return False
        return True

    def _retain(self, directory: Path, limit: int, category: str) -> None:
        removed = 0
        try:
            files = sorted(directory.glob("*.jsonl"), key=lambda item: item.stat().st_mtime_ns)
            for old in files[:-limit]:
                old.unlink(missing_ok=True)
                removed += 1
            if removed:
                audit = self.directory / "retention" / self.path.name
                self._write_record(audit, {
                    "category": category, "removed": removed,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                })
                audits = sorted(audit.parent.glob("*.jsonl"), key=lambda item: item.stat().st_mtime_ns)
                for old in audits[:-RETENTION_LIMITS["retention"]]:
                    old.unlink(missing_ok=True)
        except OSError:
            pass


def diagnostic_summary(root: Path) -> dict[str, Any]:
    directory = root / "diagnostics"
    streams: dict[str, list[dict[str, Any]]] = {}
    malformed = 0
    for category in ("", "pending", "failures"):
        for path in (directory / category).glob("*.jsonl"):
            try:
                values = []
                for line in path.read_bytes()[:MAX_RECORD_BYTES].decode("utf-8").splitlines():
                    try:
                        value = json.loads(line)
                        if isinstance(value, dict):
                            values.append(value)
                        else:
                            malformed += 1
                    except ValueError:
                        malformed += 1
                if values and len(values) > len(streams.get(path.stem, [])):
                    streams[path.stem] = values
            except (OSError, UnicodeError):
                malformed += 1
    removed: Counter[str] = Counter()
    for path in (directory / "retention").glob("*.jsonl"):
        try:
            for line in path.read_bytes()[:MAX_RECORD_BYTES].decode("utf-8").splitlines():
                value = json.loads(line)
                if value.get("category") in RETENTION_LIMITS and type(value.get("removed")) is int:
                    removed[value["category"]] += value["removed"]
        except (OSError, UnicodeError, ValueError, AttributeError):
            malformed += 1
    invocations = []
    for invocation, values in sorted(streams.items()):
        first, last = values[0], values[-1]
        terminal = last.get("stage") in TERMINALS
        invocations.append({
            "invocation": invocation,
            "handler": first.get("handler", "unknown"),
            "started": any(value.get("stage") == "started" for value in values),
            "outcome": last.get("stage") if terminal else "unknown",
            "last_stage": last.get("stage"), "elapsed_ms": last.get("elapsed_ms"),
            "started_at": first.get("timestamp"), "last_at": last.get("timestamp"),
            "derived_lag": any(value.get("derived_lag") or value.get("stage") == "checkpoint_lag" for value in values),
            "identity_hashes": last.get("identity_hashes", {}),
            "scope_hash": last.get("scope_hash"), "source_scope_hash": last.get("source_scope_hash"),
            "binding": last.get("binding"), "binding_source": last.get("binding_source"),
            "source_selection": last.get("source_selection"),
            "agent_role": last.get("agent_role"), "effective_parent_hash": last.get("effective_parent_hash"),
            "envelope_hash": last.get("envelope_hash"), "source": last.get("source", "unknown"),
            "trigger": last.get("trigger", "unknown"), "receipt_status": last.get("receipt_status"),
            "idempotency_key_hash": last.get("idempotency_key_hash"),
            "event_identity_source": last.get("event_identity_source"),
            "organization_mode": last.get("organization_mode"),
            "semantic_replay": last.get("semantic_replay"),
            "quality": last.get("quality"), "remaining_budget_ms": last.get("remaining_budget_ms"),
            "receipt_event_hash": last.get("receipt_event_hash"), "cursor": last.get("cursor"),
            "checkpoint_persisted_cursor": last.get("checkpoint_persisted_cursor"),
            "semantic_cursor": last.get("semantic_cursor"), "semantic_backlog": last.get("semantic_backlog"),
            "recovery_output_chars": last.get("recovery_output_chars"),
            "recovery_output_hash": last.get("recovery_output_hash"),
            "host_delivery": "unknown",
            "reason_codes": sorted({value["reason_code"] for value in values if "reason_code" in value}),
        })
    outcomes = Counter(item["outcome"] for item in invocations)
    compaction_counts = Counter(
        item["handler"] if item["handler"] != "SessionStart" else "SessionStart:compact"
        for item in invocations
        if item["handler"] in {"PreCompact", "PostCompact"} or item["handler"] == "SessionStart" and item["source"] == "compact"
    )
    return {
        "schema_version": 1, "invocations": invocations, "retained_invocations": len(invocations),
        "terminal_count": len(invocations) - outcomes["unknown"], "unknown_count": outcomes["unknown"],
        "derived_lag_count": sum(item["derived_lag"] for item in invocations),
        "failure_count": outcomes["failed_unknown"],
        "missing_start_count": sum(not item["started"] for item in invocations),
        "outcome_counts": dict(outcomes), "malformed_records": malformed,
        "compaction_invocation_counts": dict(compaction_counts),
        "duplicate_receipt_count": sum(item["receipt_status"] == "duplicate" for item in invocations),
        "retention": {"file_limits": RETENTION_LIMITS, "bytes_per_file": MAX_RECORD_BYTES,
                      "observed_evictions_lower_bound": dict(removed),
                      "history_complete": False, "audit_window_bounded": True},
        "limits": ["retained local invocations only; absence does not prove host nondispatch",
                   "configuration/input parsing before diagnostic construction is unobserved",
                   "missing terminal means unknown; process may still be running",
                   "output generation does not prove host delivery",
                   "retention and diagnostic I/O failure can remove evidence"],
    }

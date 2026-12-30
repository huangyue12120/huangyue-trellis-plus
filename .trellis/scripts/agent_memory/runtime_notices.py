"""Bounded runtime status notices with per-agent startup deduplication."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping


ORIGINS = frozenset(("herdr", "host", "unknown"))
MCP_STATES = frozenset((
    "disabled", "configured-unverified", "discovered", "operation-observed",
    "failed", "unbound",
))
BACKEND_STATES = frozenset((
    "disabled", "not-configured", "unavailable", "fake", "native-experimental", "herdr-core",
))
BINDING_STATES = frozenset(("confirmed", "missing", "stale", "conflict"))
NOTICE_SCHEMA_VERSION = 1
MAX_NOTICE_CHARS = 320
MAX_AGENT_LABEL_CHARS = 40
MAX_STATE_ENTRIES = 256
_SAFE_AGENT_LABEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$")


def _digest(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def safe_agent_label(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        return "unknown"
    candidate = value.strip()
    if not _SAFE_AGENT_LABEL.fullmatch(candidate):
        return "agent-" + hashlib.sha256(candidate.encode("utf-8", "surrogatepass")).hexdigest()[:8]
    if len(candidate) <= MAX_AGENT_LABEL_CHARS:
        return candidate
    suffix = hashlib.sha256(candidate.encode("utf-8")).hexdigest()[:8]
    return candidate[:MAX_AGENT_LABEL_CHARS - len(suffix) - 1] + "-" + suffix


def _validate_axis(name: str, value: Any, allowed: frozenset[str]) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise ValueError(f"{name} must be one of: {', '.join(sorted(allowed))}")
    return value


@dataclass(frozen=True)
class NoticeStatus:
    agent: str
    origin: str = "unknown"
    mcp: str = "unbound"
    backend: str = "not-configured"
    binding: str = "missing"

    def __post_init__(self) -> None:
        object.__setattr__(self, "agent", safe_agent_label(self.agent))
        _validate_axis("origin", self.origin, ORIGINS)
        _validate_axis("mcp", self.mcp, MCP_STATES)
        _validate_axis("backend", self.backend, BACKEND_STATES)
        _validate_axis("binding", self.binding, BINDING_STATES)

    def as_mapping(self) -> dict[str, str]:
        return {
            "agent": self.agent,
            "origin": self.origin,
            "mcp": self.mcp,
            "backend": self.backend,
            "binding": self.binding,
        }


@dataclass(frozen=True)
class NoticeObservation:
    emitted: bool
    notice: str
    reason: str
    dedupe_quality: str
    persisted: bool


def _next_action(status: NoticeStatus) -> str:
    if status.binding == "conflict":
        return "resolve-agent-binding"
    if status.binding == "stale":
        return "python3 .trellis/scripts/task.py start <task-dir> --bind-only"
    if status.binding == "missing":
        return "python3 .trellis/scripts/task.py start <task-dir> --bind-only"
    if status.mcp == "disabled":
        return "enable-memory-and-herdr-in-init"
    if status.mcp == "unbound":
        return "python3 .trellis/scripts/task.py start <task-dir> --bind-only"
    if status.mcp == "configured-unverified":
        return "await-current-session-discovery"
    if status.mcp == "failed":
        return "inspect-current-session-error"
    if status.backend == "disabled":
        return "enable-herdr-mcp-in-init"
    if status.backend == "not-configured":
        return "configure-herdr-transport"
    if status.backend == "unavailable":
        return "check-herdr-runtime"
    if status.backend == "fake":
        return "local-testing-only"
    if status.backend == "native-experimental":
        return "native-support-is-experimental"
    if status.backend == "herdr-core":
        return "diagnose-or-observe-scoped-operation" if status.mcp != "operation-observed" else "ready"
    if status.mcp == "discovered":
        return "observe-scoped-operation"
    return "ready"


def format_notice(status: NoticeStatus) -> str:
    if not isinstance(status, NoticeStatus):
        raise TypeError("status must be a NoticeStatus")
    notice = (
        f"[Herdr MCP] agent={status.agent} origin={status.origin} "
        f"mcp={status.mcp} backend={status.backend} binding={status.binding} "
        f"next={_next_action(status)}"
    )
    return notice[:MAX_NOTICE_CHARS]


def _identity_text(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip()


def _occurrence_id(
    occurrence_id: Any,
    event_id: Any,
    turn_id: Any,
) -> tuple[str | None, str]:
    for value, source in (
        (occurrence_id, "occurrence_id"),
        (event_id, "event_id"),
        (turn_id, "turn_id"),
    ):
        text = _identity_text(value)
        if text is not None:
            return text, source
    return None, "missing"


def _runtime_state_path(root: Path) -> tuple[Path, Path]:
    trellis_dir = root / ".trellis"
    if trellis_dir.is_symlink():
        raise OSError(".trellis must not be a symlink")
    trellis_dir.mkdir(parents=True, exist_ok=True)
    runtime_dir = trellis_dir / ".runtime"
    if runtime_dir.is_symlink():
        raise OSError(".trellis/.runtime must not be a symlink")
    runtime_dir.mkdir(exist_ok=True)
    state_path = runtime_dir / "herdr-mcp-notices.json"
    if state_path.is_symlink():
        raise OSError("runtime notice state must not be a symlink")
    return runtime_dir, state_path


def _read_state(state_path: Path) -> dict[str, Any]:
    try:
        value = json.loads(state_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, UnicodeError, ValueError):
        value = None
    if not isinstance(value, dict) or value.get("schema_version") != NOTICE_SCHEMA_VERSION:
        return {"schema_version": NOTICE_SCHEMA_VERSION, "sequence": 0, "entries": {}}
    entries = value.get("entries")
    sequence = value.get("sequence")
    if not isinstance(entries, dict) or type(sequence) is not int or sequence < 0:
        return {"schema_version": NOTICE_SCHEMA_VERSION, "sequence": 0, "entries": {}}
    valid_entries = {
        key: item for key, item in entries.items()
        if isinstance(key, str) and isinstance(item, dict)
        and isinstance(item.get("status"), str) and type(item.get("sequence")) is int
    }
    return {"schema_version": NOTICE_SCHEMA_VERSION, "sequence": sequence, "entries": valid_entries}


def _write_state(runtime_dir: Path, state_path: Path, state: Mapping[str, Any]) -> None:
    temporary_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=runtime_dir, prefix=".herdr-mcp-notices-",
            suffix=".tmp", delete=False,
        ) as stream:
            temporary_path = stream.name
            json.dump(state, stream, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_path, state_path)
        temporary_path = None
    finally:
        if temporary_path is not None:
            try:
                os.unlink(temporary_path)
            except OSError:
                pass


def observe_notice(
    root: Path | str,
    status: NoticeStatus,
    *,
    project_id: Any,
    worktree_id: Any,
    session_id: Any,
    run_id: Any,
    occurrence_id: Any = None,
    event_id: Any = None,
    turn_id: Any = None,
) -> NoticeObservation:
    """Return a bounded notice and persist only hashed deduplication state.

    A startup occurrence needs a native occurrence, event, or turn identifier.
    Without one, the notice is emitted and marked as insufficiently attributable
    rather than pretending that duplicate suppression is complete.
    """
    if not isinstance(status, NoticeStatus):
        raise TypeError("status must be a NoticeStatus")
    notice = format_notice(status)
    occurrence, occurrence_source = _occurrence_id(occurrence_id, event_id, turn_id)
    identities = tuple(_identity_text(value) for value in (
        project_id, worktree_id, session_id, status.agent, run_id,
    ))
    if occurrence is None or any(value is None for value in identities):
        return NoticeObservation(True, notice, "identity-unavailable", "insufficient", False)

    identity_key = _digest({
        "project": identities[0], "worktree": identities[1], "session": identities[2],
        "agent": identities[3], "run": identities[4], "occurrence": occurrence,
    })
    status_key = _digest(status.as_mapping())
    try:
        runtime_dir, state_path = _runtime_state_path(Path(root))
        state = _read_state(state_path)
        entries = state["entries"]
        previous = entries.get(identity_key)
        if isinstance(previous, dict) and previous.get("status") == status_key:
            return NoticeObservation(False, notice, "duplicate", "strong", True)
        sequence = int(state["sequence"]) + 1
        entries[identity_key] = {"status": status_key, "sequence": sequence}
        if len(entries) > MAX_STATE_ENTRIES:
            retained = sorted(
                entries.items(), key=lambda item: int(item[1].get("sequence", 0)), reverse=True,
            )[:MAX_STATE_ENTRIES]
            state["entries"] = dict(retained)
        state["sequence"] = sequence
        _write_state(runtime_dir, state_path, state)
        reason = "startup" if previous is None else "state-changed"
        return NoticeObservation(True, notice, reason, "strong", True)
    except (OSError, ValueError, TypeError):
        reason = "startup-persistence-unavailable" if occurrence_source else "persistence-unavailable"
        return NoticeObservation(True, notice, reason, "insufficient", False)

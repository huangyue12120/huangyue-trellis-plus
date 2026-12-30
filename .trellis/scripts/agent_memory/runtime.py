"""Project-local automatic hooks with explicit identities and visible gaps."""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import sys
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from .adapters import HOOK_KINDS, CodexTrellisAdapter
from .store import EventScope, MemoryStore, StoreError
from .diagnostics import HookDiagnostic, diagnostic_summary, identity_hash
from .governance import collection_policy, govern_hook
from .runtime_notices import NoticeStatus, observe_notice


def read_document(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise StoreError(f"expected a JSON object: {path}")
    return value


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise StoreError(f"{name} must be a non-empty string")
    return value


@dataclass(frozen=True)
class HookSettings:
    root: Path
    project_id: str
    worktree_id: str
    store: Path
    enabled: bool
    max_chars: int
    sessions: dict[str, Any]
    collection: dict[str, Any] = field(default_factory=collection_policy)

    @classmethod
    def load(cls, root: Path | str, store: str | None = None) -> HookSettings:
        root = Path(root).resolve()
        config = read_document(root / ".codex" / "agent-memory.json")
        if config.get("schema_version") != 1:
            raise StoreError("unsupported agent-memory configuration schema")
        enabled = config.get("enabled", False)
        budget = config.get("max_chars", 6000)
        sessions = config.get("sessions", {})
        if type(enabled) is not bool or type(budget) is not int or budget < 256:
            raise StoreError("enabled must be boolean and max_chars must be at least 256")
        if not isinstance(sessions, dict) or any(not isinstance(item, dict) for item in sessions.values()):
            raise StoreError("sessions must map exact Codex session IDs to binding objects")
        location = store or os.environ.get("AGENT_MEMORY_STORE") or config.get("store", ".agent-memory")
        return cls(
            root, _text(config.get("project_id"), "project_id"),
            _text(config.get("worktree_id"), "worktree_id"),
            (root / Path(_text(location, "store")).expanduser()).resolve(),
            enabled, budget, sessions, collection_policy(config.get("collection")),
        )

    def scope(self, session_id: str, agent_id: str, task_id: str) -> EventScope:
        return EventScope(self.project_id, self.worktree_id, task_id, session_id, agent_id, session_id)

    def task(self, session_id: str) -> tuple[Path | None, EventScope | None]:
        binding = self.sessions.get(session_id, {})
        source = binding.get("source_scope")
        source_scope = EventScope.from_mapping(source) if source is not None else None
        task_ref = binding.get("task_path")
        if task_ref is None:
            scripts = self.root / ".trellis" / "scripts"
            if not (scripts / "common" / "active_task.py").is_file():
                raise StoreError("Trellis session resolver is missing")
            sys.path.insert(0, str(scripts))
            try:
                from common.active_task import resolve_active_task

                active = resolve_active_task(
                    self.root, {"session_id": session_id}, platform="codex",
                    allow_single_session_fallback=False, allow_environment_context=False,
                )
            finally:
                sys.path.pop(0)
            task_ref = active.task_path
            if active.stale:
                raise StoreError("Trellis session points to a missing task")
        if task_ref is None:
            if source_scope is not None:
                raise StoreError("source_scope requires a resolved destination task")
            return None, None
        directory = (self.root / _text(task_ref, "task_path")).resolve()
        tasks_root = (self.root / ".trellis" / "tasks").resolve()
        if directory == tasks_root or not directory.is_relative_to(tasks_root):
            raise StoreError("task_path must be inside this worktree's .trellis/tasks")
        task = read_document(directory / "task.json")
        task_id = _text(task.get("id"), "task id")
        if task_id == "__unassigned__":
            raise StoreError("__unassigned__ is reserved for unattributed observations")
        if not (directory / "prd.md").is_file():
            raise StoreError("Trellis task is missing prd.md")
        if source_scope is not None:
            destination = self.scope(session_id, session_id, task_id)
            if any(getattr(source_scope, name) != getattr(destination, name)
                   for name in ("project_id", "worktree_id", "task_id")):
                raise StoreError("recovery source must share project, worktree and task")
        return directory, source_scope


@dataclass(frozen=True)
class _HookCapture:
    name: str
    task_id: str
    task_dir: Path | None
    source_scope: EventScope | None
    parent_agent_id: str | None
    adapter: CodexTrellisAdapter
    receipt: Any


@lru_cache(maxsize=1)
def _diagnostic_runtime_hash() -> str:
    try:
        return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    except OSError:
        return "unknown"


def _explicit_notice_value(envelope: dict[str, Any], keys: tuple[str, ...], allowed: set[str]) -> str | None:
    for key in keys:
        value = envelope.get(key)
        if isinstance(value, str) and value in allowed:
            return value
    return None


def _notice_origin(envelope: dict[str, Any]) -> str:
    return _explicit_notice_value(
        envelope,
        ("origin", "launch_origin", "agent_origin"),
        {"herdr", "host", "unknown"},
    ) or "unknown"


def _notice_status(
    settings: HookSettings,
    envelope: dict[str, Any],
    *,
    binding: str | None = None,
) -> NoticeStatus:
    explicit_mcp = _explicit_notice_value(
        envelope,
        ("mcp_state", "herdr_mcp_state"),
        {"disabled", "configured-unverified", "discovered", "operation-observed", "failed", "unbound"},
    )
    explicit_backend = _explicit_notice_value(
        envelope,
        ("backend_state", "herdr_backend"),
        {"disabled", "not-configured", "unavailable", "fake", "native-experimental", "herdr-core"},
    )
    explicit_binding = _explicit_notice_value(
        envelope,
        ("binding_state", "notice_binding"),
        {"confirmed", "missing", "stale", "conflict"},
    )
    herdr_enabled = False
    try:
        optional = read_document(settings.root / ".trellis" / "optional-features.json")
        herdr = optional.get("herdr_mcp")
        herdr_enabled = isinstance(herdr, dict) and herdr.get("enabled") is True
    except (OSError, ValueError, StoreError):
        herdr_enabled = False
    if not settings.enabled:
        mcp = explicit_mcp or "disabled"
        backend = explicit_backend or "disabled"
    elif herdr_enabled:
        mcp = explicit_mcp or "configured-unverified"
        backend = explicit_backend or "unavailable"
    else:
        mcp = explicit_mcp or "disabled"
        backend = explicit_backend or "disabled"
    return NoticeStatus(
        envelope.get("agent_id") or envelope.get("session_id") or "unknown",
        origin=_notice_origin(envelope),
        mcp=mcp,
        backend=backend,
        binding=explicit_binding or binding or "missing",
    )


def _startup_notice(
    settings: HookSettings,
    envelope: dict[str, Any],
    *,
    binding: str | None = None,
    scope: EventScope | None = None,
) -> tuple[str | None, dict[str, Any]]:
    status = _notice_status(settings, envelope, binding=binding)
    session_id = envelope.get("session_id")
    run_id = envelope.get("run_id")
    if scope is not None:
        session_id = scope.session_id
        run_id = scope.run_id
    observation = observe_notice(
        settings.root,
        status,
        project_id=settings.project_id if scope is None else scope.project_id,
        worktree_id=settings.worktree_id if scope is None else scope.worktree_id,
        session_id=session_id,
        run_id=run_id,
        occurrence_id=envelope.get("occurrence_id"),
        event_id=envelope.get("event_id"),
        turn_id=envelope.get("turn_id"),
    )
    return (
        observation.notice if observation.emitted else None,
        {
            "emitted": observation.emitted,
            "reason": observation.reason,
            "dedupe_quality": observation.dedupe_quality,
        },
    )


def _merge_startup_notice(
    result: dict[str, Any],
    event_name: str,
    notice: str | None,
) -> dict[str, Any]:
    if notice is None:
        return result
    output = result.setdefault("hookSpecificOutput", {})
    if not isinstance(output, dict):
        output = {"hookEventName": event_name}
        result["hookSpecificOutput"] = output
    output["hookEventName"] = event_name
    existing = output.get("additionalContext")
    if isinstance(existing, str) and existing.strip():
        output["additionalContext"] = f"{notice}\n\n{existing}"
    else:
        output["additionalContext"] = notice
    return result


def automatic_hook(settings: HookSettings, envelope: dict[str, Any]) -> dict[str, Any]:
    try:
        release_state = json.loads((settings.root / ".trellis" / ".release-state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        release_state = {}
    if isinstance(release_state, dict) and release_state.get("schemaVersion") == 1 and release_state.get("disabled") is True:
        return {}
    if os.environ.get("TRELLIS_HOOKS") == "0" or os.environ.get("TRELLIS_DISABLE_HOOKS") == "1":
        return {}
    event_name = envelope.get("hook_event_name")
    if not settings.enabled:
        if event_name not in {"SessionStart", "SubagentStart"}:
            return {}
        notice, _ = _startup_notice(settings, envelope, binding="missing")
        return _merge_startup_notice({}, str(event_name), notice)
    diagnostic = HookDiagnostic(settings.store, envelope)
    diagnostic.metadata.update({
        "runtime_hash": _diagnostic_runtime_hash(),
        "project_hash": identity_hash(settings.project_id),
        "worktree_hash": identity_hash(settings.worktree_id),
        "timing_boundary": "automatic_hook_only",
    })
    try:
        diagnostic.mark("store_initializing")
        event_name = envelope.get("hook_event_name")
        deadline = diagnostic.started + (3.0 if event_name == "SessionEnd" else 9.0)
        store = MemoryStore(settings.store, deadline=deadline)
        diagnostic.mark("lock_pending")
        with store.transaction():
            diagnostic.mark("lock_acquired")
            capture = _automatic_hook(settings, envelope, store, diagnostic)
        startup_notice: str | None = None
        notice_meta: dict[str, Any] = {}
        if capture.name in {"SessionStart", "SubagentStart"}:
            startup_notice, notice_meta = _startup_notice(
                settings,
                envelope,
                binding="confirmed" if capture.task_dir is not None else "missing",
                scope=capture.adapter.scope,
            )
            diagnostic.metadata.update({"runtime_notice": notice_meta})
        if capture.name == "SessionEnd":
            diagnostic.mark("derived_work_deferred", durable=True,
                            cursor=capture.receipt.event.store_sequence,
                            quality=capture.receipt.quality)
            diagnostic.mark("deferred_with_lag", durable=True,
                            cursor=capture.receipt.event.store_sequence,
                            quality=capture.receipt.quality)
            return {}
        try:
            result = _maintain_hook(
                settings, capture.adapter, envelope, capture.task_dir, capture.source_scope,
                capture.parent_agent_id, capture.receipt.quality, diagnostic,
            )
        except (StoreError, OSError, ValueError) as error:
            diagnostic.mark(
                "checkpoint_lag", durable=True, cursor=capture.receipt.event.store_sequence,
                error=error,
            )
            if capture.name in {"SessionStart", "SubagentStart"}:
                result = {"hookSpecificOutput": {"hookEventName": capture.name, "additionalContext":
                        f"Memory recovery unknown; task={capture.task_id}; durable event={capture.receipt.event.event_id}; checkpoint lag. Authority unknown; capture may be ambiguous."}}
            else:
                result = {}
        if capture.name in {"SessionStart", "SubagentStart"}:
            result = _merge_startup_notice(result, capture.name, startup_notice)
        context = result.get("hookSpecificOutput", {}).get("additionalContext")
        if isinstance(context, str):
            diagnostic.metadata.update({
                "recovery_output_state": "generated",
                "recovery_output_chars": len(context),
                "recovery_output_hash": identity_hash(context),
            })
        diagnostic.mark("complete")
        return result
    except Exception as error:
        diagnostic.mark("failed_unknown", error=error)
        raise


def _automatic_hook(settings: HookSettings, envelope: dict[str, Any], store: MemoryStore,
                    diagnostic: HookDiagnostic) -> _HookCapture:
    diagnostic.mark("binding_pending")
    name = envelope.get("hook_event_name")
    if not isinstance(name, str) or name not in HOOK_KINDS:
        raise StoreError("unsupported hook event")
    session_id = _text(envelope.get("session_id"), "hook session_id")
    agent_id = envelope.get("agent_id") or session_id
    _text(agent_id, "hook agent_id")
    parent_agent_id = None
    if name.startswith("Subagent"):
        agent_id = _text(envelope.get("agent_id"), "subagent agent_id")
        parent_agent_id = envelope.get("parent_agent_id") or session_id
        _text(parent_agent_id, "parent_agent_id")
        if parent_agent_id == agent_id:
            raise StoreError("subagent identity cannot also be its parent")
    task_dir, source_scope = settings.task(session_id)
    task_id = read_document(task_dir / "task.json")["id"] if task_dir is not None else "__unassigned__"
    scope = settings.scope(session_id, agent_id, task_id)
    diagnostic.metadata.update({
        "binding": "resolved" if task_dir is not None else "unassigned",
        "binding_source": "configured" if settings.sessions.get(session_id, {}).get("task_path") else "trellis_session",
        "scope_hash": identity_hash(scope.as_dict()),
        "effective_parent_hash": identity_hash(parent_agent_id) if parent_agent_id else None,
        "source_scope_hash": identity_hash(source_scope.as_dict()) if source_scope else None,
        "source_selection": "explicit" if source_scope else "same_scope",
    })
    adapter = CodexTrellisAdapter(store, scope)
    encoded = json.dumps(envelope, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    key = envelope.get("event_id")
    if key is not None:
        key = _text(key, "hook event_id")
    else:
        key = "envelope:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    from .contracts import Coverage
    diagnostic.mark("capture_pending")
    governed, collection_gaps = govern_hook(envelope, settings.collection)
    receipt = adapter.capture_hook_receipt(governed, idempotency_key=key, worktree_root=settings.root,
                                           parent_agent_id=parent_agent_id,
                                           coverage=Coverage(gaps=collection_gaps,
                                                             original_available=not collection_gaps))
    diagnostic.metadata.update({
        "receipt_status": receipt.status,
        "receipt_event_hash": identity_hash(receipt.event.event_id),
        "idempotency_key_hash": identity_hash(receipt.event.idempotency_key),
        "collection_gap_count": len(collection_gaps),
    })
    diagnostic.mark("persisted", durable=True, cursor=receipt.event.store_sequence, quality=receipt.quality)
    return _HookCapture(
        name=name,
        task_id=task_id,
        task_dir=task_dir,
        source_scope=source_scope,
        parent_agent_id=parent_agent_id,
        adapter=adapter,
        receipt=receipt,
    )


def _maintain_hook(settings: HookSettings, adapter: CodexTrellisAdapter, envelope: dict[str, Any],
                   task_dir: Path | None, source_scope: EventScope | None,
                   parent_agent_id: str | None, quality: str, diagnostic: HookDiagnostic) -> dict[str, Any]:
    import time

    name = envelope["hook_event_name"]
    session_id = adapter.scope.session_id
    task_id = adapter.scope.task_id
    scope = adapter.scope
    if name == "SessionEnd":
        diagnostic.mark("derived_work_deferred", durable=True)
        return {}
    diagnostic.mark("snapshot_pending", durable=True)
    if time.monotonic() - diagnostic.started >= 9.0:
        raise StoreError("derived work budget exhausted")
    if task_dir is None:
        adapter.capture(
            source="manual", kind="gap", idempotency_key="task-binding-missing",
            payload={"gap_kind": "task_binding_missing", "status": "unassigned",
                     "remedy": "Start a Trellis task for this exact Codex session, or configure sessions[session_id].task_path."},
        )
        print(f"agent-memory: session {session_id} has no explicit task; event stored as __unassigned__", file=sys.stderr)
    else:
        adapter.capture_trellis_task(worktree_root=settings.root, task_path=task_dir)
    diagnostic.mark("snapshot", durable=True)
    diagnostic.mark("checkpoint_pending", durable=True)
    previous = adapter.store.load_checkpoint(scope)
    gaps = tuple(previous.gaps) if previous else ()
    ambiguity = {"gap_kind": "capture:ambiguous"}
    if quality == "ambiguous" and ambiguity not in gaps:
        gaps += (ambiguity,)
    checkpoint = adapter.sync_checkpoint(gaps=gaps)
    diagnostic.metadata.update({
        "checkpoint_persisted_cursor": checkpoint.last_persisted_event_cursor,
        "semantic_cursor": checkpoint.last_semantic_cursor,
        "semantic_backlog": checkpoint.last_persisted_event_cursor - checkpoint.last_semantic_cursor,
    })
    diagnostic.mark("checkpoint", durable=True)
    if name in {"SessionStart", "SubagentStart"}:
        diagnostic.metadata["recovery_attempted"] = True
        diagnostic.mark("recovery_pending", durable=True)
        source_selection = "explicit" if source_scope else "same_scope"
        if source_scope is None and name == "SubagentStart" and task_dir is not None:
            source_scope = settings.scope(session_id, _text(parent_agent_id, "parent_agent_id"), task_id)
            source_selection = "parent"
        diagnostic.metadata.update({
            "recovery_attempted": True,
            "source_scope_hash": identity_hash((source_scope or scope).as_dict()),
            "source_selection": source_selection,
        })
        view = adapter.recovery_view(source_scope=source_scope, recent_limit=64)
        context = view.render(max_chars=settings.max_chars)
        diagnostic.metadata.update({
            "recovery_output_state": "generated",
            "recovery_output_chars": len(context),
            "recovery_output_hash": identity_hash(context),
            "recovery_persisted_cursor": view.persisted_cursor,
            "recovery_semantic_cursor": view.checkpoint.last_semantic_cursor if view.checkpoint else 0,
        })
        diagnostic.mark("recovery", durable=True)
        return {"hookSpecificOutput": {"hookEventName": name, "additionalContext": context}}
    return {}


def _runtime_build_identity() -> dict[str, Any]:
    runtime_root = Path(__file__).resolve().parent
    manifest_path = runtime_root / "build-manifest.json"
    identity: dict[str, Any] = {
        "status": "unknown",
        "manifest": str(manifest_path),
        "version": "unknown",
        "commit": "unknown",
        "dirty": "unknown",
        "build_id": "unknown",
        "mismatches": [],
    }
    if not manifest_path.is_file():
        identity["reason"] = "manifest_missing"
        return identity
    try:
        manifest = read_document(manifest_path)
    except (OSError, ValueError, StoreError) as error:
        identity["reason"] = f"manifest_invalid:{error}"
        return identity
    if manifest.get("schema_version") != 1 or not isinstance(manifest.get("scripts"), dict):
        identity["reason"] = "manifest_invalid:schema"
        return identity
    for name in ("version", "commit", "build_id"):
        value = manifest.get(name)
        if isinstance(value, str) and value:
            identity[name] = value
    dirty = manifest.get("dirty")
    if type(dirty) is bool:
        identity["dirty"] = dirty
    expected = manifest["scripts"]
    observed: dict[str, str] = {}
    mismatches: list[dict[str, str]] = []
    for relative, digest in expected.items():
        if not isinstance(relative, str) or not isinstance(digest, str):
            mismatches.append({"path": str(relative), "reason": "invalid_entry"})
            continue
        candidate = (runtime_root / relative).resolve()
        if not candidate.is_relative_to(runtime_root) or not candidate.is_file():
            mismatches.append({"path": relative, "reason": "missing"})
            continue
        observed[relative] = hashlib.sha256(candidate.read_bytes()).hexdigest()
        if observed[relative] != digest:
            mismatches.append({"path": relative, "reason": "hash_mismatch"})
    actual_paths = {
        path.relative_to(runtime_root).as_posix()
        for path in runtime_root.rglob("*.py")
        if "__pycache__" not in path.parts
    }
    for relative in sorted(actual_paths - set(expected)):
        mismatches.append({"path": relative, "reason": "unlisted"})
    for relative in sorted(set(expected) - set(observed) - {item["path"] for item in mismatches}):
        mismatches.append({"path": relative, "reason": "unreadable"})
    identity["mismatches"] = mismatches
    identity["status"] = "verified" if not mismatches else "mismatch"
    return identity


def doctor(settings: HookSettings, session_id: str | None = None) -> dict[str, Any]:
    """Inspect configuration only; never claim that host delivery was verified."""
    hooks = read_document(settings.root / ".codex" / "hooks.json").get("hooks", {})
    if not isinstance(hooks, dict):
        raise StoreError("hooks.json hooks must be an object")
    registered = []
    for name in HOOK_KINDS:
        groups = hooks.get(name, [])
        if not isinstance(groups, list):
            raise StoreError(f"invalid hook registration for {name}")
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                raise StoreError(f"invalid hook group for {name}")
            for handler in group["hooks"]:
                if not isinstance(handler, dict) or not isinstance(handler.get("command", ""), str):
                    raise StoreError(f"invalid hook handler for {name}")
                if "agent-memory.py" in handler.get("command", ""):
                    registered.append(name)
        registered = list(dict.fromkeys(registered))
    task_dir, source = settings.task(session_id) if session_id else (None, None)
    scope = None
    if task_dir is not None and session_id is not None:
        scope = settings.scope(session_id, session_id, read_document(task_dir / "task.json")["id"])
    user_config: dict[str, Any] = {}
    user_config_status = "missing"
    config_path = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))) / "config.toml"
    if config_path.is_file():
        try:
            tomllib = importlib.import_module("tomllib")
        except ImportError:
            user_config_status = "unknown: config inspection requires Python 3.11+"
        else:
            user_config = tomllib.loads(config_path.read_text(encoding="utf-8"))
            user_config_status = "read"
    features = user_config.get("features", {})
    projects = user_config.get("projects", {})
    if not isinstance(features, dict) or not isinstance(projects, dict):
        raise StoreError("Codex features and projects must be TOML tables")
    project = projects.get(str(settings.root), {})
    if not isinstance(project, dict):
        raise StoreError("Codex project trust configuration must be a TOML table")
    runtime_build = _runtime_build_identity()
    return {
        "enabled": settings.enabled, "project_id": settings.project_id,
        "worktree_id": settings.worktree_id, "store": str(settings.store),
        "trellis": (settings.root / ".trellis").is_dir(),
        "registered_events": registered, "missing_events": sorted(set(HOOK_KINDS) - set(registered)),
        "user_config": str(config_path), "user_config_status": user_config_status,
        "user_hooks_flag": features.get("hooks", features.get("codex_hooks", "unknown")),
        "project_trust": project.get("trust_level", "unknown"),
        "hook_review_and_delivery": "unknown: review /hooks in Codex; configuration is not delivery evidence",
        "session_id": session_id, "task_path": str(task_dir) if task_dir else None,
        "scope": scope.as_dict() if scope else None,
        "source_scope": source.as_dict() if source else None,
        "runtime_build": runtime_build,
        "diagnostics": diagnostic_summary(settings.store),
        "gaps": ["trellis_channel_not_connected",
                 "subagent_transcript_not_collected", "current_verification_unknown"],
        "manual_recovery": "python3 -m agent_memory --store STORE --scope scope.json recover",
    }

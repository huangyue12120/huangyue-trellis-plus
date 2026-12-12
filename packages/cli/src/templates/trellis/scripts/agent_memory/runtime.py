"""Project-local automatic hooks with explicit identities and visible gaps."""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .adapters import HOOK_KINDS, CodexTrellisAdapter
from .store import EventScope, MemoryStore, StoreError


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

    @classmethod
    def load(cls, root: Path | str, store: str | None = None) -> HookSettings:
        root = Path(root).resolve()
        config = read_document(root / ".codex" / "agent-memory.json")
        if config.get("schema_version") != 1:
            raise StoreError("unsupported agent-memory configuration schema")
        enabled = config.get("enabled", True)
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
            enabled, budget, sessions,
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


def automatic_hook(settings: HookSettings, envelope: dict[str, Any]) -> dict[str, Any]:
    if not settings.enabled:
        return {}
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
    adapter = CodexTrellisAdapter(MemoryStore(settings.store), scope)
    encoded = json.dumps(envelope, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    key = envelope.get("event_id")
    if key is not None:
        key = _text(key, "hook event_id")
    else:
        key = "envelope:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    adapter.capture_hook(envelope, idempotency_key=key, worktree_root=settings.root,
                         parent_agent_id=parent_agent_id)
    if task_dir is None:
        adapter.capture(
            source="manual", kind="gap", idempotency_key="task-binding-missing",
            payload={"gap_kind": "task_binding_missing", "status": "unassigned",
                     "remedy": "Start a Trellis task for this exact Codex session, or configure sessions[session_id].task_path."},
        )
        print(f"agent-memory: session {session_id} has no explicit task; event stored as __unassigned__", file=sys.stderr)
    else:
        adapter.capture_trellis_task(worktree_root=settings.root, task_path=task_dir)
    adapter.sync_checkpoint()
    if name in {"SessionStart", "SubagentStart"}:
        if source_scope is None and name == "SubagentStart" and task_dir is not None:
            source_scope = settings.scope(session_id, _text(parent_agent_id, "parent_agent_id"), task_id)
        context = adapter.recovery_view(source_scope=source_scope, recent_limit=64).render(max_chars=settings.max_chars)
        return {"hookSpecificOutput": {"hookEventName": name, "additionalContext": context}}
    return {}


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
        "gaps": ["semantic_projection_not_implemented", "trellis_channel_not_connected",
                 "subagent_transcript_not_collected", "current_verification_unknown"],
        "manual_recovery": "python3 -m agent_memory --store STORE --scope scope.json recover",
    }

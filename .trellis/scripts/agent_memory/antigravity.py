"""Explicit Antigravity recovery without a native Hook protocol."""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path
from typing import Any, Mapping

from .adapters import CodexTrellisAdapter
from .contracts import EventEnvelope, PlatformManifest
from .runtime import read_document
from .store import EventScope, MemoryStore, StoreError


ANTIGRAVITY_CONFIG = ".trellis/agent-memory-antigravity.json"
ANTIGRAVITY_L3 = ("loading", "trust", "delivery", "output", "identity", "recovery", "cancellation", "kill")
ANTIGRAVITY_GAPS = (
    "antigravity:explicit_commands_only",
    "antigravity:native_hooks_not_implemented",
    "antigravity:automatic_capture_unavailable",
    "antigravity:compact_subagent_session_end_unknown",
    "antigravity:native_delivery_not_verified",
)


def required_text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise StoreError(f"{name} must be a non-empty string")
    return value


def explicit_root(value: Path | str) -> Path:
    root = Path(value)
    if not root.is_absolute() or ".." in root.parts or root.resolve() != root or not root.is_dir():
        raise StoreError("Antigravity worktree root must be an existing absolute non-symlink directory")
    return root


def local_path(root: Path, value: str) -> Path:
    candidate = root / required_text(value, "managed path")
    if ".." in candidate.parts or not candidate.resolve().is_relative_to(root):
        raise StoreError("Antigravity managed path escapes the explicit worktree")
    if any(item.is_symlink() for item in (candidate, *candidate.parents) if item != root):
        raise StoreError("Antigravity managed path must not use symlinks")
    return candidate


def validate_store(root: Path, value: str) -> Path:
    store = local_path(root, value)
    if store == root or store == root / ".trellis" or store.is_relative_to(root / ".trellis/tasks"):
        raise StoreError("Antigravity store must be separate from task authority")
    if store.exists():
        if not store.is_dir():
            raise StoreError("Antigravity store must be a directory")
        for directory, directories, filenames in os.walk(store, followlinks=False):
            if any((Path(directory) / name).is_symlink() for name in (*directories, *filenames)):
                raise StoreError("Antigravity store must not contain symlinks")
    return store


def recovery_budget(value: Any) -> int:
    if type(value) is not int or not 256 <= value <= 24000:
        raise StoreError("Antigravity max_chars must be an integer between 256 and 24000")
    return value


def antigravity_manifest() -> PlatformManifest:
    return PlatformManifest(
        manifest_schema=1, adapter_id="antigravity-cli-trellis", adapter_version="1",
        host="google-antigravity-cli", host_version=None, mode="explicit", os_name="unknown",
        capabilities={
            "explicit_checkpoint": "configured", "explicit_resume": "configured",
            "explicit_source_handoff": "configured", "native_hooks": "unknown",
            "automatic_capture": "unknown", "host_delivery": "unknown",
            "native_identity": "unknown", "tui": "unknown", "headless": "unknown", "acp": "unknown",
        },
        response_protocol="explicit-json-not-native-hook-output",
    )


def validate_binding(root: Path, config: Mapping[str, Any], session_id: str) -> tuple[EventScope, Path, EventScope | None]:
    required_text(session_id, "session_id")
    sessions = config.get("sessions")
    if not isinstance(sessions, dict) or session_id not in sessions:
        raise StoreError("Antigravity session has no explicit binding")
    binding = sessions[session_id]
    if not isinstance(binding, dict):
        raise StoreError("Antigravity binding must be an object")
    revision = binding.get("binding_revision")
    if type(revision) is not int or revision < 1:
        raise StoreError("Antigravity binding_revision must be a positive integer")
    scope_value = binding.get("scope")
    if not isinstance(scope_value, Mapping):
        raise StoreError("Antigravity binding scope must be an object")
    scope = EventScope.from_mapping(scope_value)
    if (
        scope.session_id != session_id or scope.project_id != config.get("project_id")
        or scope.worktree_id != config.get("worktree_id") or scope.task_id == "__unassigned__"
    ):
        raise StoreError("Antigravity binding conflicts with explicit session/project/worktree/task")
    relative = required_text(binding.get("task_path"), "task_path")
    if Path(relative).is_absolute():
        raise StoreError("Antigravity task_path must be worktree-relative")
    task = local_path(root, relative)
    if task.parent != local_path(root, ".trellis/tasks") or not task.is_dir() or task.name == "archive":
        raise StoreError("Antigravity task_path must be a live direct child of .trellis/tasks")
    for filename in ("task.json", "prd.md"):
        if not local_path(root, str(task.relative_to(root) / filename)).is_file():
            raise StoreError(f"Antigravity task is missing {filename}")
    document = read_document(task / "task.json")
    if document.get("id") != scope.task_id:
        raise StoreError("Antigravity Trellis task id does not match explicit scope")
    if document.get("status") not in {"planning", "in_progress", "review"}:
        raise StoreError("Antigravity task is not live")
    source_value = binding.get("source_scope")
    if source_value is not None and not isinstance(source_value, Mapping):
        raise StoreError("Antigravity source_scope must be an object")
    source = EventScope.from_mapping(source_value) if source_value is not None else None
    if source is not None and any(
        getattr(source, name) != getattr(scope, name) for name in ("project_id", "worktree_id", "task_id")
    ):
        raise StoreError("Antigravity recovery source must share project, worktree and task")
    return scope, task, source


class AntigravityAdapter:
    """Use task evidence without inventing Antigravity event delivery."""

    def __init__(self, store: MemoryStore, scope: EventScope, root: Path) -> None:
        self.store = store
        self.scope = scope
        self.root = root

    def checkpoint(self) -> dict[str, Any]:
        return CodexTrellisAdapter(self.store, self.scope).sync_checkpoint().to_record()

    def resume(self, source_scope: EventScope | None = None, max_chars: int = 6000) -> dict[str, Any]:
        budget = recovery_budget(max_chars)
        view = CodexTrellisAdapter(self.store, self.scope).recovery_view(
            source_scope=source_scope, worktree_root=self.root,
        )
        gaps = (*ANTIGRAVITY_GAPS, *view.gaps)
        if source_scope is not None:
            gaps += ("antigravity:explicit_source_handoff",)
        view = replace(view, gaps=tuple(dict.fromkeys(gaps)))
        references = []
        for event in view.recent_events:
            envelope = EventEnvelope.from_payload(event.payload)
            references.append({
                "event_id": event.event_id, "cursor": event.store_sequence,
                "scope": event.scope.as_dict(), "source_adapter": event.source_adapter,
                "source": envelope.source.to_record() if envelope is not None else None,
            })
        return {
            "status": "explicit_recovery_evidence", "mode": "explicit",
            "destination_scope": self.scope.as_dict(),
            "source_scope": (source_scope or self.scope).as_dict(),
            "context": view.render(max_chars=budget), "gaps": list(view.gaps),
            "checkpoint_available": view.checkpoint is not None,
            "document_status": view.document_status, "persisted_cursor": view.persisted_cursor,
            "evidence": references, "verification": "unknown", "user_approval": "unknown",
            "trellis_acceptance": "unknown", "memory_promotion": "not_requested",
        }

"""Experimental Claude CLI observations with explicit, immutable scope binding."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any, Mapping

from .adapters import CodexTrellisAdapter
from .contracts import CaptureReceipt, Coverage, EventEnvelope, PlatformManifest, ScopeBinding, SourceRef
from .governance import collection_policy, govern_hook
from .runtime import read_document
from .store import EventScope, MemoryStore, StoreError


CLAUDE_EVENTS = {
    "SessionStart": "hook", "UserPromptSubmit": "user_message",
    "PreToolUse": "tool_call", "PostToolUse": "tool_result",
    "PostToolUseFailure": "tool_result", "PreCompact": "hook",
    "Stop": "agent_message", "SessionEnd": "hook",
    "TaskCreated": "hook", "TaskCompleted": "hook",
}
CLAUDE_L3 = (
    "loading", "trust", "delivery", "output", "identity", "recovery", "cancellation", "kill",
)


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise StoreError(f"{name} must be a non-empty string")
    return value


def _encoded(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)


def claude_manifest() -> PlatformManifest:
    return PlatformManifest(
        manifest_schema=1, adapter_id="claude-trellis", adapter_version="1",
        host="claude-code", host_version=None, mode="unknown", os_name="unknown",
        events=tuple(CLAUDE_EVENTS),
        capabilities={
            "cli_hooks": "configured", "session_start_resume": "configured",
            "native_event_identity": "unknown", "delivery": "unknown",
            "subagent_memory": "unknown", "cancellation": "unknown", "kill": "unknown",
        },
        response_protocol="SessionStart:hookSpecificOutput.additionalContext;others:no-decision",
    )


def local_path(root: Path, relative: str) -> Path:
    candidate = root / relative
    if not candidate.resolve().is_relative_to(root):
        raise StoreError("Claude managed path escapes the explicit worktree")
    if any(parent.is_symlink() for parent in (candidate, *candidate.parents) if parent != root):
        raise StoreError("Claude managed path must not use symlinks")
    return candidate


def validate_binding(root: Path, config: Mapping[str, Any], session_id: str) -> tuple[EventScope, Path, EventScope | None]:
    sessions = config.get("sessions")
    if not isinstance(sessions, dict) or session_id not in sessions:
        raise StoreError("Claude session has no explicit binding")
    binding = sessions[session_id]
    if not isinstance(binding, dict):
        raise StoreError("Claude binding must be an object")
    scope_value = binding.get("scope")
    if not isinstance(scope_value, Mapping):
        raise StoreError("Claude binding scope must be an object")
    scope = EventScope.from_mapping(scope_value)
    if (scope.session_id != session_id or scope.project_id != config.get("project_id")
            or scope.worktree_id != config.get("worktree_id") or scope.task_id == "__unassigned__"):
        raise StoreError("Claude binding conflicts with explicit session/project/worktree/task")
    relative = _text(binding.get("task_path"), "task_path")
    task = local_path(root, relative)
    tasks_root = local_path(root, ".trellis/tasks")
    if task.parent.resolve() != tasks_root.resolve() or not task.is_dir():
        raise StoreError("Claude task_path must be a live direct child of .trellis/tasks")
    for filename in ("task.json", "prd.md"):
        path = local_path(root, str(task.relative_to(root) / filename))
        if not path.is_file():
            raise StoreError(f"Claude task is missing {filename}")
    if read_document(task / "task.json").get("id") != scope.task_id:
        raise StoreError("Claude Trellis task id does not match explicit scope")
    source = binding.get("source_scope")
    source_scope = EventScope.from_mapping(source) if source is not None else None
    if source_scope is not None and any(
        getattr(source_scope, name) != getattr(scope, name)
        for name in ("project_id", "worktree_id", "task_id")
    ):
        raise StoreError("Claude recovery source must share project, worktree and task")
    return scope, task, source_scope


class ClaudeAdapter:
    """Capture observations without the Codex semantic-action interpretation."""

    def __init__(self, store: MemoryStore, scope: EventScope, root: Path | str,
                 collection: Mapping[str, Any] | None = None):
        self.store = store
        self.scope = scope
        self.root = Path(root).resolve()
        self.collection = collection_policy(collection or {"raw": "metadata_only"})

    def capture(self, raw: Mapping[str, Any]) -> CaptureReceipt:
        if not isinstance(raw, Mapping):
            raise StoreError("Claude hook input must be an object")
        name = _text(raw.get("hook_event_name"), "hook_event_name")
        if raw.get("session_id") != self.scope.session_id:
            raise StoreError("Claude hook session does not match explicit scope")
        cwd = _text(raw.get("cwd"), "Claude cwd")
        if not Path(cwd).is_absolute() or not Path(cwd).resolve().is_relative_to(self.root):
            raise StoreError("Claude cwd is outside the explicit worktree")
        if raw.get("agent_id") is not None and raw["agent_id"] != self.scope.agent_id:
            raise StoreError("Claude agent does not match explicit scope")
        if name == "SessionStart" and raw.get("source") not in {"startup", "resume", "clear", "compact"}:
            raise StoreError("unsupported Claude SessionStart source")
        if name == "PreCompact" and raw.get("trigger") not in {"manual", "auto"}:
            raise StoreError("Claude PreCompact trigger must be manual or auto")
        if name == "UserPromptSubmit" and not isinstance(raw.get("prompt"), str):
            raise StoreError("Claude UserPromptSubmit requires prompt text")
        if name in {"PreToolUse", "PostToolUse", "PostToolUseFailure"}:
            for field in ("tool_name", "tool_use_id"):
                _text(raw.get(field), f"Claude {field}")
            if not isinstance(raw.get("tool_input"), Mapping):
                raise StoreError("Claude tool_input must be an object")
            if name == "PostToolUse" and "tool_response" not in raw:
                raise StoreError("Claude PostToolUse requires tool_response")
            if name == "PostToolUseFailure" and not isinstance(raw.get("error"), str):
                raise StoreError("Claude PostToolUseFailure requires error text")
        if name in {"TaskCreated", "TaskCompleted"}:
            _text(raw.get("task_id"), "Claude native task_id")
        native_id = raw.get("event_id")
        if native_id is not None:
            _text(native_id, "Claude event_id")
        digest = hashlib.sha256(_encoded(dict(raw)).encode("utf-8")).hexdigest()
        governed, collection_gaps = govern_hook(raw, self.collection)
        if self.collection["raw"] == "metadata_only":
            governed = {
                field: governed[field] for field in (
                    "hook_event_name", "session_id", "cwd", "source", "trigger",
                    "tool_name", "tool_use_id", "task_id", "agent_id", "event_id",
                ) if field in governed
            }
        for field in ("error", "last_assistant_message", "task_description", "task_subject"):
            if field in governed:
                value, _ = govern_hook({"tool_response": governed[field]}, self.collection)
                governed[field] = value["tool_response"]
        source = SourceRef(
            adapter_id="claude-trellis", adapter_version="1", event_name=name,
            native_event_id=native_id, raw_digest=digest,
        )
        correlation = {field: raw[field] for field in ("tool_use_id", "task_id") if field in raw}
        observation = {
            "authority": "observation", "verification": "unknown",
            "trellis_acceptance": "unknown", "user_approval": "unknown",
            "invocation_outcome": (
                "failed" if name == "PostToolUseFailure" else
                "succeeded" if name == "PostToolUse" else "unknown"
            ),
        }
        gaps = ["claude:host_delivery_not_verified", "claude:missing_events_not_reconstructed"]
        if native_id is None:
            gaps.append("claude:native_event_identity_unavailable")
        if name not in CLAUDE_EVENTS:
            gaps.append(f"claude:unsupported_event:{name}")
        payload = {"authority": "observation", "claude_hook": governed}
        if name not in CLAUDE_EVENTS:
            payload["gap_kind"] = "claude:unsupported_event"
        envelope = EventEnvelope(
            scope=self.scope, binding=ScopeBinding(self.scope, 1, "confirmed", source),
            source=source, kind=CLAUDE_EVENTS.get(name, "gap"), observation=observation,
            correlation=correlation,
            coverage=Coverage(
                gaps=tuple((*gaps, *collection_gaps)), original_available=not collection_gaps,
                ordering="arrival",
            ),
            idempotency_key="claude:" + (native_id if native_id is not None else "digest:" + digest),
            payload=payload,
        )
        return self.store.capture(envelope)

    def checkpoint(self) -> dict[str, Any]:
        checkpoint = CodexTrellisAdapter(self.store, self.scope).sync_checkpoint()
        return checkpoint.to_record()

    def resume(self, source_scope: EventScope | None = None, max_chars: int = 6000) -> str:
        view = CodexTrellisAdapter(self.store, self.scope).recovery_view(
            source_scope=source_scope, worktree_root=self.root,
        )
        summaries = []
        for event in view.recent_events:
            envelope = EventEnvelope.from_payload(event.payload)
            if envelope is None or envelope.source.adapter_id != "claude-trellis":
                continue
            raw = event.payload.get("claude_hook", {})
            summaries.append({
                "kind": "claude_observation", "event_id": event.event_id,
                "cursor": event.store_sequence, "source": "claude-trellis",
                "value": {
                    "event_name": envelope.source.event_name,
                    "invocation_outcome": envelope.observation.get("invocation_outcome"),
                    "correlation": dict(envelope.correlation),
                    "quoted_data": _encoded(raw)[:900],
                    "details_incomplete": True, "verification": "unknown",
                },
            })
        view = replace(view, task_memory=tuple(summaries), gaps=tuple(dict.fromkeys((
            "claude:missing_events_not_reconstructed",
            "claude:tool_success_and_native_task_completion_are_not_acceptance",
            *view.gaps,
        ))))
        return view.render(max_chars=max_chars)

    def output(self, raw: Mapping[str, Any], source_scope: EventScope | None = None,
               max_chars: int = 6000) -> dict[str, Any]:
        if raw.get("hook_event_name") != "SessionStart":
            return {}
        return {"hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": self.resume(source_scope, max_chars),
        }}

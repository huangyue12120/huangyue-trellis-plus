"""Experimental GitHub Copilot CLI observations with explicit scope binding."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from .adapters import CodexTrellisAdapter
from .contracts import CaptureReceipt, Coverage, EventEnvelope, PlatformManifest, ScopeBinding, SourceRef
from .governance import collection_policy
from .runtime import read_document
from .store import EventScope, MemoryStore, StoreError


COPILOT_EVENTS = {
    "sessionStart": "hook",
    "userPromptSubmitted": "user_message",
    "userPromptTransformed": "user_message",
    "preToolUse": "tool_call",
    "postToolUse": "tool_result",
    "postToolUseFailure": "tool_result",
    "sessionEnd": "hook",
}
COPILOT_L3 = (
    "loading",
    "trust",
    "delivery",
    "output",
    "identity",
    "recovery",
    "cancellation",
    "kill",
)
PROMPT_EVENTS = {"userPromptSubmitted", "userPromptTransformed"}
TOOL_EVENTS = {"preToolUse", "postToolUse", "postToolUseFailure"}
COPILOT_CONFIG = ".github/copilot/agent-memory.json"
COPILOT_HOOKS = ".github/hooks/agent-memory-copilot.json"
COPILOT_WRAPPER = ".github/hooks/agent-memory-copilot.py"
COPILOT_METADATA_FIELDS = (
    "hookEventName",
    "eventName",
    "event",
    "sessionId",
    "cwd",
    "timestamp",
    "source",
    "eventId",
    "toolUseId",
    "toolName",
)


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise StoreError(f"{name} must be a non-empty string")
    return value


def _encoded(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(value: Any) -> str:
    return hashlib.sha256(_encoded(value).encode("utf-8")).hexdigest()


def _redact(value: Any, secrets: tuple[str, ...]) -> Any:
    if isinstance(value, str):
        result = value
        for secret in secrets:
            result = result.replace(secret, "[REDACTED]")
        return result
    if isinstance(value, dict):
        return {_redact(key, secrets): _redact(item, secrets) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact(item, secrets) for item in value]
    return value


def copilot_manifest() -> PlatformManifest:
    return PlatformManifest(
        manifest_schema=1,
        adapter_id="copilot-cli-trellis",
        adapter_version="1",
        host="github-copilot-cli",
        host_version=None,
        mode="command_hooks",
        os_name="unknown",
        events=tuple(COPILOT_EVENTS),
        capabilities={
            "cli_command_hooks": "configured",
            "session_start_context": "configured",
            "prompt_submission_observation": "configured",
            "prompt_transformation_observation": "configured",
            "tool_observation": "configured",
            "session_end_capture": "configured",
            "host_delivery": "unknown",
            "trust_admission": "unknown",
            "native_identity": "unknown",
            "process_recovery": "unknown",
        },
        response_protocol="sessionStart:additionalContext;others:no-decision",
    )


def local_path(root: Path, relative: str) -> Path:
    candidate = root / relative
    if not candidate.resolve().is_relative_to(root):
        raise StoreError("Copilot managed path escapes the explicit worktree")
    if any(parent.is_symlink() for parent in (candidate, *candidate.parents) if parent != root):
        raise StoreError("Copilot managed path must not use symlinks")
    return candidate


def validate_binding(root: Path, config: Mapping[str, Any], session_id: str) -> tuple[EventScope, Path, EventScope | None]:
    sessions = config.get("sessions")
    if not isinstance(sessions, dict) or session_id not in sessions:
        raise StoreError("Copilot session has no explicit binding")
    binding = sessions[session_id]
    if not isinstance(binding, dict):
        raise StoreError("Copilot binding must be an object")
    scope_value = binding.get("scope")
    if not isinstance(scope_value, Mapping):
        raise StoreError("Copilot binding scope must be an object")
    scope = EventScope.from_mapping(scope_value)
    if (
        scope.session_id != session_id
        or scope.project_id != config.get("project_id")
        or scope.worktree_id != config.get("worktree_id")
        or scope.task_id == "__unassigned__"
    ):
        raise StoreError("Copilot binding conflicts with explicit session/project/worktree/task")
    relative = _text(binding.get("task_path"), "task_path")
    task = local_path(root, relative)
    tasks_root = local_path(root, ".trellis/tasks")
    if task.parent.resolve() != tasks_root.resolve() or not task.is_dir():
        raise StoreError("Copilot task_path must be a live direct child of .trellis/tasks")
    for filename in ("task.json", "prd.md"):
        path = local_path(root, str(task.relative_to(root) / filename))
        if not path.is_file():
            raise StoreError(f"Copilot task is missing {filename}")
    if read_document(task / "task.json").get("id") != scope.task_id:
        raise StoreError("Copilot Trellis task id does not match explicit scope")
    source_value = binding.get("source_scope")
    source_scope = EventScope.from_mapping(source_value) if source_value is not None else None
    if source_scope is not None and any(
        getattr(source_scope, name) != getattr(scope, name)
        for name in ("project_id", "worktree_id", "task_id")
    ):
        raise StoreError("Copilot recovery source must share project, worktree and task")
    return scope, task, source_scope


def _govern_event(raw: Mapping[str, Any], policy: Mapping[str, Any]) -> tuple[dict[str, Any], tuple[str, ...]]:
    document = json.loads(json.dumps(dict(raw), allow_nan=False))
    gaps: list[str] = []
    if policy["raw"] == "metadata_only":
        for name, empty in (
            ("prompt", ""),
            ("transformedPrompt", ""),
            ("toolArgs", {}),
            ("toolInput", {}),
            ("toolResult", {}),
            ("result", {}),
            ("error", ""),
        ):
            if name in document:
                document[name] = empty
        document = {
            name: document[name]
            for name in COPILOT_METADATA_FIELDS
            if name in document
        }
        gaps.append("collection:original_excluded")
    for reference in policy["exclude_fields"]:
        field = reference.split(".")[-1]
        aliases = {
            "prompt": ("prompt", "transformedPrompt"),
            "tool_input": ("toolArgs", "toolInput"),
            "tool_response": ("toolResult", "result"),
        }
        for name in aliases.get(field, ()):
            if name in document:
                document[name] = "" if name in {"prompt", "transformedPrompt"} else None
                gaps.append("collection:field_excluded")
    secrets = tuple(policy["redact_values"])
    if secrets:
        document = _redact(document, secrets)
        gaps.append("collection:configured_redaction")
    return document, tuple(dict.fromkeys(gaps))


def _timestamp(raw: Mapping[str, Any]) -> int | float:
    value = raw.get("timestamp")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise StoreError("Copilot timestamp must be a non-negative epoch-millisecond number")
    return value


def _occurred_at(value: int | float) -> str:
    try:
        return datetime.fromtimestamp(float(value) / 1000, timezone.utc).isoformat().replace("+00:00", "Z")
    except (OverflowError, OSError, ValueError) as error:
        raise StoreError("Copilot timestamp is outside the supported date range") from error


def _event_name(raw: Mapping[str, Any], supplied: str | None) -> str:
    value = supplied or raw.get("hookEventName") or raw.get("eventName") or raw.get("event")
    return _text(value, "Copilot event name")


def _validate_event(name: str, raw: Mapping[str, Any]) -> None:
    if name == "sessionStart" and raw.get("source") not in {"startup", "resume", "new"}:
        raise StoreError("unsupported Copilot sessionStart source")
    if name == "userPromptSubmitted" and not isinstance(raw.get("prompt"), str):
        raise StoreError("Copilot userPromptSubmitted requires prompt text")
    if name == "userPromptTransformed" and not isinstance(raw.get("transformedPrompt"), str):
        raise StoreError("Copilot userPromptTransformed requires transformedPrompt text")
    if name == "userPromptTransformed" and "prompt" in raw and not isinstance(raw.get("prompt"), str):
        raise StoreError("Copilot transformed prompt field must be text when present")
    if name in TOOL_EVENTS:
        _text(raw.get("toolName"), f"Copilot {name} toolName")
        for field in ("toolArgs", "toolInput", "toolResult", "result"):
            if field in raw and not isinstance(raw[field], (Mapping, list, str, int, float, bool, type(None))):
                raise StoreError(f"Copilot {name} {field} must be JSON-compatible")
        if name == "postToolUseFailure" and not isinstance(raw.get("error"), str):
            raise StoreError("Copilot postToolUseFailure requires error text")


class CopilotAdapter:
    """Capture Copilot observations without turning them into authority."""

    def __init__(
        self,
        store: MemoryStore,
        scope: EventScope,
        root: Path | str,
        collection: Mapping[str, Any] | None = None,
    ):
        self.store = store
        self.scope = scope
        self.root = Path(root).resolve()
        self.collection = collection_policy(collection or {"raw": "metadata_only"})

    def capture(self, raw: Mapping[str, Any], event_name: str | None = None) -> CaptureReceipt:
        if not isinstance(raw, Mapping):
            raise StoreError("Copilot hook input must be an object")
        name = _event_name(raw, event_name)
        session_id = _text(raw.get("sessionId"), "Copilot sessionId")
        if session_id != self.scope.session_id:
            raise StoreError("Copilot hook session does not match explicit scope")
        cwd = _text(raw.get("cwd"), "Copilot cwd")
        cwd_path = Path(cwd)
        if not cwd_path.is_absolute() or not cwd_path.resolve().is_relative_to(self.root):
            raise StoreError("Copilot cwd is outside the explicit worktree")
        timestamp = _timestamp(raw)
        _validate_event(name, raw)
        native_id = raw.get("eventId")
        if native_id is not None:
            _text(native_id, "Copilot eventId")
        governed, collection_gaps = _govern_event(raw, self.collection)
        prompt_excluded = any(
            reference.split(".", 1)[0] == "prompt"
            for reference in self.collection["exclude_fields"]
        )
        digest = _digest(dict(raw))
        original_available = (
            name == "userPromptSubmitted"
            and self.collection["raw"] != "metadata_only"
            and not prompt_excluded
        )
        content_available = (
            name not in PROMPT_EVENTS
            or (
                self.collection["raw"] != "metadata_only"
                and not prompt_excluded
            )
        )
        prompt_role = (
            "submitted_original"
            if name == "userPromptSubmitted"
            else "transformed_model_input"
            if name == "userPromptTransformed"
            else None
        )
        prompt_provenance = None
        if name in PROMPT_EVENTS:
            content = raw.get("prompt") if name == "userPromptSubmitted" else raw.get("transformedPrompt")
            prompt_provenance = {
                "role": prompt_role,
                "content_digest": hashlib.sha256(str(content).encode("utf-8")).hexdigest(),
                "content_available": content_available,
                "original_available": original_available,
                "source_event": name,
                "user_approval": "unknown",
            }
        source = SourceRef(
            adapter_id="copilot-cli-trellis",
            adapter_version="1",
            mode="command_hooks",
            event_name=name,
            native_event_id=native_id,
            raw_digest=digest,
        )
        correlation = {
            field: raw[field]
            for field in ("toolUseId", "toolName")
            if field in raw and isinstance(raw[field], str)
        }
        outcome = (
            "failed"
            if name == "postToolUseFailure"
            else "succeeded"
            if name == "postToolUse"
            else "unknown"
        )
        observation: dict[str, Any] = {
            "authority": "observation",
            "verification": "unknown",
            "trellis_acceptance": "unknown",
            "user_approval": "unknown",
            "invocation_outcome": outcome,
        }
        if prompt_provenance is not None:
            observation["prompt_provenance"] = prompt_provenance
        gaps = ["copilot:host_delivery_not_verified", "copilot:missing_events_not_reconstructed"]
        if native_id is None:
            gaps.append("copilot:native_event_identity_unavailable")
        if name == "userPromptTransformed":
            gaps.append("copilot:untouched_original_unavailable")
        if name not in COPILOT_EVENTS:
            gaps.append(f"copilot:unsupported_event:{name}")
        payload: dict[str, Any] = {
            "authority": "observation",
            "copilot_event": governed,
            "timestamp_ms": timestamp,
        }
        if prompt_provenance is not None:
            payload["prompt_provenance"] = prompt_provenance
        if name not in COPILOT_EVENTS:
            payload["gap_kind"] = "copilot:unsupported_event"
        envelope = EventEnvelope(
            scope=self.scope,
            binding=ScopeBinding(self.scope, 1, "confirmed", source),
            source=source,
            kind=COPILOT_EVENTS.get(name, "gap"),
            observation=observation,
            correlation=correlation,
            coverage=Coverage(
                gaps=tuple((*gaps, *collection_gaps)),
                original_available=original_available,
                ordering="source",
            ),
            idempotency_key="copilot:" + (native_id if native_id is not None else "digest:" + digest),
            payload=payload,
            occurred_at=_occurred_at(timestamp),
        )
        return self.store.capture(envelope)

    def checkpoint(self) -> dict[str, Any]:
        checkpoint = CodexTrellisAdapter(self.store, self.scope).sync_checkpoint()
        return checkpoint.to_record()

    def resume(self, source_scope: EventScope | None = None, max_chars: int = 6000) -> str:
        view = CodexTrellisAdapter(self.store, self.scope).recovery_view(
            source_scope=source_scope,
            worktree_root=self.root,
        )
        summaries = []
        for event in view.recent_events:
            envelope = EventEnvelope.from_payload(event.payload)
            if envelope is None or envelope.source.adapter_id != "copilot-cli-trellis":
                continue
            raw = event.payload.get("copilot_event", {})
            provenance = event.payload.get("prompt_provenance")
            summaries.append(
                {
                    "kind": "copilot_observation",
                    "event_id": event.event_id,
                    "cursor": event.store_sequence,
                    "source": "copilot-cli-trellis",
                    "value": {
                        "event_name": envelope.source.event_name,
                        "invocation_outcome": envelope.observation.get("invocation_outcome"),
                        "prompt_provenance": provenance,
                        "correlation": dict(envelope.correlation),
                        "quoted_data": _encoded(raw)[:900],
                        "details_incomplete": True,
                        "verification": "unknown",
                    },
                }
            )
        handoff_gap = "copilot:explicit_source_handoff" if source_scope is not None else None
        gaps = [
            "copilot:missing_events_not_reconstructed",
            "copilot:transformed_text_is_not_user_approval",
        ]
        if handoff_gap is not None:
            gaps.append(handoff_gap)
        view = replace(
            view,
            task_memory=tuple(summaries),
            gaps=tuple(dict.fromkeys((*gaps, *view.gaps))),
        )
        return view.render(max_chars=max_chars)

    def output(
        self,
        raw: Mapping[str, Any],
        event_name: str | None = None,
        source_scope: EventScope | None = None,
        max_chars: int = 6000,
    ) -> dict[str, Any]:
        if _event_name(raw, event_name) != "sessionStart":
            return {}
        return {"additionalContext": self.resume(source_scope, max_chars)}

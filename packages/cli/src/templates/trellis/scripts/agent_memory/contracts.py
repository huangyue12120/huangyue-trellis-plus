"""Host-neutral capture contracts layered on the v1 memory event format."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping


ENGINEERING_EVIDENCE_TYPES = (
    "requirement",
    "plan",
    "approval",
    "implementation",
    "verification_started",
    "verification_result",
    "spec_review",
    "acceptance",
    "delivery",
    "handoff",
    "gap",
)

ENGINEERING_STATES = (
    "planned",
    "approved",
    "claimed",
    "implementing",
    "verifying",
    "reviewed",
    "accepted",
    "delivered",
    "blocked",
    "unknown",
    "interrupted",
)

HANDOFF_ACTIONS = (
    "offer",
    "claim",
    "ack",
    "progress",
    "interrupt",
    "resume",
    "complete",
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _text(value: Any, name: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str) or (not allow_empty and not value.strip()):
        raise ValueError(f"{name} must be a non-empty string")
    return value


def _mapping(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{name} must be an object")
    return dict(value)


def validate_engineering_evidence_type(value: Any) -> str:
    evidence_type = _text(value, "evidence_type")
    if evidence_type not in ENGINEERING_EVIDENCE_TYPES:
        raise ValueError(f"unsupported engineering evidence type: {evidence_type}")
    return evidence_type


def validate_engineering_state(value: Any) -> str:
    state = _text(value, "engineering state")
    if state not in ENGINEERING_STATES:
        raise ValueError(f"unsupported engineering state: {state}")
    return state


def validate_handoff_action(value: Any) -> str:
    action = _text(value, "handoff action")
    if action not in HANDOFF_ACTIONS:
        raise ValueError(f"unsupported handoff action: {action}")
    return action


@dataclass(frozen=True)
class SourceRef:
    adapter_id: str
    adapter_version: str
    host_version: str | None = None
    mode: str | None = None
    event_name: str | None = None
    native_event_id: str | None = None
    raw_ref: str | None = None
    raw_digest: str | None = None

    def __post_init__(self) -> None:
        _text(self.adapter_id, "source adapter_id")
        _text(self.adapter_version, "source adapter_version")
        for name in ("host_version", "mode", "event_name", "native_event_id", "raw_ref", "raw_digest"):
            value = getattr(self, name)
            if value is not None:
                _text(value, f"source {name}")

    def to_record(self) -> dict[str, Any]:
        return {name: value for name, value in {
            "adapter_id": self.adapter_id,
            "adapter_version": self.adapter_version,
            "host_version": self.host_version,
            "mode": self.mode,
            "event_name": self.event_name,
            "native_event_id": self.native_event_id,
            "raw_ref": self.raw_ref,
            "raw_digest": self.raw_digest,
        }.items() if value is not None}

    @classmethod
    def from_record(cls, value: Mapping[str, Any]) -> "SourceRef":
        data = _mapping(value, "source")
        try:
            return cls(adapter_id=_text(data.get("adapter_id"), "source adapter_id"),
                       adapter_version=_text(data.get("adapter_version"), "source adapter_version"),
                       **{name: data.get(name) for name in (
                "host_version", "mode", "event_name",
                "native_event_id", "raw_ref", "raw_digest",
            )})
        except (TypeError, ValueError) as error:
            raise ValueError(str(error)) from error


@dataclass(frozen=True)
class ScopeBinding:
    scope: Any
    revision: int
    status: str = "confirmed"
    source_ref: SourceRef | None = None

    def __post_init__(self) -> None:
        if type(self.revision) is not int or self.revision < 1:
            raise ValueError("binding revision must be a positive integer")
        if self.status not in {"confirmed", "unassigned", "conflict"}:
            raise ValueError(f"unsupported binding status: {self.status}")
        if self.status == "confirmed" and self.scope is None:
            raise ValueError("confirmed binding requires scope")
        if self.scope is None and self.status != "unassigned":
            raise ValueError("unassigned binding is required when scope is absent")
        if self.scope is not None:
            from .store import EventScope

            if not isinstance(self.scope, EventScope):
                raise ValueError("binding scope must be an EventScope or null")
        if self.source_ref is not None and not isinstance(self.source_ref, SourceRef):
            raise ValueError("binding source_ref must be a SourceRef")

    def to_record(self) -> dict[str, Any]:
        return {
            "scope": self.scope.as_dict() if self.scope is not None else None,
            "revision": self.revision,
            "status": self.status,
            "source_ref": self.source_ref.to_record() if self.source_ref else None,
        }

    @classmethod
    def from_record(cls, value: Mapping[str, Any]) -> "ScopeBinding":
        data = _mapping(value, "binding")
        scope_value = data.get("scope")
        scope = None
        if scope_value is not None:
            from .store import EventScope

            scope = EventScope.from_mapping(scope_value)
        source = data.get("source_ref")
        try:
            return cls(scope=scope, revision=data["revision"], status=data["status"],
                       source_ref=SourceRef.from_record(source) if source is not None else None)
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"invalid binding: {error}") from error


@dataclass(frozen=True)
class Coverage:
    gaps: tuple[str, ...] = ()
    truncated: bool = False
    original_available: bool | None = None
    ordering: str = "arrival"

    def __post_init__(self) -> None:
        if not isinstance(self.gaps, tuple) or any(not isinstance(item, str) or not item.strip() for item in self.gaps):
            raise ValueError("coverage gaps must be non-empty strings")
        if type(self.truncated) is not bool:
            raise ValueError("coverage truncated must be boolean")
        if self.original_available is not None and type(self.original_available) is not bool:
            raise ValueError("coverage original_available must be boolean or null")
        if self.ordering not in {"arrival", "source", "unknown"}:
            raise ValueError("coverage ordering must be arrival, source, or unknown")

    def to_record(self) -> dict[str, Any]:
        return {"gaps": list(self.gaps), "truncated": self.truncated,
                "original_available": self.original_available, "ordering": self.ordering}

    @classmethod
    def from_record(cls, value: Mapping[str, Any]) -> "Coverage":
        data = _mapping(value, "coverage")
        gaps = data.get("gaps", ())
        if not isinstance(gaps, (list, tuple)):
            raise ValueError("coverage gaps must be an array")
        return cls(gaps=tuple(gaps), truncated=data.get("truncated", False),
                   original_available=data.get("original_available"), ordering=data.get("ordering", "arrival"))


@dataclass(frozen=True)
class EventEnvelope:
    scope: Any
    binding: ScopeBinding
    source: SourceRef
    kind: str
    observation: Mapping[str, Any] = field(default_factory=dict)
    correlation: Mapping[str, Any] = field(default_factory=dict)
    coverage: Coverage = field(default_factory=Coverage)
    idempotency_key: str = ""
    payload: Mapping[str, Any] = field(default_factory=dict)
    event_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    source_sequence: int | None = None
    parent_agent_id: str | None = None
    occurred_at: str = field(default_factory=_now)

    def __post_init__(self) -> None:
        from .store import EventScope

        if not isinstance(self.scope, EventScope):
            raise ValueError("envelope scope must be an EventScope")
        if not isinstance(self.binding, ScopeBinding) or self.binding.scope != self.scope:
            raise ValueError("envelope binding scope must match envelope scope")
        if not isinstance(self.source, SourceRef):
            raise ValueError("envelope source is required")
        if not isinstance(self.coverage, Coverage):
            raise ValueError("envelope coverage is required")
        _text(self.kind, "envelope kind")
        _text(self.idempotency_key, "envelope idempotency_key")
        _text(self.event_id, "envelope event_id")
        _text(self.occurred_at, "envelope occurred_at")
        for name, value in (("observation", self.observation), ("correlation", self.correlation), ("payload", self.payload)):
            _mapping(value, f"envelope {name}")
        if type(self.source_sequence) is not int and self.source_sequence is not None:
            raise ValueError("source_sequence must be an integer or null")
        if self.source_sequence is not None and self.source_sequence < 0:
            raise ValueError("source_sequence must be non-negative")
        if self.parent_agent_id is not None:
            _text(self.parent_agent_id, "parent_agent_id")

    def to_payload(self) -> dict[str, Any]:
        payload = dict(self.payload)
        payload["_envelope"] = {
            "schema_version": 1,
            "scope": self.scope.as_dict(),
            "binding": self.binding.to_record(),
            "source": self.source.to_record(),
            "observation": dict(self.observation),
            "correlation": dict(self.correlation),
            "coverage": self.coverage.to_record(),
            "idempotency_key": self.idempotency_key,
            "kind": self.kind,
            "event_id": self.event_id,
            "source_sequence": self.source_sequence,
            "parent_agent_id": self.parent_agent_id,
            "occurred_at": self.occurred_at,
        }
        return payload

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> "EventEnvelope | None":
        data = _mapping(payload, "payload")
        raw = data.get("_envelope")
        if raw is None:
            return None
        envelope = _mapping(raw, "_envelope")
        if envelope.get("schema_version") != 1:
            raise ValueError("unsupported envelope schema version")
        from .store import EventScope

        try:
            scope = EventScope.from_mapping(envelope["scope"])
            return cls(scope=scope, binding=ScopeBinding.from_record(envelope["binding"]),
                       source=SourceRef.from_record(envelope["source"]), kind=envelope["kind"],
                       observation=envelope.get("observation", {}), correlation=envelope.get("correlation", {}),
                       coverage=Coverage.from_record(envelope.get("coverage", {})),
                       idempotency_key=envelope["idempotency_key"], payload={k: v for k, v in data.items() if k != "_envelope"},
                       event_id=envelope["event_id"], source_sequence=envelope.get("source_sequence"),
                       parent_agent_id=envelope.get("parent_agent_id"), occurred_at=envelope["occurred_at"])
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"invalid event envelope: {error}") from error


@dataclass(frozen=True)
class CaptureReceipt:
    status: str
    event: Any
    quality: str = "exact"

    def __post_init__(self) -> None:
        if self.status not in {"persisted", "duplicate"}:
            raise ValueError("receipt status must be persisted or duplicate")
        if self.quality not in {"exact", "ambiguous"}:
            raise ValueError("receipt quality must be exact or ambiguous")

    @property
    def event_id(self) -> str:
        return self.event.event_id

    @property
    def cursor(self) -> int | None:
        return self.event.store_sequence

    def to_record(self) -> dict[str, Any]:
        return {"status": self.status, "event_id": self.event_id, "cursor": self.cursor,
                "durable": True, "quality": self.quality, "semantic_status": "unprocessed"}


@dataclass(frozen=True)
class PlatformManifest:
    manifest_schema: int
    adapter_id: str
    adapter_version: str
    host: str
    host_version: str | None
    mode: str
    os_name: str
    events: tuple[str, ...] = ()
    capabilities: Mapping[str, str] = field(default_factory=dict)
    response_protocol: str = "none"

    def __post_init__(self) -> None:
        if self.manifest_schema != 1:
            raise ValueError(f"unsupported manifest schema version: {self.manifest_schema}")
        for name, value in (("adapter_id", self.adapter_id), ("adapter_version", self.adapter_version),
                            ("host", self.host), ("mode", self.mode), ("os_name", self.os_name),
                            ("response_protocol", self.response_protocol)):
            _text(value, f"manifest {name}")
        if self.host_version is not None:
            _text(self.host_version, "manifest host_version")
        if not isinstance(self.events, tuple) or any(not isinstance(item, str) or not item.strip() for item in self.events):
            raise ValueError("manifest events must be non-empty strings")
        if not isinstance(self.capabilities, Mapping):
            raise ValueError("manifest capabilities must be an object")
        allowed = {"verified", "configured", "unknown"}
        if any(not isinstance(name, str) or status not in allowed for name, status in self.capabilities.items()):
            raise ValueError("manifest capabilities must use verified, configured, or unknown")

    def to_record(self) -> dict[str, Any]:
        return {
            "manifest_schema": self.manifest_schema,
            "adapter_id": self.adapter_id,
            "adapter_version": self.adapter_version,
            "host": self.host,
            "host_version": self.host_version,
            "mode": self.mode,
            "os": self.os_name,
            "events": sorted(self.events),
            "capabilities": {key: self.capabilities[key] for key in sorted(self.capabilities)},
            "response_protocol": self.response_protocol,
        }

    @classmethod
    def from_record(cls, value: Mapping[str, Any]) -> "PlatformManifest":
        data = _mapping(value, "manifest")
        events = data.get("events", ())
        if not isinstance(events, (list, tuple)):
            raise ValueError("manifest events must be an array")
        return cls(manifest_schema=data["manifest_schema"], adapter_id=data["adapter_id"],
                   adapter_version=data["adapter_version"], host=data["host"],
                   host_version=data.get("host_version"), mode=data["mode"],
                   os_name=_text(data.get("os", data.get("os_name")), "manifest os"), events=tuple(events),
                   capabilities=data.get("capabilities", {}), response_protocol=data.get("response_protocol", "none"))


def codex_manifest() -> PlatformManifest:
    """Conservative inventory; configuration is not host delivery evidence."""
    return PlatformManifest(
        manifest_schema=1,
        adapter_id="codex-trellis",
        adapter_version="1",
        host="codex",
        host_version=None,
        mode="unknown",
        os_name="unknown",
        events=tuple(sorted({"SessionStart", "SessionEnd", "PreCompact", "PostCompact", "UserPromptSubmit",
                             "PreToolUse", "PostToolUse", "SubagentStart", "SubagentStop", "Stop"})),
        capabilities={
            "codex_hooks": "configured",
            "session_start": "unknown",
            "pre_compact": "unknown",
            "subagent_transcript": "unknown",
            "trellis_channel": "unknown",
        },
        response_protocol="hookSpecificOutput.additionalContext",
    )

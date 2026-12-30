"""Optional Herdr orchestration facade and fixed MCP JSONL boundary.

The facade is deliberately thinner than the local Trellis runtime: it validates
scope and tool input, delegates external operations to a transport, and records
the resulting observation through ``CodexTrellisAdapter``.  It never owns task
state, channel state, verification, acceptance, or memory promotion.
"""

from __future__ import annotations

import hashlib
import json
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, IO, Mapping, Protocol

from .adapters import CodexTrellisAdapter
from .contracts import SourceRef
from .store import EventScope, MemoryEvent, StoreError
from .herdr_transport import HerdrTransport, TransportError
from .runtime_notices import NoticeStatus, observe_notice


MCP_PROTOCOL_VERSION = "2025-06-18"
HERDR_ADAPTER_VERSION = "0.7.0"
HERDR_SCHEMA_VERSION = 1
HERDR_SCHEMA_DIGEST = "9e2af207e9aa8183d4aeca5fde9cc48e7909bb40cdbd7cf21608a6d3ea78075b"
HERDR_NATIVE_PROTOCOL = 22
MCP_SERVER_NAME = "trellis-herdr-adapter"
MAX_EVIDENCE_BYTES = 64 * 1024
MAX_RESULT_CHARS = 8 * 1024
MAX_IDEMPOTENCY_KEY_CHARS = 256
AGENT_STATUSES = ("idle", "working", "blocked", "done", "unknown")
READ_SOURCES = ("visible", "recent", "recent_unwrapped", "detection")
READ_FORMATS = ("text", "ansi")

SCOPE_FIELDS = (
    "project_id",
    "worktree_id",
    "task_id",
    "session_id",
    "agent_id",
    "run_id",
)
MUTATING_TOOLS = {
    "spawn_agent",
    "send_to_agent",
    "checkpoint_task",
    "record_agent_memory",
}
LOCAL_TOOLS = {"checkpoint_task", "record_agent_memory", "resume_task"}
HERDR_TOOLS = {
    "spawn_agent",
    "list_active_agents",
    "send_to_agent",
    "get_agent_status",
    "get_agent_result",
}
TOOL_NAMES = (
    "spawn_agent",
    "list_active_agents",
    "send_to_agent",
    "get_agent_status",
    "get_agent_result",
    "checkpoint_task",
    "record_agent_memory",
    "resume_task",
)


class HerdrAdapterError(RuntimeError):
    """Stable, bounded error returned by the adapter boundary."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        scope: EventScope | None = None,
        evidence: Mapping[str, Any] | None = None,
        runtime_notice: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.scope = scope
        self.evidence = dict(evidence or {})
        self.runtime_notice = dict(runtime_notice or {})

    def to_record(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
            "retryable": self.retryable,
        }
        if self.scope is not None:
            result["scope"] = self.scope.as_dict()
        if self.evidence:
            result["evidence"] = _bounded(self.evidence)
        if self.runtime_notice:
            result["runtime_notice"] = _bounded(self.runtime_notice)
        return result


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(value: Any) -> str:
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def _bounded(value: Any, *, depth: int = 0, max_chars: int = MAX_RESULT_CHARS) -> Any:
    """Return JSON-safe evidence without allowing native output to grow unbounded."""
    if depth > 5:
        return "[depth omitted]"
    if isinstance(value, str):
        if len(value) <= max_chars:
            return value
        return value[: max_chars - 32] + "...[truncated]"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, Mapping):
        items = sorted(((str(key), item) for key, item in value.items()), key=lambda pair: pair[0])
        bounded_items: dict[str, Any] = {}
        for key, item in items[:64]:
            bounded_items[key] = _bounded(item, depth=depth + 1, max_chars=max_chars)
        if len(items) > 64:
            bounded_items["__truncated_keys__"] = len(items) - 64
        return bounded_items
    if isinstance(value, (list, tuple)):
        values = [_bounded(item, depth=depth + 1, max_chars=max_chars) for item in value[:64]]
        if len(value) > 64:
            values.append(f"...[{len(value) - 64} additional items omitted]")
        return values
    return str(value)[: max_chars - 32] + "...[unsupported]"


def _scope_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {name: {"type": "string", "minLength": 1} for name in SCOPE_FIELDS},
        "required": list(SCOPE_FIELDS),
        "additionalProperties": False,
    }


def _object_schema(*, required: tuple[str, ...], properties: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {"scope": _scope_schema(), **dict(properties)},
        "required": ["scope", *required],
        "additionalProperties": False,
    }


def tool_definitions() -> list[dict[str, Any]]:
    """Return deterministic MCP tool definitions for the H1 contract."""
    return [
        {
            "name": "spawn_agent",
            "description": "Start one scoped Herdr agent and retain a lifecycle observation.",
            "inputSchema": _object_schema(
                required=("idempotency_key", "name", "kind", "pane_id"),
                properties={
                    "idempotency_key": {"type": "string", "minLength": 1},
                    "name": {"type": "string", "minLength": 1, "maxLength": 256},
                    "kind": {"type": "string", "minLength": 1, "maxLength": 128},
                    "pane_id": {"type": "string", "minLength": 1, "maxLength": 256},
                    "args": {"type": "array", "items": {"type": "string"}, "maxItems": 256},
                    "timeout_ms": {"type": "integer", "minimum": 3001, "maximum": 300000},
                },
            ),
        },
        {
            "name": "list_active_agents",
            "description": "Observe active Herdr agents in the exact authorized scope.",
            "inputSchema": _object_schema(required=(), properties={}),
        },
        {
            "name": "send_to_agent",
            "description": "Send one bounded prompt to a scoped Herdr agent.",
            "inputSchema": _object_schema(
                required=("idempotency_key", "target", "text"),
                properties={
                    "idempotency_key": {"type": "string", "minLength": 1},
                    "target": {"type": "string", "minLength": 1, "maxLength": 256},
                    "text": {"type": "string", "minLength": 1, "maxLength": MAX_RESULT_CHARS},
                    "wait": {
                        "type": "object",
                        "properties": {
                            "until": {"type": "array", "items": {"type": "string", "enum": list(AGENT_STATUSES)}},
                            "timeout_ms": {"type": "integer", "minimum": 0, "maximum": 600000},
                        },
                        "additionalProperties": False,
                    },
                },
            ),
        },
        {
            "name": "get_agent_status",
            "description": "Read an agent status observation without treating it as verification.",
            "inputSchema": _object_schema(
                required=("target",),
                properties={"target": {"type": "string", "minLength": 1, "maxLength": 256}},
            ),
        },
        {
            "name": "get_agent_result",
            "description": "Read a bounded agent result observation with explicit source selection.",
            "inputSchema": _object_schema(
                required=("target", "source"),
                properties={
                    "target": {"type": "string", "minLength": 1, "maxLength": 256},
                    "source": {"type": "string", "minLength": 1, "maxLength": 4096},
                    "format": {"type": "string", "enum": list(READ_FORMATS)},
                    "lines": {"type": "integer", "minimum": 0, "maximum": 2000},
                    "strip_ansi": {"type": "boolean"},
                },
            ),
        },
        {
            "name": "checkpoint_task",
            "description": "Persist a local Trellis checkpoint; Herdr is not required.",
            "inputSchema": _object_schema(
                required=("idempotency_key", "checkpoint"),
                properties={
                    "idempotency_key": {"type": "string", "minLength": 1},
                    "checkpoint": {
                        "type": "object",
                        "properties": {
                            "confirmed_decisions": {"type": "array", "items": {"type": "object"}},
                            "completed": {"type": "array", "items": {"type": "object"}},
                            "active": {"type": "array", "items": {"type": "object"}},
                            "blocked": {"type": "array", "items": {"type": "object"}},
                            "verification": {"type": "object"},
                            "next_steps": {"type": "array", "items": {"type": "object"}},
                            "gaps": {"type": "array", "items": {"type": "object"}},
                            "state": {"type": "string", "enum": ["planned", "active", "blocked", "paused", "completed", "archived", "conflict"]},
                            "last_semantic_cursor": {"type": "integer", "minimum": 0},
                        },
                        "additionalProperties": False,
                    },
                },
            ),
        },
        {
            "name": "record_agent_memory",
            "description": "Record scoped observation memory locally without promotion or approval.",
            "inputSchema": _object_schema(
                required=("idempotency_key", "memory"),
                properties={
                    "idempotency_key": {"type": "string", "minLength": 1},
                    "kind": {"type": "string", "minLength": 1, "maxLength": 128},
                    "memory": {"type": "object", "additionalProperties": True},
                },
            ),
        },
        {
            "name": "resume_task",
            "description": "Render the exact local recovery view; Herdr is not required.",
            "inputSchema": _object_schema(
                required=(),
                properties={
                    "max_chars": {"type": "integer", "minimum": 256, "maximum": 20000},
                    "recent_limit": {"type": "integer", "minimum": 0, "maximum": 200},
                },
            ),
        },
    ]


@dataclass(frozen=True)
class _Request:
    tool: str
    arguments: dict[str, Any]
    scope: EventScope
    binding_status: str
    idempotency_key: str | None
    request_digest: str
    correlation_id: str


class ScopeAuthorizer:
    """Fail-closed exact-scope authorization for every public operation."""

    def __init__(self, expected: EventScope) -> None:
        self.expected = expected

    def authorize(self, raw: Any) -> tuple[EventScope, str]:
        if not isinstance(raw, Mapping):
            raise HerdrAdapterError("missing_binding", "scope must contain all six fields")
        try:
            scope = EventScope.from_mapping(raw)
        except (StoreError, TypeError, ValueError) as error:
            raise HerdrAdapterError("missing_binding", str(error)) from error
        mismatches = [
            name for name in SCOPE_FIELDS if getattr(scope, name) != getattr(self.expected, name)
        ]
        if mismatches:
            raise HerdrAdapterError(
                "scope_forbidden",
                "scope does not match the authorized binding: " + ",".join(mismatches),
                scope=scope,
            )
        status = "unassigned" if any(
            getattr(scope, name) == "__unassigned__" for name in ("task_id", "agent_id", "run_id")
        ) else "confirmed"
        return scope, status


class HerdrFacade:
    """Stable H1 tools over a local adapter and an optional Herdr transport."""

    def __init__(
        self,
        adapter: CodexTrellisAdapter,
        *,
        transport: HerdrTransport | None = None,
        evidence_dir: Path | str | None = None,
        max_evidence_bytes: int = MAX_EVIDENCE_BYTES,
        target_bindings: Mapping[str, str] | None = None,
        project_root: Path | str | None = None,
    ) -> None:
        if not isinstance(adapter, CodexTrellisAdapter):
            raise TypeError("adapter must be a CodexTrellisAdapter")
        if type(max_evidence_bytes) is not int or max_evidence_bytes < 1024:
            raise ValueError("max_evidence_bytes must be at least 1024")
        self.adapter = adapter
        self.transport = transport
        self.authorizer = ScopeAuthorizer(adapter.scope)
        self.evidence_dir = Path(evidence_dir) if evidence_dir is not None else adapter.store.root / "herdr-evidence"
        self.max_evidence_bytes = max_evidence_bytes
        self.target_bindings = self._normalize_target_bindings(target_bindings)
        self.project_root = Path(project_root).resolve() if project_root is not None else Path.cwd().resolve()
        self.evidence_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _normalize_target_bindings(bindings: Mapping[str, str] | None) -> dict[str, str]:
        if bindings is None:
            return {}
        if not isinstance(bindings, Mapping):
            raise TypeError("target_bindings must be an object")
        normalized: dict[str, str] = {}
        for agent_id, target in bindings.items():
            if (
                not isinstance(agent_id, str)
                or not agent_id.strip()
                or not isinstance(target, str)
                or not target.strip()
            ):
                raise ValueError("target_bindings keys and values must be non-empty strings")
            normalized[agent_id] = target
        return normalized

    @property
    def support_mode(self) -> str:
        if self.transport is None:
            return "disabled"
        return str(getattr(self.transport, "mode", getattr(self.transport, "support_mode", "fake-l1-l2")))

    def list_tools(self) -> dict[str, Any]:
        return {"tools": tool_definitions()}

    def call_with_context(
        self,
        tool: str,
        arguments: Mapping[str, Any] | None = None,
        metadata: Any = None,
    ) -> dict[str, Any]:
        del metadata
        return self.call(tool, arguments)

    def call(self, tool: str, arguments: Mapping[str, Any] | None = None) -> dict[str, Any]:
        if tool not in TOOL_NAMES:
            raise HerdrAdapterError("unknown_tool", f"unsupported tool: {tool}")
        if not isinstance(arguments, Mapping):
            raise HerdrAdapterError("invalid_parameters", "tool arguments must be an object")
        normalized = dict(arguments)
        self._validate_tool_arguments(tool, normalized)
        try:
            scope, binding_status = self.authorizer.authorize(normalized.get("scope"))
        except HerdrAdapterError as error:
            if error.scope is None:
                error.scope = self.adapter.scope  # type: ignore[misc]
            raise
        self._authorize_target(scope, tool, normalized)
        idempotency_key = normalized.get("idempotency_key")
        request_body = {key: value for key, value in normalized.items() if key != "idempotency_key"}
        request_digest = _digest({"tool": tool, "arguments": request_body, "scope": scope.as_dict()})
        correlation_id = str(uuid.uuid4())
        request = _Request(
            tool,
            normalized,
            scope,
            binding_status,
            idempotency_key,
            request_digest,
            correlation_id,
        )
        if idempotency_key is not None:
            replay = self._existing_idempotency(request)
            if replay is not None:
                replay["replayed"] = True
                return replay
            if tool in MUTATING_TOOLS:
                self._reserve_pending(request)
        if tool in LOCAL_TOOLS:
            return self._call_local(request)
        return self._call_herdr(request)

    def _authorize_target(self, scope: EventScope, tool: str, arguments: Mapping[str, Any]) -> None:
        if tool not in {"send_to_agent", "get_agent_status", "get_agent_result"}:
            return
        target = arguments.get("target")
        if not isinstance(target, str) or not target.strip():
            raise HerdrAdapterError("missing_binding", "agent target binding is required", scope=scope)
        allowed = self._authorized_targets(scope)
        if not allowed:
            raise HerdrAdapterError(
                "missing_binding",
                "scope has no assigned agent target; reconcile the agent binding before use",
                scope=scope,
            )
        if target not in allowed:
            raise HerdrAdapterError(
                "scope_forbidden",
                "target does not match the authorized agent/pane binding",
                scope=scope,
                evidence={"target": target},
            )

    def _owned_children(self, scope: EventScope) -> dict[str, set[str]]:
        children: dict[str, set[str]] = {}
        for event in self.adapter.store.read_events(scope):
            if event.kind != "herdr_lifecycle":
                continue
            payload = event.payload
            marker = payload.get("_herdr")
            response = marker.get("response") if isinstance(marker, Mapping) else None
            if (
                not isinstance(marker, Mapping)
                or marker.get("tool") != "spawn_agent"
                or not isinstance(response, Mapping)
                or response.get("ok") is not True
                or response.get("scope") != scope.as_dict()
            ):
                continue
            observation = payload.get("observation")
            agent = observation.get("agent") if isinstance(observation, Mapping) else None
            if not isinstance(agent, Mapping):
                continue
            agent_id, pane_id = agent.get("agent_id"), agent.get("pane_id")
            if not isinstance(agent_id, str) or not agent_id or not isinstance(pane_id, str) or not pane_id:
                continue
            children[agent_id] = {agent_id, pane_id}
        return children

    def _authorized_targets(self, scope: EventScope) -> set[str]:
        allowed: set[str] = set()
        bound = self._bound_target(scope)
        if bound is not None:
            allowed.add(bound)
        for identities in self._owned_children(scope).values():
            allowed.update(identities)
        return allowed

    def _bound_target(self, scope: EventScope) -> str | None:
        configured = self.target_bindings.get(scope.agent_id)
        if configured is not None:
            return configured
        if getattr(self.transport, "allocates_panes", False):
            return None
        if scope.agent_id != "__unassigned__":
            return scope.agent_id
        return None

    def _validate_tool_arguments(self, tool: str, arguments: Mapping[str, Any]) -> None:
        allowed_by_tool = {
            "spawn_agent": {
                "scope", "idempotency_key", "name", "kind", "pane_id", "args", "timeout_ms",
            },
            "list_active_agents": {"scope"},
            "send_to_agent": {"scope", "idempotency_key", "target", "text", "wait"},
            "get_agent_status": {"scope", "target"},
            "get_agent_result": {"scope", "target", "source", "format", "lines", "strip_ansi"},
            "checkpoint_task": {"scope", "idempotency_key", "checkpoint"},
            "record_agent_memory": {"scope", "idempotency_key", "kind", "memory"},
            "resume_task": {"scope", "max_chars", "recent_limit"},
        }
        unknown = sorted(set(arguments) - allowed_by_tool[tool])
        if unknown:
            raise HerdrAdapterError("invalid_parameters", f"unsupported parameter(s): {','.join(unknown)}")
        required: dict[str, tuple[str, ...]] = {
            "spawn_agent": ("scope", "idempotency_key", "name", "kind", "pane_id"),
            "list_active_agents": ("scope",),
            "send_to_agent": ("scope", "idempotency_key", "target", "text"),
            "get_agent_status": ("scope", "target"),
            "get_agent_result": ("scope", "target", "source"),
            "checkpoint_task": ("scope", "idempotency_key", "checkpoint"),
            "record_agent_memory": ("scope", "idempotency_key", "memory"),
            "resume_task": ("scope",),
        }
        if tool == "spawn_agent" and getattr(self.transport, "allocates_panes", False):
            required[tool] = ("scope", "idempotency_key", "name", "kind")
        missing = [name for name in required[tool] if name not in arguments]
        if missing:
            raise HerdrAdapterError("invalid_parameters", "missing parameter(s): " + ",".join(missing))
        for name in ("scope", "checkpoint", "memory"):
            if name in arguments and not isinstance(arguments[name], Mapping):
                raise HerdrAdapterError("invalid_parameters", f"{name} must be an object")
        if isinstance(arguments.get("scope"), Mapping):
            unknown_scope = sorted(set(arguments["scope"]) - set(SCOPE_FIELDS))
            if unknown_scope:
                raise HerdrAdapterError(
                    "invalid_parameters",
                    "unsupported scope field(s): " + ",".join(unknown_scope),
                )
            if (
                tool in HERDR_TOOLS
                and all(field in arguments["scope"] for field in SCOPE_FIELDS)
                and any(arguments["scope"].get(field) == "__unassigned__" for field in ("task_id", "agent_id", "run_id"))
            ):
                raise HerdrAdapterError(
                    "missing_binding",
                    "Herdr operations require assigned task, agent, and run bindings",
                )
        if "args" in arguments:
            if (
                not isinstance(arguments["args"], list)
                or any(not isinstance(item, str) for item in arguments["args"])
                or len(arguments["args"]) > 256
            ):
                raise HerdrAdapterError("invalid_parameters", "args must be an array of strings")
        if "wait" in arguments:
            wait = arguments["wait"]
            if not isinstance(wait, Mapping):
                raise HerdrAdapterError("invalid_parameters", "wait must be an object")
            unknown_wait = sorted(set(wait) - {"until", "timeout_ms"})
            if unknown_wait:
                raise HerdrAdapterError(
                    "invalid_parameters",
                    "unsupported wait field(s): " + ",".join(unknown_wait),
                )
            until = wait.get("until", [])
            if (
                not isinstance(until, list)
                or any(not isinstance(item, str) or item not in AGENT_STATUSES for item in until)
            ):
                raise HerdrAdapterError("invalid_parameters", "wait.until must contain valid agent statuses")
            if "timeout_ms" in wait and (
                type(wait["timeout_ms"]) is not int or wait["timeout_ms"] < 0 or wait["timeout_ms"] > 600000
            ):
                raise HerdrAdapterError("invalid_parameters", "wait.timeout_ms must be between 0 and 600000")
        for name in ("idempotency_key", "name", "kind", "pane_id", "target", "text", "source", "format"):
            if name in arguments and (not isinstance(arguments[name], str) or not arguments[name].strip()):
                raise HerdrAdapterError("invalid_parameters", f"{name} must be a non-empty string")
        max_lengths = {
            "name": 256,
            "kind": 128,
            "pane_id": 256,
            "target": 256,
            "source": 4096,
            "format": 16,
        }
        for name, maximum in max_lengths.items():
            if name in arguments and len(arguments[name]) > maximum:
                raise HerdrAdapterError("invalid_parameters", f"{name} exceeds the bounded limit")
        if "idempotency_key" in arguments and len(arguments["idempotency_key"]) > MAX_IDEMPOTENCY_KEY_CHARS:
            raise HerdrAdapterError("invalid_parameters", "idempotency_key exceeds the bounded limit")
        if "text" in arguments and len(arguments["text"]) > MAX_RESULT_CHARS:
            raise HerdrAdapterError("invalid_parameters", "text exceeds the bounded limit")
        for name in ("timeout_ms", "lines", "max_chars", "recent_limit"):
            if name in arguments and (
                type(arguments[name]) is not int or arguments[name] < 0
            ):
                raise HerdrAdapterError("invalid_parameters", f"{name} must be a non-negative integer")
        if "lines" in arguments and arguments["lines"] > 2000:
            raise HerdrAdapterError("invalid_parameters", "lines must be between 0 and 2000")
        if "max_chars" in arguments and not 256 <= arguments["max_chars"] <= 20000:
            raise HerdrAdapterError("invalid_parameters", "max_chars must be between 256 and 20000")
        if "recent_limit" in arguments and arguments["recent_limit"] > 200:
            raise HerdrAdapterError("invalid_parameters", "recent_limit must be between 0 and 200")
        if "strip_ansi" in arguments and type(arguments["strip_ansi"]) is not bool:
            raise HerdrAdapterError("invalid_parameters", "strip_ansi must be boolean")
        if tool in MUTATING_TOOLS and not arguments.get("idempotency_key"):
            raise HerdrAdapterError("idempotency_required", f"{tool} requires idempotency_key")
        if tool == "checkpoint_task":
            allowed = {
                "confirmed_decisions",
                "completed",
                "active",
                "blocked",
                "verification",
                "next_steps",
                "gaps",
                "state",
                "last_semantic_cursor",
            }
            checkpoint = arguments["checkpoint"]
            unknown_checkpoint = sorted(set(checkpoint) - allowed)
            if unknown_checkpoint:
                raise HerdrAdapterError(
                    "invalid_parameters",
                    "unsupported checkpoint field(s): " + ",".join(unknown_checkpoint),
                )
            for name in allowed - {"verification", "state", "last_semantic_cursor"}:
                if name in checkpoint and (
                    not isinstance(checkpoint[name], list)
                    or any(not isinstance(item, Mapping) for item in checkpoint[name])
                ):
                    raise HerdrAdapterError("invalid_parameters", f"checkpoint {name} must be an array of objects")
            if "verification" in checkpoint and not isinstance(checkpoint["verification"], Mapping):
                raise HerdrAdapterError("invalid_parameters", "checkpoint verification must be an object")
            if "state" in checkpoint and checkpoint["state"] not in {
                "planned", "active", "blocked", "paused", "completed", "archived", "conflict",
            }:
                raise HerdrAdapterError("invalid_parameters", "unsupported checkpoint state")
            if "last_semantic_cursor" in checkpoint and (
                type(checkpoint["last_semantic_cursor"]) is not int
                or checkpoint["last_semantic_cursor"] < 0
            ):
                raise HerdrAdapterError("invalid_parameters", "checkpoint last_semantic_cursor must be non-negative")
        if tool == "spawn_agent":
            if "pane_id" not in arguments and not getattr(self.transport, "allocates_panes", False):
                raise HerdrAdapterError("invalid_parameters", "spawn_agent requires pane_id")
            if "timeout_ms" in arguments and not 3000 < arguments["timeout_ms"] <= 300000:
                raise HerdrAdapterError("invalid_parameters", "spawn timeout_ms must be between 3001 and 300000")
        if tool == "get_agent_result":
            if "format" in arguments and arguments["format"] not in READ_FORMATS:
                raise HerdrAdapterError("invalid_parameters", "format must be text or ansi")
            if "source" in arguments and arguments["source"] not in READ_SOURCES:
                raise HerdrAdapterError("invalid_parameters", "source is not a supported Herdr read source")

    def _existing_idempotency(self, request: _Request) -> dict[str, Any] | None:
        if request.idempotency_key is None:
            return None
        storage_key = self._storage_key(request.tool, request.idempotency_key)
        pending_key = self._pending_storage_key(request.tool, request.idempotency_key)
        final_event: MemoryEvent | None = None
        final_marker: Mapping[str, Any] | None = None
        pending_event: MemoryEvent | None = None
        pending_marker: Mapping[str, Any] | None = None
        for event in self.adapter.store.read_events(request.scope):
            payload = event.payload if isinstance(event.payload, Mapping) else {}
            marker = payload.get("_herdr")
            if isinstance(marker, Mapping) and marker.get("storage_key") == storage_key:
                if marker.get("request_digest") != request.request_digest:
                    raise HerdrAdapterError(
                        "idempotency_conflict",
                        "idempotency key was already used for different input",
                        scope=request.scope,
                        evidence={"event_id": event.event_id},
                    )
                final_event = event
                final_marker = marker
                continue
            pending = payload.get("_herdr_pending")
            if isinstance(pending, Mapping) and pending.get("storage_key") == pending_key:
                if pending.get("request_digest") != request.request_digest:
                    raise HerdrAdapterError(
                        "idempotency_conflict",
                        "idempotency key has a pending reservation for different input",
                        scope=request.scope,
                        evidence={"event_id": event.event_id},
                    )
                pending_event = event
                pending_marker = pending
        if final_event is not None and final_marker is not None:
            response = final_marker.get("response")
            if not isinstance(response, Mapping):
                raise HerdrAdapterError(
                    "recovery_required",
                    "idempotency evidence has no bounded response",
                    scope=request.scope,
                    evidence={"event_id": final_event.event_id},
                )
            stored_error = response.get("error")
            if response.get("ok") is False and isinstance(stored_error, Mapping):
                code = stored_error.get("code")
                message = stored_error.get("message")
                if isinstance(code, str) and isinstance(message, str):
                    evidence = stored_error.get("evidence")
                    runtime_notice = self._replayed_runtime_notice(stored_error.get("runtime_notice"))
                    raise HerdrAdapterError(
                        code,
                        message,
                        retryable=bool(stored_error.get("retryable", False)),
                        scope=request.scope,
                        evidence=evidence if isinstance(evidence, Mapping) else {"event_id": final_event.event_id},
                        runtime_notice=runtime_notice if isinstance(runtime_notice, Mapping) else None,
                    )
            replay = json.loads(_json(dict(response)))
            runtime_notice = self._replayed_runtime_notice(replay.get("runtime_notice"))
            if runtime_notice is not None:
                replay["runtime_notice"] = runtime_notice
            self._add_receipt_evidence(replay, final_event)
            return replay
        if pending_event is not None and pending_marker is not None:
            raise HerdrAdapterError(
                "recovery_required",
                "a durable Herdr mutation is pending without final outcome evidence; reconcile before retrying",
                scope=request.scope,
                evidence={
                    "event_id": pending_event.event_id,
                    "pending_storage_key": pending_marker.get("storage_key"),
                    "request_digest": pending_marker.get("request_digest"),
                },
            )
        return None

    @staticmethod
    def _replayed_runtime_notice(value: Any) -> dict[str, Any] | None:
        if not isinstance(value, Mapping):
            return None
        notice = dict(value)
        notice["emitted"] = False
        notice["reason"] = "duplicate-replay"
        return notice

    @staticmethod
    def _storage_key(tool: str, key: str) -> str:
        return f"herdr:{tool}:{key}"

    @staticmethod
    def _pending_storage_key(tool: str, key: str) -> str:
        return f"herdr:pending:{tool}:{key}"

    @staticmethod
    def _uncertain_storage_key(tool: str, key: str, correlation_id: str) -> str:
        return f"herdr:uncertain:{tool}:{key or correlation_id}:{correlation_id}"

    def _reserve_pending(self, request: _Request) -> None:
        if request.idempotency_key is None:
            return
        storage_key = self._pending_storage_key(request.tool, request.idempotency_key)
        source_adapter = str(getattr(self.transport, "adapter_id", "herdr")) if self.transport else "trellis-local"
        source_version = str(getattr(self.transport, "adapter_version", HERDR_ADAPTER_VERSION)) if self.transport else HERDR_ADAPTER_VERSION
        source_ref = SourceRef(
            adapter_id=source_adapter,
            adapter_version=source_version,
            host_version=str(getattr(self.transport, "host_version", "")) or None,
            mode=self.support_mode,
            event_name="herdr.pending",
        )
        marker = {
            "storage_key": storage_key,
            "request_digest": request.request_digest,
            "tool": request.tool,
            "correlation_id": request.correlation_id,
        }
        payload = {
            "authority": "observation",
            "status": "pending",
            "_herdr_pending": marker,
            "source": source_ref.to_record(),
        }
        try:
            self.adapter.capture_receipt(
                source="manual",
                kind="herdr_pending",
                payload=payload,
                idempotency_key=storage_key,
                source_ref=source_ref,
                correlation={
                    "correlation_id": request.correlation_id,
                    "idempotency_key": request.idempotency_key,
                    "request_digest": request.request_digest,
                },
            )
        except (StoreError, ValueError, TypeError) as error:
            raise HerdrAdapterError(
                "pending_reservation_failed",
                "could not durably reserve the Herdr mutation before dispatch",
                scope=request.scope,
                evidence={"storage_key": storage_key, "error": str(error)},
            ) from error

    def _call_local(self, request: _Request) -> dict[str, Any]:
        if request.tool == "checkpoint_task":
            fields = dict(request.arguments["checkpoint"])
            for name in ("confirmed_decisions", "completed", "active", "blocked", "next_steps", "gaps"):
                if name in fields:
                    fields[name] = tuple(fields[name])
            try:
                checkpoint = self.adapter.sync_checkpoint(**fields)
            except (StoreError, ValueError, TypeError) as error:
                raise HerdrAdapterError("local_checkpoint_failed", str(error), scope=request.scope) from error
            observation = {"checkpoint": checkpoint.to_record(), "status": "persisted"}
            return self._persist_response(request, "checkpoint", observation, None, "local.checkpoint")
        if request.tool == "record_agent_memory":
            memory_kind = request.arguments.get("kind", "agent_memory")
            try:
                return self._persist_response(
                    request,
                    "memory",
                    {
                        "status": "persisted",
                        "kind": memory_kind,
                        "promotion": "not_granted",
                        "memory": _bounded(request.arguments["memory"]),
                    },
                    None,
                    "local.record_agent_memory",
                )
            except (StoreError, ValueError, TypeError) as error:
                raise HerdrAdapterError("local_memory_failed", str(error), scope=request.scope) from error
        if request.tool == "resume_task":
            try:
                view = self.adapter.recovery_view(
                    recent_limit=request.arguments.get("recent_limit", 12),
                )
                rendered = view.render(max_chars=request.arguments.get("max_chars", 6000))
            except (StoreError, ValueError, TypeError) as error:
                raise HerdrAdapterError("local_recovery_failed", str(error), scope=request.scope) from error
            gaps = list(view.gaps)
            events = self.adapter.store.read_events(request.scope)
            resolved_pending: dict[str, str] = {}
            for event in events:
                payload = event.payload if isinstance(event.payload, Mapping) else {}
                final = payload.get("_herdr")
                if not isinstance(final, Mapping):
                    continue
                pending_key = final.get("pending_storage_key")
                if not isinstance(pending_key, str):
                    storage_key = final.get("storage_key")
                    tool = final.get("tool")
                    if (
                        isinstance(storage_key, str)
                        and isinstance(tool, str)
                        and storage_key.startswith(f"herdr:{tool}:")
                    ):
                        pending_key = f"herdr:pending:{tool}:{storage_key[len(f'herdr:{tool}:'):]}"
                digest = final.get("request_digest")
                if isinstance(pending_key, str) and isinstance(digest, str):
                    resolved_pending[pending_key] = digest
            for event in events:
                payload = event.payload if isinstance(event.payload, Mapping) else {}
                pending = payload.get("_herdr_pending")
                if isinstance(pending, Mapping):
                    tool = pending.get("tool", "unknown")
                    key = pending.get("storage_key", event.event_id)
                    if (
                        isinstance(key, str)
                        and key in resolved_pending
                        and pending.get("request_digest") == resolved_pending[key]
                    ):
                        continue
                    gap = f"herdr_pending_mutation:{tool}:{key}"
                    if gap not in gaps:
                        gaps.append(gap)
                if payload.get("transport_outcome") == "unknown":
                    observation = payload.get("observation")
                    error_code = (
                        observation.get("error_code")
                        if isinstance(observation, Mapping)
                        else payload.get("error_code", "unknown")
                    )
                    gap = f"herdr_unknown:{error_code}"
                    if gap not in gaps:
                        gaps.append(gap)
            warnings = ["resume is local recovery evidence; no Herdr status was inferred"]
            if self.transport is None:
                gaps.append("herdr_transport_unavailable")
                warnings.append("Herdr transport is disabled; reconcile orchestration gaps locally")
            return {
                "ok": True,
                "tool": request.tool,
                "scope": request.scope.as_dict(),
                "binding": request.binding_status,
                "observation": {
                    "status": "recovery_view",
                    "rendered": rendered,
                    "gaps": gaps,
                    "persisted_cursor": view.persisted_cursor,
                    "reconciliation_action": (
                        "reconcile pending and unknown Herdr evidence before retrying; "
                        "use local checkpoint and memory tools while unresolved"
                    ),
                },
                "source": {
                    "adapter_id": "trellis-local",
                    "adapter_version": HERDR_ADAPTER_VERSION,
                    "event_name": "local.resume_task",
                },
                "evidence": {"correlation_id": request.correlation_id},
                "verification": self._verification_state(request.scope),
                "acceptance": "not_granted",
                "warnings": warnings,
            }
        raise HerdrAdapterError("unknown_tool", request.tool)

    def _call_herdr(self, request: _Request) -> dict[str, Any]:
        method = self._method_for_tool(request.tool)
        if self.transport is None:
            response = self._persist_unknown(
                request,
                method,
                "transport_unavailable",
                "Herdr transport is disabled; use local Trellis tools instead",
                retryable=True,
            )
            raise HerdrAdapterError(
                "transport_unavailable",
                "Herdr transport is disabled; use local Trellis tools instead",
                retryable=True,
                scope=request.scope,
                evidence=response.get("evidence") if isinstance(response, Mapping) else None,
                runtime_notice=response.get("runtime_notice") if isinstance(response, Mapping) and isinstance(response.get("runtime_notice"), Mapping) else None,
            )
        params = self._native_params(request)
        try:
            response = self.transport.request(
                method,
                params,
                request_id=request.correlation_id,
                timeout_ms=request.arguments.get("timeout_ms"),
            )
        except TransportError as error:
            uncertain = bool(getattr(error, "uncertain", False))
            details = getattr(error, "details", {})
            persisted = self._persist_unknown(
                request,
                method,
                str(getattr(error, "code", "transport_failure")),
                str(error),
                details,
                finalize=not uncertain,
                retryable=bool(getattr(error, "retryable", False)),
            )
            raise HerdrAdapterError(
                str(getattr(error, "code", "transport_failure")),
                str(error),
                retryable=bool(getattr(error, "retryable", False)),
                scope=request.scope,
                evidence=persisted.get("evidence") if isinstance(persisted, Mapping) else None,
                runtime_notice=persisted.get("runtime_notice") if isinstance(persisted, Mapping) and isinstance(persisted.get("runtime_notice"), Mapping) else None,
            ) from error
        except Exception as error:
            code = str(getattr(error, "code", "transport_failure"))
            retryable = bool(getattr(error, "retryable", False))
            details = getattr(error, "details", {})
            persisted = self._persist_unknown(
                request,
                method,
                code,
                str(error),
                details,
                finalize=not (request.tool in MUTATING_TOOLS),
                retryable=retryable,
            )
            raise HerdrAdapterError(
                code,
                str(error),
                retryable=retryable,
                scope=request.scope,
                evidence=persisted.get("evidence") if isinstance(persisted, Mapping) else None,
                runtime_notice=persisted.get("runtime_notice") if isinstance(persisted, Mapping) and isinstance(persisted.get("runtime_notice"), Mapping) else None,
            ) from error
        try:
            observation = self._normalize_transport_response(request, response)
        except HerdrAdapterError as error:
            persisted = self._persist_unknown(
                request,
                method,
                error.code,
                error.message,
                error.evidence,
                finalize=request.tool not in MUTATING_TOOLS,
                retryable=error.retryable,
            )
            raise HerdrAdapterError(
                error.code,
                error.message,
                retryable=error.retryable,
                scope=request.scope,
                evidence=persisted.get("evidence") if isinstance(persisted, Mapping) else error.evidence,
                runtime_notice=persisted.get("runtime_notice") if isinstance(persisted, Mapping) and isinstance(persisted.get("runtime_notice"), Mapping) else None,
            ) from error
        kind = {
            "spawn_agent": "lifecycle",
            "send_to_agent": "message",
            "list_active_agents": "status",
            "get_agent_status": "status",
            "get_agent_result": "result",
        }[request.tool]
        return self._persist_response(request, kind, observation, observation, method)

    @staticmethod
    def _method_for_tool(tool: str) -> str:
        return {
            "spawn_agent": "agent.start",
            "list_active_agents": "agent.list",
            "send_to_agent": "agent.prompt",
            "get_agent_status": "agent.get",
            "get_agent_result": "agent.read",
        }[tool]

    def _native_params(self, request: _Request) -> dict[str, Any]:
        args = request.arguments
        if request.tool == "spawn_agent":
            return {
                key: args[key]
                for key in ("name", "kind", "pane_id", "args", "timeout_ms")
                if key in args
            }
        if request.tool == "list_active_agents":
            return {}
        if request.tool == "send_to_agent":
            return {
                key: args[key]
                for key in ("target", "text", "wait")
                if key in args
            }
        if request.tool == "get_agent_status":
            return {"target": args["target"]}
        return {
            key: args[key]
            for key in ("target", "source", "format", "lines", "strip_ansi")
            if key in args
        }

    def _normalize_transport_response(self, request: _Request, response: Any) -> dict[str, Any]:
        if not isinstance(response, Mapping):
            raise HerdrAdapterError("malformed_transport_response", "transport response must be an object")
        if request.tool == "list_active_agents":
            agents = response.get("agents")
            if not isinstance(agents, list) or any(not isinstance(item, Mapping) for item in agents):
                raise HerdrAdapterError(
                    "malformed_transport_response",
                    "Herdr agent_list response must contain an agents array",
                    scope=request.scope,
                )
            allowed = self._authorized_targets(request.scope)
            children = self._owned_children(request.scope)

            def visible_agent(item: Mapping[str, Any]) -> bool:
                identities = [
                    item[field] for field in ("agent_id", "pane_id")
                    if isinstance(item.get(field), str) and item[field]
                ]
                if not any(identity in allowed for identity in identities):
                    return False
                if getattr(self.transport, "allocates_panes", False):
                    return any(
                        all(identity in owned for identity in identities)
                        for owned in children.values()
                    )
                return True

            visible = [
                item for item in agents if visible_agent(item)
            ]
            response = {
                "type": response.get("type"),
                "status": response.get("status", "unknown"),
                "agents": visible,
                "filtered_unbound_agents": len(agents) - len(visible),
            }
        bounded = _bounded(response)
        if not isinstance(bounded, dict):
            raise HerdrAdapterError("malformed_transport_response", "transport response must be an object")
        expected_type = {
            "spawn_agent": "agent_started",
            "list_active_agents": "agent_list",
            "send_to_agent": "agent_prompted",
            "get_agent_status": "agent_info",
            "get_agent_result": "pane_read",
        }[request.tool]
        response_type = bounded.get("type")
        if response_type != expected_type:
            raise HerdrAdapterError(
                "malformed_transport_response",
                f"expected Herdr response type {expected_type}",
                scope=request.scope,
                evidence={"response_type": response_type, "expected_type": expected_type},
            )
        status_values: list[Any] = []
        if "status" in bounded:
            status_values.append(bounded["status"])
        agent = bounded.get("agent")
        if isinstance(agent, Mapping):
            for name in ("agent_status", "status"):
                if name in agent:
                    status_values.append(agent[name])
                    break
        status = next((value for value in status_values if value is not None), "unknown")
        if status not in AGENT_STATUSES:
            raise HerdrAdapterError(
                "malformed_transport_response",
                "Herdr response contains an unsupported agent status",
                scope=request.scope,
                evidence={"status": status},
            )
        if any(value is not None and value != status for value in status_values):
            raise HerdrAdapterError(
                "malformed_transport_response",
                "Herdr response contains conflicting agent statuses",
                scope=request.scope,
                evidence={"statuses": status_values},
            )
        bounded["status"] = status
        self._validate_response_binding(request, bounded)
        return bounded

    def _validate_response_binding(self, request: _Request, response: dict[str, Any]) -> None:
        bound_target = self._bound_target(request.scope)

        def identifiers(value: Any) -> set[str]:
            if not isinstance(value, Mapping):
                return set()
            return {
                str(value[name])
                for name in ("agent_id", "agent", "pane_id", "name", "target")
                if isinstance(value.get(name), str) and value.get(name)
            }

        if request.tool == "spawn_agent":
            agent = response.get("agent")
            found = identifiers(agent)
            pane_id = agent.get("pane_id") if isinstance(agent, Mapping) else None
            creates_terminal = bool(getattr(self.transport, "allocates_panes", False))
            if (
                not found
                or not isinstance(pane_id, str)
                or not pane_id
                or (not creates_terminal and pane_id != request.arguments.get("pane_id"))
            ):
                raise HerdrAdapterError(
                    "scope_forbidden",
                    "Herdr spawn response does not match the requested pane binding",
                    scope=request.scope,
                    evidence={"requested_pane_id": request.arguments.get("pane_id"), "returned": sorted(found)},
                )
            return
        if request.tool == "list_active_agents":
            raw_agents = response.get("agents")
            if not isinstance(raw_agents, list) or any(not isinstance(item, Mapping) for item in raw_agents):
                raise HerdrAdapterError(
                    "malformed_transport_response",
                    "Herdr agent_list response must contain an agents array",
                    scope=request.scope,
                )
            allowed = self._authorized_targets(request.scope)
            response["agents"] = [
                item for item in raw_agents
                if any(
                    isinstance(item.get(field), str) and item[field] in allowed
                    for field in ("agent_id", "pane_id")
                )
            ]
            response["filtered_unbound_agents"] = response.get("filtered_unbound_agents", 0) + len(raw_agents) - len(response["agents"])
            return
        if request.tool == "get_agent_result":
            candidate = response.get("read")
        else:
            candidate = response.get("agent")
        found = identifiers(candidate)
        requested = request.arguments.get("target")
        children = self._owned_children(request.scope)
        child_identities = next(
            (identities for identities in children.values() if requested in identities),
            None,
        )
        if child_identities is not None:
            if (
                not isinstance(candidate, Mapping)
                or not any(
                    isinstance(candidate.get(field), str) and candidate[field] in child_identities
                    for field in ("agent_id", "pane_id")
                )
                or any(
                    isinstance(candidate.get(field), str) and candidate[field] not in child_identities
                    for field in ("agent_id", "pane_id")
                )
            ):
                raise HerdrAdapterError(
                    "scope_forbidden",
                    "Herdr response is outside the receipt-owned child binding",
                    scope=request.scope,
                )
            return
        known_panes: set[str] = set()
        if request.tool == "get_agent_result":
            for event in self.adapter.store.read_events(request.scope):
                payload = event.payload if isinstance(event.payload, Mapping) else {}
                if event.kind != "herdr_lifecycle":
                    continue
                lifecycle = payload.get("observation")
                agent = lifecycle.get("agent") if isinstance(lifecycle, Mapping) else None
                pane_id = agent.get("pane_id") if isinstance(agent, Mapping) else None
                if isinstance(pane_id, str) and pane_id:
                    known_panes.add(pane_id)
        candidate_pane = candidate.get("pane_id") if isinstance(candidate, Mapping) else None
        if (
            request.tool == "get_agent_result"
            and isinstance(candidate_pane, str)
            and candidate_pane not in known_panes
            and requested in {bound_target, request.scope.agent_id}
        ):
            raise HerdrAdapterError(
                "scope_forbidden",
                "Herdr result pane is outside the authorized lifecycle binding",
                scope=request.scope,
                evidence={
                    "target": requested,
                    "returned_pane_id": candidate_pane,
                    "known_panes": sorted(known_panes),
                    "binding_required": "herdr_lifecycle",
                },
            )
        if not found:
            raise HerdrAdapterError(
                "target_not_found",
                "Herdr response did not identify the requested agent or pane",
                scope=request.scope,
                evidence={"target": requested},
            )
        requested_matches = isinstance(requested, str) and requested in found
        if (
            not requested_matches
            and request.tool == "get_agent_result"
            and isinstance(candidate, Mapping)
            and isinstance(candidate.get("pane_id"), str)
            and requested in {bound_target, request.scope.agent_id}
        ):
            requested_matches = True
        if not requested_matches:
            raise HerdrAdapterError(
                "scope_forbidden" if bound_target is not None and not found.intersection({bound_target, request.scope.agent_id}) else "target_not_found",
                "Herdr response target does not match the requested binding",
                scope=request.scope,
                evidence={"target": requested, "returned": sorted(found), "bound_target": bound_target},
            )
        if (
            bound_target is not None
            and not found.intersection({bound_target, request.scope.agent_id})
            and not (
                request.tool == "get_agent_result"
                and isinstance(candidate, Mapping)
                and isinstance(candidate.get("pane_id"), str)
                and requested in {bound_target, request.scope.agent_id}
            )
        ):
            raise HerdrAdapterError(
                "scope_forbidden",
                "Herdr response target is outside the authorized agent binding",
                scope=request.scope,
                evidence={"bound_target": bound_target, "returned": sorted(found)},
            )

    def _persist_unknown(
        self,
        request: _Request,
        method: str,
        code: str,
        message: str,
        details: Mapping[str, Any] | None = None,
        *,
        finalize: bool = True,
        retryable: bool = False,
    ) -> dict[str, Any]:
        observation = {
            "status": "unknown",
            "error_code": code,
            "message": _bounded(message, max_chars=512),
            "recovery": "reconcile the Herdr gap before retrying the mutation",
        }
        return self._persist_response(
            request,
            self._kind_for_tool(request.tool),
            observation,
            details,
            method,
            marker=finalize,
            error_record={
                "code": code,
                "message": _bounded(message, max_chars=512),
                "retryable": retryable,
                "evidence": _bounded(details or {}),
            },
            persist_key=(
                None
                if finalize
                else self._uncertain_storage_key(
                    request.tool,
                    request.idempotency_key or "",
                    request.correlation_id,
                )
            ),
        )

    def _kind_for_tool(self, tool: str) -> str:
        return {
            "spawn_agent": "lifecycle",
            "send_to_agent": "message",
            "list_active_agents": "status",
            "get_agent_status": "status",
            "get_agent_result": "result",
            "checkpoint_task": "checkpoint",
            "record_agent_memory": "memory",
            "resume_task": "recovery",
        }.get(tool, "observation")

    def _persist_response(
        self,
        request: _Request,
        kind: str,
        observation: Mapping[str, Any],
        raw_response: Any,
        method: str,
        *,
        existing_receipt: Any = None,
        persist: bool = True,
        marker: bool = True,
        persist_key: str | None = None,
        error_record: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        bounded_observation = _bounded(observation)
        raw_ref, raw_digest = self._write_evidence(
            {
                "tool": request.tool,
                "method": method,
                "scope": request.scope.as_dict(),
                "request": _bounded(request.arguments),
                "response": _bounded(raw_response) if raw_response is not None else bounded_observation,
            }
        )
        local_source = request.tool in LOCAL_TOOLS
        source_adapter = (
            "trellis-local"
            if local_source
            else str(getattr(self.transport, "adapter_id", "herdr")) if self.transport else "trellis-local"
        )
        source_version = (
            HERDR_ADAPTER_VERSION
            if local_source or self.transport is None
            else str(getattr(self.transport, "adapter_version", HERDR_ADAPTER_VERSION))
        )
        schema_digest = (
            HERDR_SCHEMA_DIGEST
            if local_source or self.transport is None
            else str(getattr(self.transport, "schema_digest", HERDR_SCHEMA_DIGEST))
        )
        source_ref = SourceRef(
            adapter_id=source_adapter,
            adapter_version=source_version,
            host_version=None if local_source else str(getattr(self.transport, "host_version", "")) or None,
            mode="local" if local_source else self.support_mode,
            event_name=method,
            raw_ref=raw_ref,
            raw_digest=raw_digest,
        )
        verification = self._verification_state(request.scope)
        response: dict[str, Any] = {
            "ok": error_record is None,
            "tool": request.tool,
            "scope": request.scope.as_dict(),
            "binding": request.binding_status,
            "observation": bounded_observation,
            "source": {**source_ref.to_record(), "schema_digest": schema_digest},
            "evidence": {
                "raw_ref": raw_ref,
                "raw_digest": raw_digest,
                "correlation_id": request.correlation_id,
                "idempotency_key": request.idempotency_key,
            },
            "verification": verification,
            "acceptance": "not_granted",
            "warnings": [
                "Herdr lifecycle status is an observation only",
                "task acceptance, user approval, and memory promotion are unchanged",
            ],
        }
        runtime_notice = self._runtime_notice(
            request,
            observation=bounded_observation,
            error_record=error_record,
        )
        if runtime_notice is not None:
            response["runtime_notice"] = runtime_notice
            response["evidence"]["runtime_notice"] = runtime_notice
        if error_record is not None:
            bounded_error = dict(error_record)
            if runtime_notice is not None:
                bounded_error["runtime_notice"] = runtime_notice
            response["error"] = _bounded(bounded_error)
        if request.binding_status == "unassigned":
            response["warnings"].append("scope contains an unassigned task, agent, or run binding")
        marker_record = {
            "storage_key": self._storage_key(request.tool, request.idempotency_key or request.correlation_id),
            "request_digest": request.request_digest,
            "tool": request.tool,
            "method": method,
            "response": response,
            "raw_ref": raw_ref,
            "raw_digest": raw_digest,
            "schema_digest": schema_digest,
        }
        if marker and request.tool in MUTATING_TOOLS and request.idempotency_key is not None:
            marker_record["pending_storage_key"] = self._pending_storage_key(
                request.tool,
                request.idempotency_key,
            )
        payload = {
            "authority": "observation",
            "observation": bounded_observation,
            "source": source_ref.to_record(),
            "schema_digest": schema_digest,
            "transport_outcome": "unknown" if bounded_observation.get("status") == "unknown" else "success",
        }
        if runtime_notice is not None:
            payload["runtime_notice"] = runtime_notice
        if marker:
            payload["_herdr"] = marker_record
        else:
            payload["_herdr_outcome"] = {
                "request_digest": request.request_digest,
                "tool": request.tool,
                "method": method,
                "status": "uncertain",
            }
        if persist:
            try:
                receipt = self.adapter.capture_receipt(
                    source="manual",
                    kind=f"herdr_{kind}",
                    payload=payload,
                    idempotency_key=(
                        persist_key
                        or self._storage_key(request.tool, request.idempotency_key or request.correlation_id)
                    ),
                    source_ref=source_ref,
                    correlation={
                        "correlation_id": request.correlation_id,
                        "idempotency_key": request.idempotency_key,
                        "request_digest": request.request_digest,
                    },
                )
            except (StoreError, ValueError, TypeError) as error:
                raise HerdrAdapterError("evidence_persist_failed", str(error), scope=request.scope) from error
        else:
            receipt = existing_receipt
        if receipt is not None:
            self._add_receipt_evidence(response, receipt.event)
        return response

    def _runtime_notice(
        self,
        request: _Request,
        *,
        observation: Mapping[str, Any],
        error_record: Mapping[str, Any] | None,
    ) -> dict[str, Any] | None:
        if request.tool != "spawn_agent" and error_record is None:
            return None
        child = observation.get("agent") if isinstance(observation, Mapping) else None
        child_id = None
        if isinstance(child, Mapping):
            for key in ("agent_id", "name", "pane_id"):
                if isinstance(child.get(key), str) and child[key].strip():
                    child_id = child[key]
                    break
        child_id = child_id or request.arguments.get("pane_id") or request.scope.agent_id
        if self.transport is None:
            mcp, backend = "unbound", "unavailable"
        else:
            mode = self.support_mode
            if mode.startswith("fake"):
                mcp, backend = "configured-unverified", "fake"
            elif mode == "native-experimental":
                mcp, backend = "configured-unverified", "native-experimental"
            elif mode == "herdr-core":
                mcp = "operation-observed" if error_record is None else "failed"
                backend = "herdr-core"
            else:
                mcp, backend = "configured-unverified", "unavailable"
        notice = observe_notice(
            self.project_root,
            NoticeStatus(
                child_id,
                origin="herdr",
                mcp=mcp,
                backend=backend,
                binding="missing",
            ),
            project_id=request.scope.project_id,
            worktree_id=request.scope.worktree_id,
            session_id=request.scope.session_id,
            run_id=request.scope.run_id,
            occurrence_id=request.correlation_id,
        )
        result = {
            "text": notice.notice,
            "emitted": notice.emitted,
            "reason": notice.reason,
            "dedupe_quality": notice.dedupe_quality,
        }
        if self.support_mode == "herdr-core":
            result["owner_binding"] = request.binding_status
            result["child_session_binding"] = "not_observed"
            result["explanation"] = "The parent owns this child through its lifecycle receipt; the child's own Codex task binding is separate."
        return result

    @staticmethod
    def _add_receipt_evidence(response: dict[str, Any], event: MemoryEvent) -> None:
        evidence = response.setdefault("evidence", {})
        if not isinstance(evidence, dict):
            evidence = {}
            response["evidence"] = evidence
        evidence["event_id"] = event.event_id
        evidence["cursor"] = event.store_sequence
        evidence["durable"] = True
        observation = response.get("observation")
        if isinstance(observation, dict) and response.get("tool") == "record_agent_memory":
            observation.setdefault("memory_event_id", event.event_id)

    def _write_evidence(self, value: Mapping[str, Any]) -> tuple[str, str]:
        encoded = _json(value).encode("utf-8")
        digest = hashlib.sha256(encoded).hexdigest()
        if len(encoded) > self.max_evidence_bytes:
            original_digest = digest
            compact = {
                "truncated": True,
                "digest": original_digest,
                "original_bytes": len(encoded),
                "preview": "",
            }
            preview = _json(value)
            compact["preview"] = preview
            encoded = _json(compact).encode("utf-8")
            while len(encoded) > self.max_evidence_bytes and compact["preview"]:
                excess = len(encoded) - self.max_evidence_bytes
                current = compact["preview"]
                compact["preview"] = current[: max(0, len(current) - max(excess, 1))]
                encoded = _json(compact).encode("utf-8")
            digest = hashlib.sha256(encoded).hexdigest()
        target = self.evidence_dir / f"{digest}.json"
        temporary = target.with_suffix(".tmp")
        try:
            if not target.exists():
                temporary.write_bytes(encoded)
                temporary.replace(target)
        except OSError as error:
            raise HerdrAdapterError("evidence_write_failed", "could not write bounded evidence") from error
        return target.name, digest

    def _verification_state(self, scope: EventScope) -> str:
        checkpoint = self.adapter.store.load_checkpoint(scope)
        if checkpoint is None:
            return "unknown"
        value = checkpoint.verification
        if not isinstance(value, Mapping):
            return "unknown"
        for key in ("result", "status"):
            state = value.get(key)
            if state in {"passed", "failed", "unknown"}:
                return str(state)
        return "unknown"


class _UnboundFacade:
    """Protocol-only project registration before a six-field binding exists."""

    def list_tools(self) -> dict[str, Any]:
        return {"tools": tool_definitions()}

    def call(self, tool: str, arguments: Mapping[str, Any] | None = None) -> dict[str, Any]:
        del arguments
        return {
            "ok": False,
            "tool": tool,
            "scope": {field: "__unassigned__" for field in SCOPE_FIELDS},
            "binding": "missing",
            "observation": {"status": "unbound"},
            "error": {
                "code": "missing_binding",
                "message": "bind project, worktree, task, session, agent, and run before calling Herdr tools",
                "retryable": False,
                "required_fields": list(SCOPE_FIELDS),
            },
            "verification": "unknown",
            "acceptance": "not_granted",
            "warnings": ["Herdr is registered for discovery but has no authorized six-field binding"],
        }

    def call_with_context(
        self,
        tool: str,
        arguments: Mapping[str, Any] | None,
        metadata: Any,
    ) -> dict[str, Any]:
        del metadata
        return self.call(tool, arguments)


class _FacadeProtocol(Protocol):
    def list_tools(self) -> dict[str, Any]:
        ...

    def call(self, tool: str, arguments: Mapping[str, Any] | None = None) -> dict[str, Any]:
        ...

    def call_with_context(
        self,
        tool: str,
        arguments: Mapping[str, Any] | None,
        metadata: Any,
    ) -> dict[str, Any]:
        ...


class McpStdioServer:
    """One fixed JSON-RPC/MCP handshake over newline-delimited stdio."""

    def __init__(self, facade: _FacadeProtocol) -> None:
        self.facade = facade
        self.initialized = False

    @staticmethod
    def _valid_request_id(value: Any) -> bool:
        return value is None or (
            isinstance(value, (str, int, float)) and not isinstance(value, bool)
        )

    @staticmethod
    def _error(request_id: Any, code: int, message: str, data: Mapping[str, Any] | None = None) -> dict[str, Any]:
        error: dict[str, Any] = {"code": code, "message": message}
        if data:
            error["data"] = _bounded(data, max_chars=2048)
        return {"jsonrpc": "2.0", "id": request_id, "error": error}

    @staticmethod
    def _visible_notice_text(value: Any) -> str | None:
        if not isinstance(value, Mapping) or value.get("emitted") is not True:
            return None
        notice_text = value.get("text")
        if not isinstance(notice_text, str) or not notice_text.strip():
            return None
        return notice_text.strip()

    @classmethod
    def _user_visible_text(cls, result: Mapping[str, Any]) -> str:
        notice_text = cls._visible_notice_text(result.get("runtime_notice"))
        serialized = _json(result)
        if notice_text is not None:
            return f"{notice_text}\n{serialized}"
        return serialized

    def handle(self, request: Any) -> dict[str, Any] | None:
        if not isinstance(request, Mapping):
            return self._error(None, -32600, "invalid_request", {"code": "invalid_request"})
        has_id = "id" in request
        request_id = request.get("id")
        if has_id and not self._valid_request_id(request_id):
            return self._error(None, -32600, "invalid_request", {"code": "invalid_request"})

        def finish(response: dict[str, Any]) -> dict[str, Any] | None:
            return response if has_id else None

        if request.get("jsonrpc") != "2.0":
            return finish(self._error(request_id, -32600, "invalid_request", {"code": "invalid_request"}))
        method = request.get("method")
        if not isinstance(method, str) or not method:
            return finish(self._error(request_id, -32600, "invalid_request", {"code": "invalid_request"}))
        if method == "initialize":
            params = request.get("params")
            if not isinstance(params, Mapping) or params.get("protocolVersion") != MCP_PROTOCOL_VERSION:
                return finish(
                    self._error(
                        request_id,
                        -32602,
                        "unsupported_protocol",
                        {"code": "unsupported_protocol", "supported": MCP_PROTOCOL_VERSION},
                    )
                )
            self.initialized = True
            return finish({
                "jsonrpc": "2.0",
                "id": request_id,
                "result": {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": MCP_SERVER_NAME, "version": HERDR_ADAPTER_VERSION},
                },
            })
        if method == "notifications/initialized":
            return None
        if not self.initialized:
            return finish(self._error(request_id, -32001, "not_initialized", {"code": "not_initialized"}))
        if method == "tools/list":
            return finish({"jsonrpc": "2.0", "id": request_id, "result": self.facade.list_tools()})
        if method == "tools/call":
            params = request.get("params")
            if not isinstance(params, Mapping) or not isinstance(params.get("name"), str):
                return finish(self._error(request_id, -32602, "invalid_parameters", {"code": "invalid_parameters"}))
            try:
                result = self.facade.call_with_context(
                    params["name"], params.get("arguments", {}), params.get("_meta"),
                )
            except HerdrAdapterError as error:
                record = error.to_record()
                notice_text = self._visible_notice_text(record.get("runtime_notice"))
                message = error.message
                if notice_text is not None:
                    record["content"] = [{"type": "text", "text": notice_text}]
                    message = f"{notice_text}\n{message}"
                return finish(self._error(request_id, -32010, message, record))
            return finish({
                "jsonrpc": "2.0",
                "id": request_id,
                "result": {
                    "content": [{"type": "text", "text": self._user_visible_text(result)}],
                    "structuredContent": result,
                    "isError": result.get("ok") is False,
                },
            })
        return finish(self._error(request_id, -32601, "method_not_found", {"code": "method_not_found"}))

    def run(self, stdin: IO[str] | None = None, stdout: IO[str] | None = None, stderr: IO[str] | None = None) -> int:
        input_stream = stdin or sys.stdin
        output_stream = stdout or sys.stdout
        error_stream = stderr or sys.stderr
        for line in input_stream:
            text = line.strip()
            if not text:
                continue
            try:
                request = json.loads(text)
            except (json.JSONDecodeError, TypeError, ValueError):
                response = self._error(None, -32700, "parse_error", {"code": "parse_error"})
            else:
                try:
                    response = self.handle(request)
                except Exception as error:  # protocol boundary must never print a traceback to stdout
                    print(f"agent-memory: MCP request failed: {type(error).__name__}", file=error_stream)
                    if isinstance(request, Mapping) and "id" in request:
                        request_id = request.get("id")
                        response = self._error(
                            request_id if self._valid_request_id(request_id) else None,
                            -32000,
                            "internal_error",
                            {"code": "internal_error"},
                        )
                    else:
                        response = None
            if response is not None:
                output_stream.write(_json(response) + "\n")
                output_stream.flush()
        return 0


def run_stdio(
    adapter: CodexTrellisAdapter | None,
    *,
    transport: HerdrTransport | None = None,
    evidence_dir: Path | str | None = None,
    stdin: IO[str] | None = None,
    stdout: IO[str] | None = None,
    stderr: IO[str] | None = None,
    project_root: Path | str | None = None,
    project_auto_transport: bool = True,
    project_socket: str | None = None,
    project_timeout: float = 5.0,
) -> int:
    if adapter is None:
        if project_root is None:
            return McpStdioServer(_UnboundFacade()).run(stdin=stdin, stdout=stdout, stderr=stderr)
        from .herdr_project import ProjectHerdrFacade

        return McpStdioServer(ProjectHerdrFacade(
            project_root,
            transport=transport,
            auto_transport=project_auto_transport,
            socket_path=project_socket,
            timeout=project_timeout,
            evidence_dir=evidence_dir,
        )).run(stdin=stdin, stdout=stdout, stderr=stderr)
    return McpStdioServer(
        HerdrFacade(
            adapter,
            transport=transport,
            evidence_dir=evidence_dir,
            project_root=project_root,
        )
    ).run(stdin=stdin, stdout=stdout, stderr=stderr)

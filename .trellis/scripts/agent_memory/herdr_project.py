"""Per-call project boundary for generated Codex MCP registrations."""

from __future__ import annotations

import os
import re
import shlex
from pathlib import Path
from typing import Any, Mapping

from .adapters import CodexTrellisAdapter
from .herdr_facade import _UnboundFacade, HerdrAdapterError, HerdrFacade, LOCAL_TOOLS, TOOL_NAMES, tool_definitions
from .herdr_transport import HerdrTransport, TransportError
from .runtime import HookSettings, read_document
from .store import EventScope, MemoryStore, StoreError


class ProjectHerdrFacade:
    """Resolve the trusted Codex thread metadata independently for every call."""

    def __init__(
        self,
        project_root: Path | str,
        *,
        transport: HerdrTransport | _UnboundFacade | None = None,
        auto_transport: bool = True,
        socket_path: str | None = None,
        timeout: float = 5.0,
        evidence_dir: Path | str | None = None,
        session_id: str | None = None,
    ) -> None:
        self.root = Path(project_root).resolve()
        self.session_id = session_id
        self.transport = transport
        self.auto_transport = auto_transport
        self.socket_path = socket_path
        self.timeout = timeout
        self.evidence_dir = evidence_dir

    def list_tools(self) -> dict[str, Any]:
        tools = tool_definitions()
        for tool in tools:
            schema = tool["inputSchema"]
            schema["required"] = [field for field in schema["required"] if field != "scope"]
            if tool["name"] == "spawn_agent":
                schema["required"] = [field for field in schema["required"] if field != "pane_id"]
                tool["description"] += " Current HC creates a fresh terminal; pane_id is not required."
            tool["description"] += " Scope defaults to the calling Codex thread's current Trellis task."
        tools.append({
            "name": "diagnose",
            "description": "Read-only project, caller, task and backend diagnostics. Does not create a store or launch terminals.",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        })
        return {"tools": tools}

    def _settings(self) -> HookSettings:
        settings = HookSettings.load(self.root)
        try:
            optional = read_document(self.root / ".trellis" / "optional-features.json")
        except (OSError, ValueError) as error:
            raise HerdrAdapterError("feature_disabled", "Herdr project consent is missing or invalid") from error
        herdr = optional.get("herdr_mcp")
        memory = optional.get("agent_memory")
        if (
            optional.get("schema_version") != 1
            or not settings.enabled
            or not isinstance(memory, dict)
            or memory.get("enabled") is not True
            or not isinstance(herdr, dict)
            or herdr.get("enabled") is not True
        ):
            raise HerdrAdapterError("feature_disabled", "Enable AgentMemory and Herdr MCP in this project's init options first")
        return settings

    def _binding(self) -> tuple[HookSettings, EventScope]:
        settings = self._settings()
        if not isinstance(self.session_id, str) or not self.session_id.strip() or self.session_id == "__unassigned__":
            raise HerdrAdapterError(
                "missing_binding",
                "Codex tools/call _meta.threadId is missing; use a Codex host that supplies per-call thread metadata",
            )
        task_dir, _source_scope = settings.task(self.session_id)
        if task_dir is None:
            raise HerdrAdapterError("missing_binding", "No Trellis task is bound to this exact calling Codex thread")
        task_id = read_document(task_dir / "task.json").get("id")
        if not isinstance(task_id, str) or not task_id.strip():
            raise StoreError("Trellis task ID is invalid")
        return settings, settings.scope(self.session_id, self.session_id, task_id)

    def _transport(self) -> HerdrTransport | _UnboundFacade | None:
        if self.transport is None and self.auto_transport:
            from .herdr_core_transport import HerdrCoreTransport

            self.transport = HerdrCoreTransport(
                socket_path=self._socket(),
                project_root=self.root,
                timeout=self.timeout,
            )
        return self.transport

    def _socket(self) -> str:
        explicit = self.socket_path or os.environ.get("HC_SOCKET") or os.environ.get("HC_TERMINAL_SOCKET")
        if explicit:
            return explicit
        session = os.environ.get("HC_SESSION", "default")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", session):
            raise TransportError("transport_unavailable", "HC_SESSION must be a safe session name")
        runtime = os.environ.get("XDG_RUNTIME_DIR")
        if not runtime:
            if not hasattr(os, "getuid"):
                raise TransportError("transport_unavailable", "Set an explicit HC socket on this platform")
            runtime = f"/run/user/{os.getuid()}"
        return str(Path(runtime) / "herdr-core" / f"{session}.sock")

    def _actions(self) -> list[str]:
        command = f"python3 {shlex.quote(str(self.root / '.trellis/scripts/task.py'))}"
        return [
            f"{command} list",
            f"{command} start <task-directory>",
            "If tools/call _meta.threadId is absent, reconnect from a supported Codex host; do not invent or pass a session ID in tool arguments.",
        ]

    def diagnose(self) -> dict[str, Any]:
        scope: EventScope | None = None
        settings: HookSettings | None = None
        binding: dict[str, Any]
        try:
            settings, scope = self._binding()
            binding = {"state": "confirmed", "scope": scope.as_dict()}
        except (HerdrAdapterError, OSError, StoreError, ValueError, TypeError) as error:
            binding = {
                "state": "missing",
                "code": getattr(error, "code", "invalid_configuration"),
                "message": str(error)[:1024],
                "next_actions": self._actions(),
            }
        backend: dict[str, Any] = {"state": "disabled"}
        if settings is not None or binding.get("code") not in {"feature_disabled", "invalid_configuration"}:
            try:
                transport = self._transport()
                if transport is not None:
                    probe = getattr(transport, "probe", None)
                    observed = probe() if callable(probe) else None
                    backend = {
                        str(key): value for key, value in observed.items()
                    } if isinstance(observed, Mapping) else {
                        "state": "configured-unverified", "mode": getattr(transport, "mode", "unknown"),
                    }
                    if backend.get("available") is True:
                        backend["state"] = "reachable"
            except (TransportError, OSError, ValueError, TypeError) as error:
                backend = {
                    "state": "unavailable", "code": getattr(error, "code", "transport_unavailable"),
                    "message": str(error)[:1024],
                }
        inherited = bool(os.environ.get("HC_TERMINAL_ID"))
        return {
            "ok": True,
            "tool": "diagnose",
            "project_root": str(self.root),
            "caller": {
                "state": "host-call-metadata" if self.session_id else "missing",
                "session_id": self.session_id,
                "boundary": "trusted Codex tools/call _meta.threadId; model arguments and inherited environment are not caller identity",
                "origin": "unverified",
                "inherited_hc_identity": "present-unverified" if inherited else "absent",
                "identity_warning": "HC environment variables can be inherited or stale and never authorize terminal access",
            },
            "binding": binding,
            "backend": backend,
            "tools": {
                name: "requires_binding" if scope is None else
                "local" if name in {"checkpoint_task", "record_agent_memory", "resume_task"} else
                "requires_backend_and_receipt_owned_target"
                for name in TOOL_NAMES
            },
            "verification": "unknown",
            "acceptance": "not_granted",
            "warnings": ["MCP connection and backend reachability do not prove Herdr launch origin or successful orchestration"],
        }

    def call_with_context(
        self,
        tool: str,
        arguments: Mapping[str, Any] | None,
        metadata: Any,
    ) -> dict[str, Any]:
        thread_id = metadata.get("threadId") if isinstance(metadata, Mapping) else None
        if not isinstance(thread_id, str) or not thread_id.strip() or len(thread_id) > 256:
            thread_id = None
        caller = ProjectHerdrFacade(
            self.root,
            transport=self.transport,
            auto_transport=self.auto_transport,
            socket_path=self.socket_path,
            timeout=self.timeout,
            evidence_dir=self.evidence_dir,
            session_id=thread_id,
        )
        result = caller.call(tool, arguments)
        self.transport = caller.transport
        return result

    def call(self, tool: str, arguments: Mapping[str, Any] | None = None) -> dict[str, Any]:
        if not isinstance(arguments, Mapping):
            raise HerdrAdapterError("invalid_parameters", "tool arguments must be an object")
        if tool == "diagnose":
            if arguments:
                raise HerdrAdapterError("invalid_parameters", "diagnose takes no arguments")
            return self.diagnose()
        if tool not in TOOL_NAMES:
            raise HerdrAdapterError("unknown_tool", f"unsupported tool: {tool}")
        try:
            settings, scope = self._binding()
        except HerdrAdapterError as error:
            error.evidence["next_actions"] = self._actions()
            raise
        except (OSError, StoreError, ValueError, TypeError) as error:
            raise HerdrAdapterError(
                "invalid_configuration", str(error)[:1024], evidence={"next_actions": self._actions()},
            ) from error
        normalized = dict(arguments)
        supplied = normalized.get("scope")
        if supplied is not None and supplied != scope.as_dict():
            raise HerdrAdapterError("scope_forbidden", "supplied scope differs from the exact calling thread's active task", scope=scope)
        normalized["scope"] = scope.as_dict()
        try:
            transport = self.transport if tool in LOCAL_TOOLS else self._transport()
            if isinstance(transport, _UnboundFacade):
                raise TransportError("transport_unavailable", "project transport does not implement the Herdr contract")
        except (TransportError, OSError, ValueError, TypeError) as error:
            raise HerdrAdapterError(
                getattr(error, "code", "transport_unavailable"), str(error)[:1024], scope=scope,
            ) from error
        facade = HerdrFacade(
            CodexTrellisAdapter(MemoryStore(settings.store), scope),
            transport=transport,
            evidence_dir=self.evidence_dir,
            project_root=self.root,
        )
        return facade.call(tool, normalized)

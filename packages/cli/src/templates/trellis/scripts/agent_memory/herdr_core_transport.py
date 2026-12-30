"""Bounded generation-one herdr-core socket transport."""

from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
import socket
import time
import uuid
from pathlib import Path
from typing import Any, Mapping, Optional, Union

from .herdr_transport import TransportError


HC_VERSION = "0.1.23"
HC_GENERATION = 1
HC_METHODS = {
    "agent.start": "terminal.run",
    "agent.list": "terminal.list",
    "agent.get": "terminal.get",
    "agent.read": "terminal.read",
    "agent.prompt": "terminal.send",
}
_CONTRACT = {"generation": HC_GENERATION, "methods": sorted(HC_METHODS.values())}
HC_SCHEMA_DIGEST = hashlib.sha256(
    json.dumps(_CONTRACT, sort_keys=True, separators=(",", ":")).encode("utf-8")
).hexdigest()
_NAME = re.compile(r"^[a-z0-9._-]{1,32}$")
_ADDRESS = re.compile(r"^t[a-z0-9]+$")
_CORE_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_STATUSES = {"idle", "working", "done", "blocked"}


def _object(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise TransportError("malformed_response", "{} must be an object".format(name))
    return dict(value)


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise TransportError("malformed_response", "{} must be a non-empty string".format(name))
    return value


class HerdrCoreTransport:
    """Translate facade operations without inheriting a terminal's identity."""

    adapter_id = "herdr-core"
    adapter_version = "0.7.0"
    host_version = HC_VERSION
    protocol = HC_GENERATION
    schema_version = HC_GENERATION
    schema_digest = HC_SCHEMA_DIGEST
    mode = "herdr-core"
    allocates_panes = True

    def __init__(
        self,
        *,
        project_root: Union[str, Path],
        socket_path: Union[str, Path],
        timeout: float = 5.0,
        max_request_bytes: int = 256 * 1024,
        max_response_bytes: int = 1024 * 1024,
    ) -> None:
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be positive and finite")
        if type(max_request_bytes) is not int or max_request_bytes <= 0:
            raise ValueError("max_request_bytes must be a positive integer")
        if type(max_response_bytes) is not int or max_response_bytes <= 0:
            raise ValueError("max_response_bytes must be a positive integer")
        self.project_root = Path(project_root).expanduser().resolve()
        self.socket_path = Path(socket_path).expanduser()
        if not self.socket_path.is_absolute():
            raise TransportError("transport_unavailable", "HC socket must be an absolute path")
        if not self.project_root.is_dir():
            raise TransportError("transport_unavailable", "project_root must be an existing directory")
        self.timeout = float(timeout)
        self.max_request_bytes = max_request_bytes
        self.max_response_bytes = max_response_bytes
        self.core_id: Optional[str] = None
        self.labels = {
            "trellis.adapter": "agent-memory",
            "trellis.project": hashlib.sha256(str(self.project_root).encode("utf-8")).hexdigest(),
        }
        self.schema_metadata: dict[str, Any] = {
            "generation": HC_GENERATION,
            "contract_digest": HC_SCHEMA_DIGEST,
            "contract_digest_kind": "reviewed-method-contract-not-host-schema",
        }

    def probe(self) -> dict[str, Any]:
        with self._connect(self.timeout) as connection:
            hello = self._hello(connection, time.monotonic() + self.timeout)
        return {
            "available": True,
            "mode": self.mode,
            "version": self.host_version,
            "generation": HC_GENERATION,
            "core": dict(hello["core"]),
            "core_id": self.core_id,
            "methods": sorted(HC_METHODS.values()),
            "caller_terminal": "not_authenticated",
            "autostart": False,
        }

    def request(
        self,
        method: str,
        params: Mapping[str, Any],
        *,
        request_id: Optional[str] = None,
        timeout_ms: Optional[int] = None,
    ) -> Mapping[str, Any]:
        if method not in HC_METHODS:
            raise TransportError("unsupported_herdr", "unsupported logical HC operation")
        arguments = _object(params, "params")
        timeout = self.timeout
        if timeout_ms is not None:
            if type(timeout_ms) is not int or timeout_ms < 0:
                raise TransportError("malformed_response", "timeout_ms must be a non-negative integer")
            if timeout_ms:
                timeout = min(timeout, timeout_ms / 1000)
        correlation = request_id or uuid.uuid4().hex
        if not isinstance(correlation, str) or not correlation:
            raise TransportError("malformed_response", "request_id must be a non-empty string")
        deadline = time.monotonic() + timeout
        mutation = method in {"agent.start", "agent.prompt"}
        with self._connect(timeout) as connection:
            hello = self._hello(connection, deadline)
            core_id = hello["core"]["id"]
            native_params = self._params(method, arguments, core_id)
            response = self._exchange(
                connection, HC_METHODS[method], native_params, correlation, deadline, mutation=mutation
            )
            try:
                normalized = self._normalize(method, arguments, response, core_id)
            except TransportError as error:
                raise TransportError(
                    error.code, error.message, uncertain=mutation, evidence=error.evidence
                ) from error
        normalized["native"] = {
            "method": HC_METHODS[method],
            "core_id": core_id,
            "generation": HC_GENERATION,
            "version": self.host_version,
            "response_digest": hashlib.sha256(
                json.dumps(response, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest(),
        }
        return normalized

    def _connect(self, timeout: float) -> socket.socket:
        if not hasattr(socket, "AF_UNIX"):
            raise TransportError("unsupported_herdr", "HC socket transport requires AF_UNIX")
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        connection.settimeout(timeout)
        try:
            connection.connect(str(self.socket_path))
        except OSError as error:
            connection.close()
            raise TransportError(
                "transport_unavailable",
                "cannot connect to HC socket; check the configured socket and sandbox permissions",
                evidence={"error": str(error), "socket_path": str(self.socket_path)},
            ) from error
        return connection

    def _hello(self, connection: socket.socket, deadline: float) -> dict[str, Any]:
        hello = self._exchange(
            connection,
            "hello",
            {"generation": HC_GENERATION, "framed": False},
            "hello-" + uuid.uuid4().hex,
            deadline,
        )
        core = _object(hello.get("core"), "hello.core")
        core_id = _text(core.get("id"), "hello.core.id")
        methods = hello.get("methods")
        if (
            hello.get("generation") != HC_GENERATION
            or hello.get("framed") is not False
            or not _CORE_ID.fullmatch(core_id)
            or not isinstance(methods, list)
            or not all(name in methods for name in HC_METHODS.values())
        ):
            raise TransportError("unsupported_herdr", "HC generation or required methods are unsupported")
        version = _text(hello.get("version"), "hello.version")
        if version != HC_VERSION:
            raise TransportError(
                "unsupported_herdr",
                "expected reviewed HC {}, got {}".format(HC_VERSION, version),
                evidence={"version": version, "expected_version": HC_VERSION},
            )
        if self.core_id is not None and self.core_id != core_id:
            raise TransportError(
                "scope_forbidden",
                "HC core identity changed; reconcile lifecycle receipts before continuing",
            )
        self.core_id = core_id
        self.host_version = version
        return {**hello, "core": {"id": core_id, "name": str(core.get("name", ""))[:128]}}

    def _exchange(
        self,
        connection: socket.socket,
        method: str,
        params: Mapping[str, Any],
        request_id: str,
        deadline: float,
        *,
        mutation: bool = False,
    ) -> dict[str, Any]:
        try:
            encoded = (
                json.dumps(
                    {"jsonrpc": "2.0", "id": request_id, "method": method, "params": dict(params)},
                    ensure_ascii=False,
                    allow_nan=False,
                    separators=(",", ":"),
                ) + "\n"
            ).encode("utf-8")
        except (TypeError, ValueError, UnicodeError) as error:
            raise TransportError("malformed_response", "HC request is not JSON-safe") from error
        if len(encoded) > self.max_request_bytes:
            raise TransportError("malformed_response", "HC request exceeds the byte limit")
        sent = False
        native_error: dict[str, Any] = {}
        result: dict[str, Any] = {}
        try:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise socket.timeout()
            connection.settimeout(remaining)
            sent = True
            connection.sendall(encoded)
            response = bytearray()
            while b"\n" not in response:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise socket.timeout()
                connection.settimeout(remaining)
                chunk = connection.recv(min(65536, self.max_response_bytes + 1 - len(response)))
                if not chunk:
                    raise TransportError("transport_disconnected", "HC closed before a complete response")
                response.extend(chunk)
                if len(response) > self.max_response_bytes:
                    raise TransportError("malformed_response", "HC response exceeds the byte limit")
            line, extra = bytes(response).split(b"\n", 1)
            if extra.strip():
                raise TransportError("malformed_response", "unexpected extra HC response")
            document = json.loads(line.decode("utf-8"))
            if (
                not isinstance(document, dict)
                or document.get("jsonrpc") != "2.0"
                or document.get("id") != request_id
                or ("result" in document) == ("error" in document)
            ):
                raise TransportError("malformed_response", "HC JSON-RPC response identity is invalid")
            if "error" in document:
                native_error = _object(document["error"], "HC error")
                if (
                    type(native_error.get("code")) is not int
                    or not isinstance(native_error.get("message"), str)
                ):
                    raise TransportError("malformed_response", "HC error shape is invalid")
            else:
                result = _object(document["result"], "HC result")
        except TransportError as error:
            raise TransportError(
                error.code,
                error.message,
                uncertain=mutation and sent,
                evidence={**error.evidence, "native_method": method},
            ) from error
        except (UnicodeError, json.JSONDecodeError) as error:
            raise TransportError(
                "malformed_response", "HC returned invalid UTF-8 JSON", uncertain=mutation and sent
            ) from error
        except (socket.timeout, TimeoutError) as error:
            raise TransportError(
                "transport_timeout", "HC request timed out", uncertain=mutation and sent
            ) from error
        except KeyboardInterrupt as error:
            raise TransportError(
                "interrupted", "HC request interrupted", uncertain=mutation and sent
            ) from error
        except OSError as error:
            raise TransportError(
                "transport_disconnected",
                "HC connection failed during request",
                uncertain=mutation and sent,
                evidence={"error": str(error)},
            ) from error
        if "error" in document:
            data = native_error.get("data")
            kind = data.get("kind") if isinstance(data, Mapping) else None
            code = "target_not_found" if kind == "not_found" else "backend_rejected"
            if kind == "unsupported_generation":
                code = "unsupported_herdr"
            raise TransportError(
                code,
                native_error["message"],
                uncertain=mutation and kind in {"cancelled", "unavailable", "internal"},
                evidence={"native_kind": kind, "native_method": method},
            )
        return result

    def _target(self, target: Any, core_id: str) -> str:
        value = _text(target, "target")
        prefix = "hc:{}:".format(core_id)
        if not value.startswith(prefix) or not _ADDRESS.fullmatch(value[len(prefix):]):
            raise TransportError(
                "scope_forbidden", "target must be a receipt-owned address on this exact HC core"
            )
        return value[len(prefix):]

    def _params(self, method: str, arguments: dict[str, Any], core_id: str) -> dict[str, Any]:
        allowed = {
            "agent.start": {"name", "kind", "pane_id", "args", "timeout_ms"},
            "agent.list": set(),
            "agent.get": {"target"},
            "agent.read": {"target", "source", "format", "lines", "strip_ansi"},
            "agent.prompt": {"target", "text", "wait"},
        }[method]
        if set(arguments).difference(allowed):
            raise TransportError("malformed_response", "unsupported HC operation parameters")
        if method == "agent.start":
            name = _text(arguments.get("name"), "name")
            kind = _text(arguments.get("kind"), "kind")
            if not _NAME.fullmatch(name):
                raise TransportError("malformed_response", "HC name requires 1-32 lowercase safe characters")
            if "\x00" in kind or ("/" in kind and not Path(kind).is_absolute()):
                raise TransportError("malformed_response", "kind must name an executable or absolute path")
            executable = shutil.which(kind)
            if executable is None:
                raise TransportError("transport_unavailable", "requested HC executable is not available")
            launch_args = arguments.get("args", [])
            if not isinstance(launch_args, list) or any(not isinstance(item, str) for item in launch_args):
                raise TransportError("malformed_response", "args must be an array of strings")
            if any("\x00" in item for item in launch_args):
                raise TransportError("malformed_response", "args must not contain NUL")
            argv = [str(Path(executable).resolve()), *launch_args]
            if Path(kind).name == "codex" and "--no-daemon" not in argv:
                argv.insert(1, "--no-daemon")
            return {
                "argv": argv,
                "name": name,
                "cwd": str(self.project_root),
                "wait": False,
                "no_parent": True,
                "no_notify": True,
                "labels": dict(self.labels),
            }
        if method == "agent.list":
            return {"labels": dict(self.labels)}
        terminal = self._target(arguments.get("target"), core_id)
        if method == "agent.get":
            return {"terminal": terminal}
        if method == "agent.read":
            source = arguments.get("source", "visible")
            if not isinstance(source, str) or source not in {"visible", "recent", "recent_unwrapped"}:
                raise TransportError("unsupported_herdr", "HC read supports visible or recent text, not detection")
            if arguments.get("format", "text") != "text" or arguments.get("strip_ansi", True) is not True:
                raise TransportError("unsupported_herdr", "HC read returns text only")
            lines = arguments.get("lines", 100 if source != "visible" else 0)
            if type(lines) is not int or not 0 <= lines <= 10000:
                raise TransportError("malformed_response", "HC history lines must be in 0..10000")
            return {"terminal": terminal, "lines": 0 if source == "visible" else lines}
        text = _text(arguments.get("text"), "text")
        if arguments.get("wait") is not None:
            raise TransportError(
                "unsupported_herdr", "HC send does not emulate legacy wait.until; inspect status separately"
            )
        return {"terminal": terminal, "text": text, "wait": False, "force": False}

    def _agent(self, response: Any, core_id: str) -> dict[str, Any]:
        terminal = _object(response, "HC terminal")
        address = _text(terminal.get("address"), "HC terminal.address")
        if not _ADDRESS.fullmatch(address):
            raise TransportError("scope_forbidden", "only local exact HC terminal addresses are supported")
        if terminal.get("state") not in {"live", "finished"}:
            raise TransportError("malformed_response", "HC terminal state is invalid")
        raw_status = terminal.get("status")
        word = raw_status.get("state") if isinstance(raw_status, Mapping) else None
        status = word if isinstance(word, str) and word in _STATUSES else "unknown"
        target = "hc:{}:{}".format(core_id, address)
        return {
            "agent_id": target,
            "agent": target,
            "pane_id": target,
            "terminal_id": address,
            "name": terminal.get("name"),
            "kind": terminal.get("template") or (
                terminal["argv"][0] if isinstance(terminal.get("argv"), list) and terminal["argv"] else None
            ),
            "agent_status": status,
            "native_status": word,
            "state": terminal["state"],
            "core_id": core_id,
            "revision": terminal.get("turn", 0),
            "state_change_seq": terminal.get("turn", 0),
            "cwd": terminal.get("cwd"),
            "launch_pending": terminal.get("reason") == "spawn_pending",
            "first_message": terminal.get("first_message"),
        }

    def _normalize(
        self, method: str, arguments: dict[str, Any], response: dict[str, Any], core_id: str
    ) -> dict[str, Any]:
        if method == "agent.list":
            terminals = response.get("terminals")
            if not isinstance(terminals, list):
                raise TransportError("malformed_response", "HC list requires terminals")
            local_terminals = []
            for item in terminals:
                terminal = _object(item, "HC terminal")
                address = _text(terminal.get("address"), "HC terminal.address")
                if "/" not in address:
                    local_terminals.append(self._agent(terminal, core_id))
            return {"type": "agent_list", "agents": local_terminals}
        if method in {"agent.start", "agent.get"}:
            agent = self._agent(response, core_id)
            first_message = response.get("first_message")
            if first_message is not None and (
                not isinstance(first_message, Mapping) or type(first_message.get("sent")) is not bool
            ):
                raise TransportError("malformed_response", "HC first_message requires sent boolean")
            return {
                "type": "agent_started" if method == "agent.start" else "agent_info",
                "agent": agent,
                "handoff": (
                    "not_sent" if isinstance(first_message, Mapping) and first_message.get("sent") is False
                    else "sent" if isinstance(first_message, Mapping) else "not_requested"
                ),
            }
        if method == "agent.read":
            if not isinstance(response.get("text"), str) or type(response.get("complete")) is not bool:
                raise TransportError("malformed_response", "HC read requires text and complete")
            return {
                "type": "pane_read",
                "read": {
                    "pane_id": arguments["target"],
                    "terminal_id": self._target(arguments["target"], core_id),
                    "source": arguments.get("source", "visible"),
                    "format": "text",
                    "text": response["text"],
                    "truncated": not response["complete"],
                    "complete": response["complete"],
                    "how": response.get("how"),
                    "why": response.get("why"),
                },
            }
        if type(response.get("turn")) is not int or response["turn"] < 0:
            raise TransportError("malformed_response", "HC send requires a non-negative turn")
        word = response.get("status")
        return {
            "type": "agent_prompted",
            "agent": {
                "agent_id": arguments["target"],
                "pane_id": arguments["target"],
                "terminal_id": self._target(arguments["target"], core_id),
                "agent_status": word if isinstance(word, str) and word in _STATUSES else "unknown",
                "native_status": word,
                "revision": response["turn"],
                "started": response.get("started"),
            },
        }

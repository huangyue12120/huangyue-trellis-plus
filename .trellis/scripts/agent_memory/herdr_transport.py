"""Transport-neutral Herdr API adapters.

The local Trellis runtime owns task, memory, and recovery state.  This module
only moves bounded requests and observations across an optional Herdr
transport.  The native implementation is deliberately small: it validates
the pinned Herdr installation, opens one explicitly configured Unix socket,
and performs one newline-delimited JSON request without retrying it.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import socket
import subprocess
import uuid
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Protocol, Sequence, Union


HERDR_VERSION = "0.9.5"
HERDR_PROTOCOL = 22
HERDR_SCHEMA_VERSION = 1
HERDR_SCHEMA_DIGEST = "9e2af207e9aa8183d4aeca5fde9cc48e7909bb40cdbd7cf21608a6d3ea78075b"
ADAPTER_ID = "herdr"
ADAPTER_VERSION = "0.7.0"

HERDR_METHODS = (
    "agent.start",
    "agent.list",
    "agent.get",
    "agent.read",
    "agent.prompt",
)
MUTATION_METHODS = frozenset(("agent.start", "agent.prompt"))
READ_SOURCES = frozenset(("visible", "recent", "recent_unwrapped", "detection"))
READ_FORMATS = frozenset(("text", "ansi"))
TRANSPORT_ERROR_CODES = frozenset(
    (
        "target_not_found",
        "transport_unavailable",
        "transport_timeout",
        "transport_disconnected",
        "malformed_response",
        "unsupported_herdr",
        "interrupted",
    )
)

_DEFAULT_MAX_REQUEST_BYTES = 256 * 1024
_DEFAULT_MAX_RESPONSE_BYTES = 1024 * 1024
_DEFAULT_MAX_SCHEMA_BYTES = 4 * 1024 * 1024
_MAX_EVIDENCE_TEXT = 512
_VERSION_PATTERN = re.compile(r"(?<![0-9])([0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.-]+)?)")

PathLike = Union[str, os.PathLike]


def _bounded_text(value: Any, limit: int = _MAX_EVIDENCE_TEXT) -> str:
    text = value if isinstance(value, str) else str(value)
    if len(text) <= limit:
        return text
    return text[:limit] + "...[truncated]"


def _bounded_evidence(value: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    if not value:
        return {}
    evidence: Dict[str, Any] = {}
    for key, item in value.items():
        if not isinstance(key, str):
            continue
        if isinstance(item, str):
            evidence[key] = _bounded_text(item)
        elif isinstance(item, (int, float, bool)) or item is None:
            evidence[key] = item
        elif isinstance(item, (list, tuple)):
            evidence[key] = [_bounded_text(part) for part in item[:16]]
        else:
            evidence[key] = _bounded_text(item)
    return evidence


def _require_mapping(value: Any, name: str = "params") -> Dict[str, Any]:
    if not isinstance(value, Mapping):
        raise TransportError("malformed_response", "{} must be an object".format(name))
    return dict(value)


def _require_text(params: Mapping[str, Any], name: str, *, allow_empty: bool = False) -> str:
    value = params.get(name)
    if not isinstance(value, str) or (not allow_empty and not value.strip()):
        raise TransportError("malformed_response", "{} must be a non-empty string".format(name))
    return value


def _validate_optional_params(params: Mapping[str, Any], names: Iterable[str]) -> None:
    allowed = set(names)
    unknown = sorted(set(params).difference(allowed))
    if unknown:
        raise TransportError(
            "malformed_response",
            "unsupported parameters: {}".format(", ".join(unknown)),
            evidence={"parameters": unknown},
        )


class TransportError(ValueError):
    """A bounded, classified transport failure.

    ``uncertain`` is true only when a mutation may have reached Herdr but the
    result was not observed.  Callers must persist that state and must not
    retry it automatically.
    """

    def __init__(
        self,
        code: str,
        message: str,
        *,
        uncertain: bool = False,
        evidence: Optional[Mapping[str, Any]] = None,
    ) -> None:
        self.code = str(code)
        self.message = _bounded_text(message, 1024)
        self.uncertain = bool(uncertain)
        self.evidence = _bounded_evidence(evidence)
        super().__init__(self.message)

    @property
    def retryable(self) -> bool:
        return not self.uncertain and self.code in {
            "transport_unavailable",
            "transport_timeout",
            "transport_disconnected",
        }

    @property
    def details(self) -> Mapping[str, Any]:
        return {**self.evidence, "uncertain": self.uncertain}

    def to_record(self) -> Dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "uncertain": self.uncertain,
            "retryable": self.retryable,
            "evidence": dict(self.evidence),
        }


class HerdrTransport(Protocol):
    """Small common interface consumed by the H1 facade."""

    adapter_id: str
    adapter_version: str
    host_version: str
    protocol: int
    schema_version: int
    schema_digest: str
    mode: str

    def request(
        self,
        method: str,
        params: Mapping[str, Any],
        *,
        request_id: Optional[str] = None,
        timeout_ms: Optional[int] = None,
    ) -> Mapping[str, Any]:
        ...


def _copy_json(value: Mapping[str, Any]) -> Dict[str, Any]:
    try:
        return json.loads(json.dumps(dict(value), ensure_ascii=False, allow_nan=False))
    except (TypeError, ValueError) as error:
        raise TransportError("malformed_response", "transport result is not JSON-safe") from error


class FakeHerdrTransport:
    """Deterministic in-memory Herdr transport for L1/L2 tests.

    The fake returns the same result shapes as the researched Herdr API.  It
    records every invocation and supports one-shot failures so idempotency and
    uncertain mutation paths can be tested without a live host.
    """

    adapter_id = ADAPTER_ID
    adapter_version = ADAPTER_VERSION
    host_version = HERDR_VERSION
    protocol = HERDR_PROTOCOL
    schema_version = HERDR_SCHEMA_VERSION
    schema_digest = HERDR_SCHEMA_DIGEST
    mode = "fake-l1-l2"

    def __init__(
        self,
        *,
        workspace_id: str = "fake-workspace",
        tab_id: str = "fake-tab",
        output: str = "",
    ) -> None:
        self.workspace_id = workspace_id
        self.tab_id = tab_id
        self.default_output = output or "fake agent result"
        self._agents: Dict[str, Dict[str, Any]] = {}
        self._faults: Dict[str, List[TransportError]] = {}
        self._persistent_faults: Dict[str, TransportError] = {}
        self.invocation_counts: Counter = Counter()
        self.call_counts = self.invocation_counts
        self.calls: List[Dict[str, Any]] = []
        self._next_agent_number = 1

    def inject_failure(
        self,
        method: str,
        failure: Optional[Union[TransportError, str]] = None,
        *,
        code: str = "transport_disconnected",
        message: Optional[str] = None,
        uncertain: Optional[bool] = None,
        evidence: Optional[Mapping[str, Any]] = None,
        once: bool = True,
    ) -> TransportError:
        """Inject a failure for the next call of ``method``.

        ``once=False`` keeps the failure active for every subsequent call.
        The default intentionally models a single dropped/interrupted request.
        """

        if isinstance(failure, TransportError):
            error = failure
        else:
            failure_code = failure if isinstance(failure, str) else code
            error = TransportError(
                failure_code,
                message or failure_code.replace("_", " "),
                uncertain=bool(uncertain) if uncertain is not None else method in MUTATION_METHODS,
                evidence=evidence,
            )
        if once:
            self._faults.setdefault(method, []).append(error)
        else:
            self._persistent_faults[method] = error
        return error

    def fail_next(
        self,
        method: str,
        code: str = "transport_disconnected",
        *,
        message: Optional[str] = None,
        uncertain: Optional[bool] = None,
        evidence: Optional[Mapping[str, Any]] = None,
    ) -> TransportError:
        return self.inject_failure(
            method,
            code,
            message=message,
            uncertain=uncertain,
            evidence=evidence,
            once=True,
        )

    def clear_failures(self, method: Optional[str] = None) -> None:
        if method is None:
            self._faults.clear()
            self._persistent_faults.clear()
        else:
            self._faults.pop(method, None)
            self._persistent_faults.pop(method, None)

    def request(
        self,
        method: str,
        params: Mapping[str, Any],
        *,
        request_id: Optional[str] = None,
        timeout_ms: Optional[int] = None,
    ) -> Mapping[str, Any]:
        del timeout_ms
        if method not in HERDR_METHODS:
            raise TransportError(
                "unsupported_herdr",
                "unsupported Herdr method: {}".format(method),
                evidence={"method": method},
            )
        request_params = _require_mapping(params)
        self.invocation_counts[method] += 1
        self.calls.append(
            {
                "method": method,
                "params": _copy_json(request_params),
                "request_id": request_id or "",
            }
        )
        failure = self._next_failure(method)
        if failure is None:
            failure = self._next_failure("*")
        if failure is not None:
            raise failure

        if method == "agent.start":
            return self._start(request_params)
        if method == "agent.list":
            return self._list(request_params)
        if method == "agent.get":
            return self._get(request_params)
        if method == "agent.read":
            return self._read(request_params)
        return self._prompt(request_params)

    def _next_failure(self, method: str) -> Optional[TransportError]:
        entries = self._faults.get(method)
        if not entries:
            return self._persistent_faults.get(method)
        failure = entries.pop(0)
        if entries:
            return failure
        self._faults.pop(method, None)
        return failure

    def _start(self, params: Mapping[str, Any]) -> Dict[str, Any]:
        _validate_optional_params(params, ("name", "kind", "pane_id", "args", "timeout_ms"))
        name = _require_text(params, "name")
        kind = _require_text(params, "kind")
        pane_id = _require_text(params, "pane_id")
        args = params.get("args", [])
        if not isinstance(args, list) or any(not isinstance(arg, str) for arg in args):
            raise TransportError("malformed_response", "args must be an array of strings")
        timeout_ms = params.get("timeout_ms")
        if timeout_ms is not None and (type(timeout_ms) is not int or timeout_ms < 0):
            raise TransportError("malformed_response", "timeout_ms must be a non-negative integer")
        if timeout_ms is not None and not 3000 < timeout_ms <= 300000:
            raise TransportError("malformed_response", "startup timeout_ms must be in 3001..300000")
        agent_id = "agent-{:03d}".format(self._next_agent_number)
        self._next_agent_number += 1
        agent = self._make_agent(
            agent_id,
            name=name,
            kind=kind,
            pane_id=pane_id,
            status="working",
        )
        agent["launch_pending"] = False
        self._agents[agent_id] = agent
        return {"type": "agent_started", "agent": _copy_json(agent), "argv": list(args)}

    def _list(self, params: Mapping[str, Any]) -> Dict[str, Any]:
        _validate_optional_params(params, ())
        return {
            "type": "agent_list",
            "agents": [_copy_json(agent) for agent in self._agents.values()],
        }

    def _get(self, params: Mapping[str, Any]) -> Dict[str, Any]:
        _validate_optional_params(params, ("target",))
        agent = self._find_agent(_require_text(params, "target"))
        return {"type": "agent_info", "agent": _copy_json(agent)}

    def _read(self, params: Mapping[str, Any]) -> Dict[str, Any]:
        _validate_optional_params(params, ("target", "source", "format", "lines", "strip_ansi"))
        agent = self._find_agent(_require_text(params, "target"))
        source = params.get("source")
        if not isinstance(source, str) or source not in READ_SOURCES:
            raise TransportError(
                "malformed_response",
                "source must be one of {}".format(", ".join(sorted(READ_SOURCES))),
            )
        output_format = params.get("format", "text")
        if not isinstance(output_format, str) or output_format not in READ_FORMATS:
            raise TransportError("malformed_response", "format must be text or ansi")
        lines = params.get("lines")
        if lines is not None and (type(lines) is not int or lines < 0):
            raise TransportError("malformed_response", "lines must be a non-negative integer")
        strip_ansi = params.get("strip_ansi", True)
        if type(strip_ansi) is not bool:
            raise TransportError("malformed_response", "strip_ansi must be boolean")
        text = str(agent.get("output", self.default_output))
        if lines is not None:
            text = "\n".join(text.splitlines()[-lines:]) if lines else ""
        read = {
            "pane_id": agent["pane_id"],
            "workspace_id": agent["workspace_id"],
            "tab_id": agent["tab_id"],
            "source": source,
            "format": output_format,
            "text": text,
            "revision": agent["revision"],
            "truncated": False,
        }
        return {"type": "pane_read", "read": read}

    def _prompt(self, params: Mapping[str, Any]) -> Dict[str, Any]:
        _validate_optional_params(params, ("target", "text", "wait"))
        agent = self._find_agent(_require_text(params, "target"))
        text = _require_text(params, "text", allow_empty=False)
        wait = params.get("wait")
        if wait is not None:
            wait = _require_mapping(wait, "wait")
            _validate_optional_params(wait, ("until", "timeout_ms"))
            until = wait.get("until", [])
            if not isinstance(until, list) or any(
                not isinstance(status, str)
                or status not in {"idle", "working", "blocked", "done", "unknown"}
                for status in until
            ):
                raise TransportError("malformed_response", "wait.until must contain AgentStatus values")
            timeout_ms = wait.get("timeout_ms")
            if timeout_ms is not None and (type(timeout_ms) is not int or timeout_ms < 0):
                raise TransportError("malformed_response", "wait.timeout_ms must be a non-negative integer")
        agent["last_prompt"] = _bounded_text(text, 4096)
        agent["revision"] += 1
        agent["state_change_seq"] += 1
        agent["agent_status"] = "working"
        return {"type": "agent_prompted", "agent": _copy_json(agent)}

    def _find_agent(self, target: str) -> Dict[str, Any]:
        for agent in self._agents.values():
            if target in {agent["agent_id"], agent["pane_id"], agent["name"]}:
                return agent
        raise TransportError(
            "target_not_found",
            "Herdr target was not found: {}".format(target),
            evidence={"target": target},
        )

    def _make_agent(
        self,
        agent_id: str,
        *,
        name: str,
        kind: str,
        pane_id: str,
        status: str,
    ) -> Dict[str, Any]:
        return {
            "agent_id": agent_id,
            "agent": agent_id,
            "name": name,
            "kind": kind,
            "agent_status": status,
            "workspace_id": self.workspace_id,
            "tab_id": self.tab_id,
            "pane_id": pane_id,
            "terminal_id": "terminal-{}".format(pane_id),
            "focused": False,
            "revision": 1,
            "state_change_seq": 1,
            "launch_pending": True,
            "interactive_ready": True,
            "screen_detection_skipped": False,
            "completion_seq": None,
            "cwd": None,
            "foreground_cwd": None,
            "display_agent": name,
            "terminal_title": name,
            "terminal_title_stripped": name,
            "title": name,
            "state_labels": {},
            "tokens": {},
            "agent_session": None,
            "output": self.default_output,
        }

    def set_agent_status(self, target: str, status: str) -> Mapping[str, Any]:
        if status not in {"idle", "working", "blocked", "done", "unknown"}:
            raise ValueError("unsupported agent status: {}".format(status))
        agent = self._find_agent(target)
        agent["agent_status"] = status
        agent["revision"] += 1
        agent["state_change_seq"] += 1
        if status in {"idle", "done"}:
            agent["completion_seq"] = agent["state_change_seq"]
        return _copy_json(agent)

    def set_output(self, target: str, output: str) -> Mapping[str, Any]:
        if not isinstance(output, str):
            raise ValueError("output must be a string")
        agent = self._find_agent(target)
        agent["output"] = output
        agent["revision"] += 1
        return _copy_json(agent)

    def close(self) -> None:
        return None

    def start_agent(self, **params: Any) -> Mapping[str, Any]:
        return self.request("agent.start", params)

    def list_agents(self, **params: Any) -> Mapping[str, Any]:
        return self.request("agent.list", params)

    def get_agent(self, **params: Any) -> Mapping[str, Any]:
        return self.request("agent.get", params)

    def read_agent(self, **params: Any) -> Mapping[str, Any]:
        return self.request("agent.read", params)

    def prompt_agent(self, **params: Any) -> Mapping[str, Any]:
        return self.request("agent.prompt", params)

    agent_start = start_agent
    agent_list = list_agents
    agent_get = get_agent
    agent_read = read_agent
    agent_prompt = prompt_agent


class NativeHerdrTransport:
    """Experimental native Herdr 0.9.5 socket transport.

    ``socket_path`` must be an explicit absolute AF_UNIX path.  The transport
    never discovers a global Herdr session or retries an uncertain mutation.
    """

    adapter_id = ADAPTER_ID
    adapter_version = ADAPTER_VERSION
    host_version = HERDR_VERSION
    protocol = HERDR_PROTOCOL
    schema_version = HERDR_SCHEMA_VERSION
    schema_digest = HERDR_SCHEMA_DIGEST
    mode = "native-experimental"

    def __init__(
        self,
        *,
        executable: PathLike = "herdr",
        socket_path: PathLike,
        timeout: float = 5.0,
        max_request_bytes: int = _DEFAULT_MAX_REQUEST_BYTES,
        max_response_bytes: int = _DEFAULT_MAX_RESPONSE_BYTES,
        schema_path: Optional[PathLike] = None,
        validate: bool = True,
    ) -> None:
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be a positive number")
        if type(max_request_bytes) is not int or max_request_bytes <= 0:
            raise ValueError("max_request_bytes must be a positive integer")
        if type(max_response_bytes) is not int or max_response_bytes <= 0:
            raise ValueError("max_response_bytes must be a positive integer")
        self.executable = str(executable)
        self.socket_path = Path(socket_path).expanduser()
        if not self.socket_path.is_absolute():
            raise TransportError(
                "transport_unavailable",
                "socket_path must be an explicit absolute path",
                evidence={"socket_path": str(socket_path)},
            )
        self.timeout = float(timeout)
        self.max_request_bytes = max_request_bytes
        self.max_response_bytes = max_response_bytes
        self.schema_path = Path(schema_path).expanduser() if schema_path is not None else None
        self.schema_metadata: Dict[str, Any] = {
            "version": HERDR_VERSION,
            "protocol": HERDR_PROTOCOL,
            "schema_version": HERDR_SCHEMA_VERSION,
            "schema_digest": HERDR_SCHEMA_DIGEST,
        }
        if validate:
            self._validate_installation()

    def _validate_installation(self) -> None:
        version_output = self._run_bounded_command(
            [self.executable, "--version"],
            max_bytes=4096,
            purpose="version",
        )
        version_text = _decode_output(version_output, "Herdr version")
        match = _VERSION_PATTERN.search(version_text)
        if match is None or match.group(1) != HERDR_VERSION:
            raise TransportError(
                "unsupported_herdr",
                "expected Herdr {}, got {}".format(HERDR_VERSION, _bounded_text(version_text)),
                evidence={"expected_version": HERDR_VERSION, "reported_version": version_text},
            )

        if self.schema_path is not None:
            try:
                with self.schema_path.open("rb") as schema_file:
                    schema_bytes = schema_file.read(_DEFAULT_MAX_SCHEMA_BYTES + 1)
            except OSError as error:
                raise TransportError(
                    "transport_unavailable",
                    "could not read Herdr schema",
                    evidence={"schema_path": str(self.schema_path), "error": str(error)},
                ) from error
        else:
            schema_bytes = self._run_bounded_command(
                [self.executable, "api", "schema", "--json"],
                max_bytes=_DEFAULT_MAX_SCHEMA_BYTES,
                purpose="schema",
            )
        if len(schema_bytes) > _DEFAULT_MAX_SCHEMA_BYTES:
            raise TransportError(
                "malformed_response",
                "Herdr schema exceeds the configured size limit",
                evidence={"size": len(schema_bytes), "limit": _DEFAULT_MAX_SCHEMA_BYTES},
            )
        digest = hashlib.sha256(schema_bytes).hexdigest()
        try:
            schema = json.loads(schema_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise TransportError(
                "malformed_response",
                "Herdr schema is not valid UTF-8 JSON",
                evidence={"schema_digest": digest},
            ) from error
        if not isinstance(schema, Mapping):
            raise TransportError("malformed_response", "Herdr schema must be an object")
        if (
            schema.get("protocol") != HERDR_PROTOCOL
            or schema.get("schema_version") != HERDR_SCHEMA_VERSION
            or digest != HERDR_SCHEMA_DIGEST
        ):
            raise TransportError(
                "unsupported_herdr",
                "Herdr API schema does not match the pinned contract",
                evidence={
                    "expected_protocol": HERDR_PROTOCOL,
                    "reported_protocol": schema.get("protocol"),
                    "expected_schema_version": HERDR_SCHEMA_VERSION,
                    "reported_schema_version": schema.get("schema_version"),
                    "expected_schema_digest": HERDR_SCHEMA_DIGEST,
                    "reported_schema_digest": digest,
                },
            )

    def _run_bounded_command(self, command: Sequence[str], *, max_bytes: int, purpose: str) -> bytes:
        try:
            completed = subprocess.run(
                list(command),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=self.timeout,
                check=False,
            )
        except FileNotFoundError as error:
            raise TransportError(
                "transport_unavailable",
                "Herdr executable was not found",
                evidence={"executable": self.executable, "purpose": purpose},
            ) from error
        except subprocess.TimeoutExpired as error:
            raise TransportError(
                "transport_timeout",
                "Herdr {} command timed out".format(purpose),
                evidence={"executable": self.executable, "purpose": purpose},
            ) from error
        except OSError as error:
            raise TransportError(
                "transport_unavailable",
                "Herdr {} command could not start".format(purpose),
                evidence={"executable": self.executable, "purpose": purpose, "error": str(error)},
            ) from error
        if len(completed.stdout) > max_bytes:
            raise TransportError(
                "malformed_response",
                "Herdr {} output exceeds the configured size limit".format(purpose),
                evidence={"purpose": purpose, "size": len(completed.stdout), "limit": max_bytes},
            )
        if completed.returncode != 0:
            stderr = _decode_output(completed.stderr[:_MAX_EVIDENCE_TEXT], "Herdr stderr")
            raise TransportError(
                "transport_unavailable",
                "Herdr {} command failed".format(purpose),
                evidence={"purpose": purpose, "returncode": completed.returncode, "stderr": stderr},
            )
        return completed.stdout

    def request(
        self,
        method: str,
        params: Mapping[str, Any],
        *,
        request_id: Optional[str] = None,
        timeout_ms: Optional[int] = None,
    ) -> Mapping[str, Any]:
        if method not in HERDR_METHODS:
            raise TransportError(
                "unsupported_herdr",
                "unsupported Herdr method: {}".format(method),
                evidence={"method": method},
            )
        request_params = _require_mapping(params)
        if request_id is None:
            request_id = uuid.uuid4().hex
        if not isinstance(request_id, str) or not request_id:
            raise TransportError("malformed_response", "request_id must be a non-empty string")
        request = {"id": request_id, "method": method, "params": request_params}
        try:
            request_bytes = (json.dumps(request, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n").encode(
                "utf-8"
            )
        except (TypeError, ValueError, UnicodeError) as error:
            raise TransportError("malformed_response", "request is not JSON-safe") from error
        if len(request_bytes) > self.max_request_bytes:
            raise TransportError(
                "malformed_response",
                "Herdr request exceeds the configured size limit",
                evidence={"method": method, "size": len(request_bytes), "limit": self.max_request_bytes},
            )
        effective_timeout = self.timeout
        if timeout_ms is not None:
            if type(timeout_ms) is not int or timeout_ms < 0:
                raise TransportError("malformed_response", "timeout_ms must be a non-negative integer")
            if timeout_ms:
                effective_timeout = min(effective_timeout, timeout_ms / 1000.0)
        mutation = method in MUTATION_METHODS
        attempted_send = False
        response_bytes = b""
        try:
            if not hasattr(socket, "AF_UNIX"):
                raise TransportError(
                    "unsupported_herdr",
                    "native Herdr transport requires AF_UNIX",
                    evidence={"socket_path": str(self.socket_path)},
                )
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(effective_timeout)
                try:
                    connection.connect(str(self.socket_path))
                except socket.timeout:
                    raise
                except FileNotFoundError as error:
                    raise TransportError(
                        "transport_unavailable",
                        "Herdr socket was not found",
                        evidence={"socket_path": str(self.socket_path)},
                    ) from error
                except (ConnectionRefusedError, PermissionError, OSError) as error:
                    raise TransportError(
                        "transport_unavailable",
                        "could not connect to Herdr socket",
                        evidence={"socket_path": str(self.socket_path), "error": str(error)},
                    ) from error
                attempted_send = True
                connection.sendall(request_bytes)
                response_bytes = self._read_response(connection)
        except TransportError as error:
            if mutation and attempted_send:
                raise TransportError(
                    error.code,
                    error.message,
                    uncertain=True,
                    evidence={**error.evidence, "method": method, "request_id": request_id},
                ) from error
            raise
        except KeyboardInterrupt as error:
            raise TransportError(
                "interrupted",
                "Herdr request was interrupted",
                uncertain=mutation and attempted_send,
                evidence={"method": method, "request_id": request_id},
            ) from error
        except socket.timeout as error:
            raise TransportError(
                "transport_timeout",
                "Herdr socket request timed out",
                uncertain=mutation and attempted_send,
                evidence={"method": method, "request_id": request_id},
            ) from error
        except TimeoutError as error:
            raise TransportError(
                "transport_timeout",
                "Herdr socket request timed out",
                uncertain=mutation and attempted_send,
                evidence={"method": method, "request_id": request_id},
            ) from error
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, EOFError, OSError) as error:
            raise TransportError(
                "transport_disconnected",
                "Herdr socket disconnected before a response",
                uncertain=mutation and attempted_send,
                evidence={"method": method, "request_id": request_id, "error": str(error)},
            ) from error
        return self._decode_response(response_bytes, method=method, request_id=request_id, mutation=mutation)

    def _read_response(self, connection: socket.socket) -> bytes:
        chunks: List[bytes] = []
        total = 0
        while True:
            chunk = connection.recv(min(65536, self.max_response_bytes + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if total > self.max_response_bytes:
                raise TransportError(
                    "malformed_response",
                    "Herdr response exceeds the configured size limit",
                    evidence={"size": total, "limit": self.max_response_bytes},
                )
            if b"\n" in chunk:
                break
        response = b"".join(chunks)
        if not response:
            raise TransportError("transport_disconnected", "Herdr socket closed without a response")
        if b"\n" not in response:
            raise TransportError(
                "transport_disconnected",
                "Herdr socket closed before a complete response line",
            )
        line = response.split(b"\n", 1)[0].strip()
        if not line:
            raise TransportError("malformed_response", "Herdr returned an empty response line")
        return line

    def _decode_response(
        self,
        response_bytes: bytes,
        *,
        method: str,
        request_id: str,
        mutation: bool,
    ) -> Mapping[str, Any]:
        try:
            document = json.loads(response_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise TransportError(
                "malformed_response",
                "Herdr returned malformed JSON",
                uncertain=mutation,
                evidence={
                    "method": method,
                    "request_id": request_id,
                    "response_digest": hashlib.sha256(response_bytes).hexdigest(),
                },
            ) from error
        if not isinstance(document, Mapping):
            raise TransportError(
                "malformed_response",
                "Herdr response must be an object",
                uncertain=mutation,
                evidence={"method": method, "request_id": request_id},
            )
        if document.get("id") != request_id:
            raise TransportError(
                "malformed_response",
                "Herdr response id does not match the request",
                uncertain=mutation,
                evidence={"method": method, "request_id": request_id, "response_id": document.get("id")},
            )
        if "error" in document and "result" in document:
            raise TransportError(
                "malformed_response",
                "Herdr response cannot contain both result and error",
                uncertain=mutation,
                evidence={"method": method, "request_id": request_id},
            )
        if "error" in document:
            return self._raise_native_error(
                document.get("error"),
                method=method,
                request_id=request_id,
                mutation=mutation,
            )
        result = document.get("result")
        if not isinstance(result, Mapping):
            raise TransportError(
                "malformed_response",
                "Herdr response result must be an object",
                uncertain=mutation,
                evidence={"method": method, "request_id": request_id},
            )
        expected_type = {
            "agent.start": "agent_started",
            "agent.list": "agent_list",
            "agent.get": "agent_info",
            "agent.read": "pane_read",
            "agent.prompt": "agent_prompted",
        }[method]
        if result.get("type") != expected_type:
            raise TransportError(
                "malformed_response",
                "Herdr result does not match the requested method",
                uncertain=mutation,
                evidence={"method": method, "request_id": request_id, "expected_type": expected_type},
            )
        try:
            return _copy_json(result)
        except TransportError as error:
            raise TransportError(
                error.code,
                error.message,
                uncertain=mutation,
                evidence={"method": method, "request_id": request_id},
            ) from error

    def _raise_native_error(
        self,
        error_value: Any,
        *,
        method: str,
        request_id: str,
        mutation: bool,
    ) -> Mapping[str, Any]:
        if not isinstance(error_value, Mapping):
            raise TransportError(
                "malformed_response",
                "Herdr error must be an object",
                uncertain=mutation,
                evidence={"method": method, "request_id": request_id},
            )
        native_code = error_value.get("code")
        native_message = error_value.get("message")
        if not isinstance(native_code, str) or not native_code:
            raise TransportError(
                "malformed_response",
                "Herdr error requires a code",
                uncertain=mutation,
                evidence={"method": method, "request_id": request_id},
            )
        if not isinstance(native_message, str) or not native_message:
            native_message = "Herdr request failed"
        if native_code in TRANSPORT_ERROR_CODES:
            code = native_code
        elif native_code in {"not_found", "agent_not_found", "pane_not_found"}:
            code = "target_not_found"
        else:
            code = "transport_disconnected" if mutation else "transport_unavailable"
        uncertain = mutation and code not in {"target_not_found", "unsupported_herdr"}
        raise TransportError(
            code,
            native_message,
            uncertain=uncertain,
            evidence={
                "method": method,
                "request_id": request_id,
                "native_code": native_code,
                "native_message": native_message,
            },
        )

    def close(self) -> None:
        return None

    def start_agent(self, **params: Any) -> Mapping[str, Any]:
        return self.request("agent.start", params)

    def list_agents(self, **params: Any) -> Mapping[str, Any]:
        return self.request("agent.list", params)

    def get_agent(self, **params: Any) -> Mapping[str, Any]:
        return self.request("agent.get", params)

    def read_agent(self, **params: Any) -> Mapping[str, Any]:
        return self.request("agent.read", params)

    def prompt_agent(self, **params: Any) -> Mapping[str, Any]:
        return self.request("agent.prompt", params)

    agent_start = start_agent
    agent_list = list_agents
    agent_get = get_agent
    agent_read = read_agent
    agent_prompt = prompt_agent


def _decode_output(value: bytes, name: str) -> str:
    try:
        return value.decode("utf-8").strip()
    except UnicodeDecodeError as error:
        raise TransportError("malformed_response", "{} is not valid UTF-8".format(name)) from error


__all__ = [
    "ADAPTER_ID",
    "ADAPTER_VERSION",
    "HERDR_METHODS",
    "HERDR_PROTOCOL",
    "HERDR_SCHEMA_DIGEST",
    "HERDR_SCHEMA_VERSION",
    "HERDR_VERSION",
    "FakeHerdrTransport",
    "HerdrTransport",
    "NativeHerdrTransport",
    "TransportError",
]

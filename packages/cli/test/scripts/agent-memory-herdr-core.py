"""Exercise the HC adapter against isolated Unix socket JSON-RPC fixtures."""

from __future__ import annotations

import json
import socket
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable
from unittest.mock import patch

from agent_memory.herdr_core_transport import HC_METHODS, HC_VERSION, HerdrCoreTransport
from agent_memory.herdr_transport import TransportError


def terminal(address: str = "t1", **updates: Any) -> dict[str, Any]:
    return {
        "address": address,
        "name": "owned-child",
        "argv": ["/bin/sh"],
        "cwd": "/fixture",
        "state": "live",
        "status": {"state": "idle"},
        "turn": 1,
        **updates,
    }


class CoreFixture:
    def __init__(self, root: Path, **options: Any) -> None:
        self.root = root
        self.options = options
        self.requests: list[dict[str, Any]] = []
        self.failures: list[str] = []
        self.directory = tempfile.TemporaryDirectory(prefix="hc-", dir="/tmp")
        self.socket_path = Path(self.directory.name) / "core.sock"
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.listener.bind(str(self.socket_path))
        self.listener.listen()
        self.listener.settimeout(0.05)
        self.stopping = threading.Event()
        self.worker = threading.Thread(target=self._serve, daemon=True)

    def __enter__(self) -> "CoreFixture":
        self.worker.start()
        return self

    def __exit__(self, *_arguments: Any) -> None:
        self.stopping.set()
        self.worker.join(2)
        self.listener.close()
        self.directory.cleanup()
        assert not self.worker.is_alive(), "fixture did not stop"
        assert not self.failures, self.failures

    def transport(self, **options: Any) -> HerdrCoreTransport:
        return HerdrCoreTransport(
            project_root=self.root, socket_path=self.socket_path, timeout=0.3, **options
        )

    def native_requests(self) -> list[dict[str, Any]]:
        return [request for request in self.requests if request["method"] != "hello"]

    def _reply(self, connection: socket.socket, request: dict[str, Any], result: Any) -> None:
        connection.sendall(
            (json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}) + "\n").encode()
        )

    def _serve(self) -> None:
        while not self.stopping.is_set():
            try:
                connection, _address = self.listener.accept()
            except socket.timeout:
                continue
            try:
                with connection, connection.makefile("rb") as reader:
                    connection.settimeout(1)
                    while not self.stopping.is_set():
                        line = reader.readline()
                        if not line:
                            break
                        request = json.loads(line)
                        self.requests.append(request)
                        if request["method"] == "hello":
                            self._reply(
                                connection,
                                request,
                                {
                                    "generation": 1,
                                    "version": HC_VERSION,
                                    "framed": False,
                                    "core": {"id": self.options.get("core_id", "core-a"), "name": "fixture"},
                                    "methods": list(HC_METHODS.values()),
                                    **self.options.get("hello", {}),
                                },
                            )
                            continue
                        fault = self.options.get("fault")
                        if fault == "disconnect":
                            break
                        if fault == "timeout":
                            self.stopping.wait(0.5)
                            break
                        if fault == "bad-json":
                            connection.sendall(b"{invalid}\n")
                        elif fault == "wrong-id":
                            connection.sendall(b'{"jsonrpc":"2.0","id":"wrong","result":{}}\n')
                        elif fault == "oversize":
                            connection.sendall(b"z" * 2048 + b"\n")
                        elif fault == "bad-error":
                            connection.sendall(
                                (json.dumps({"jsonrpc": "2.0", "id": request["id"], "error": "bad"}) + "\n").encode()
                            )
                        elif "error" in self.options:
                            connection.sendall(
                                (json.dumps({"jsonrpc": "2.0", "id": request["id"], "error": self.options["error"]}) + "\n").encode()
                            )
                        else:
                            self._reply(connection, request, self.options.get("result", terminal()))
                        break
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as error:
                self.failures.append(repr(error))


def expect_error(action: Callable[[], Any], code: str, *, uncertain: bool = False) -> TransportError:
    try:
        action()
    except TransportError as error:
        assert error.code == code, error.as_dict()
        assert error.uncertain is uncertain, error.as_dict()
        if uncertain:
            assert error.retryable is False
        return error
    raise AssertionError("expected {}".format(code))


def exercise(root: Path) -> list[str]:
    scenarios = []
    with CoreFixture(root) as fixture:
        adapter = fixture.transport()
        probe = adapter.probe()
        assert probe["core_id"] == "core-a" and adapter.core_id == "core-a"
        assert probe["caller_terminal"] == "not_authenticated" and probe["autostart"] is False
        assert len(fixture.requests) == 1 and not fixture.native_requests()
        assert "argv" not in json.dumps(probe)
        scenarios.append("hello-only-body-free-probe")

    with CoreFixture(root, result=terminal(first_message={"sent": False, "reason": "not_agent"})) as fixture:
        with patch.dict("os.environ", {"HC_TERMINAL_ID": "t999", "CODEX_THREAD_ID": "foreign"}):
            result = fixture.transport().request(
                "agent.start",
                {"name": "owned-child", "kind": "sh", "args": ["-c", "printf '%s' 'a b; c'"]},
            )
        arguments = fixture.native_requests()[0]["params"]
        assert Path(arguments["argv"][0]).is_absolute()
        assert arguments["argv"][1:] == ["-c", "printf '%s' 'a b; c'"]
        assert arguments["cwd"] == str(root)
        assert arguments["no_parent"] is True and arguments["no_notify"] is True
        assert arguments["wait"] is False and "line" not in arguments
        assert not {"caller", "parent", "env"}.intersection(arguments)
        assert arguments["labels"]["trellis.adapter"] == "agent-memory"
        assert result["agent"]["agent_id"] == "hc:core-a:t1"
        assert result["agent"]["pane_id"] == "hc:core-a:t1"
        assert result["native"]["core_id"] == "core-a" and result["handoff"] == "not_sent"
        scenarios.append("explicit-argv-identity-isolation-and-not-sent-handoff")

    with CoreFixture(root) as fixture, patch("shutil.which", return_value="/opt/codex"):
        fixture.transport().request("agent.start", {"name": "codex-child", "kind": "codex", "args": ["--help"]})
        assert fixture.native_requests()[0]["params"]["argv"] == ["/opt/codex", "--no-daemon", "--help"]
        scenarios.append("codex-no-daemon-and-template-name-bypass")

    with CoreFixture(
        root,
        result={"terminals": [terminal(), terminal("remote/t2"), terminal("t3", status={"state": "error"})]},
    ) as fixture:
        adapter = fixture.transport()
        result = adapter.request("agent.list", {})
        assert fixture.native_requests()[0]["params"]["labels"] == adapter.labels
        assert [agent["agent_id"] for agent in result["agents"]] == ["hc:core-a:t1", "hc:core-a:t3"]
        assert result["agents"][1]["agent_status"] == "unknown"
        assert result["agents"][1]["native_status"] == "error"
        assert "response" not in result["native"] and "terminals" not in result["native"]
        scenarios.append("project-filtered-list-and-native-error-status")

    with CoreFixture(root) as fixture:
        adapter = fixture.transport()
        result = adapter.request("agent.get", {"target": "hc:core-a:t1"})
        assert result["agent"]["terminal_id"] == "t1"
        for target in ("t1", "owned-child", "hc:core-b:t1", "hc:core-a:remote/t1"):
            expect_error(lambda: adapter.request("agent.get", {"target": target}), "scope_forbidden")
        assert len(fixture.native_requests()) == 1
        adapter.core_id = "core-b"
        expect_error(lambda: adapter.request("agent.get", {"target": "hc:core-b:t1"}), "scope_forbidden")
        assert len(fixture.native_requests()) == 1
        scenarios.append("exact-core-qualified-targets-and-core-change-refusal")

    with CoreFixture(root, core_id="new-core") as fixture:
        expect_error(
            lambda: fixture.transport().request("agent.prompt", {"target": "hc:core-a:t1", "text": "stop"}),
            "scope_forbidden",
        )
        assert not fixture.native_requests()
        scenarios.append("persisted-target-rejected-after-core-state-reset")

    with CoreFixture(root, result={"text": "partial evidence", "complete": False, "how": "screen", "why": "working"}) as fixture:
        result = fixture.transport().request("agent.read", {"target": "hc:core-a:t1", "source": "recent", "lines": 27})
        assert fixture.native_requests()[0]["params"] == {"terminal": "t1", "lines": 27}
        assert result["read"]["complete"] is False and result["read"]["truncated"] is True
        assert result["read"]["why"] == "working"
        scenarios.append("bounded-history-preserves-incomplete-evidence")

    with CoreFixture(root, result={"turn": 2, "status": "working", "started": True}) as fixture:
        result = fixture.transport().request("agent.prompt", {"target": "hc:core-a:t1", "text": "work"})
        assert fixture.native_requests()[0]["params"] == {"terminal": "t1", "text": "work", "wait": False, "force": False}
        assert result["agent"]["agent_status"] == "working" and result["agent"]["revision"] == 2
        scenarios.append("non-forcing-message-turn")

    for native_kind, code, uncertain in [
        ("blocked", "backend_rejected", False),
        ("not_found", "target_not_found", False),
        ("unavailable", "backend_rejected", True),
    ]:
        with CoreFixture(root, error={"code": -32000, "message": "rejected", "data": {"kind": native_kind}}) as fixture:
            error = expect_error(
                lambda: fixture.transport().request("agent.prompt", {"target": "hc:core-a:t1", "text": "work"}),
                code,
                uncertain=uncertain,
            )
            assert error.evidence["native_kind"] == native_kind and len(fixture.native_requests()) == 1
    scenarios.append("backend-rejections-distinguish-blocked-notfound-and-uncertain")

    for fault, code in [
        ("disconnect", "transport_disconnected"),
        ("timeout", "transport_timeout"),
        ("bad-json", "malformed_response"),
        ("wrong-id", "malformed_response"),
        ("oversize", "malformed_response"),
        ("bad-error", "malformed_response"),
    ]:
        with CoreFixture(root, fault=fault) as fixture:
            expect_error(
                lambda: fixture.transport(max_response_bytes=1024).request(
                    "agent.start", {"name": "owned-child", "kind": "sh"}
                ),
                code,
                uncertain=True,
            )
            assert len(fixture.native_requests()) == 1
    for malformed in ([], {"address": "remote/t1"}, {"address": "t1", "state": "bad"}):
        with CoreFixture(root, result=malformed) as fixture:
            expect_error(
                lambda: fixture.transport().request("agent.start", {"name": "owned-child", "kind": "sh"}),
                "malformed_response" if not isinstance(malformed, dict) or malformed.get("state") == "bad" else "scope_forbidden",
                uncertain=True,
            )
    scenarios.append("ambiguous-mutations-never-auto-retry")

    for hello in ({"version": "9.9.9"}, {"generation": 2}, {"methods": []}, {"framed": True}):
        with CoreFixture(root, hello=hello) as fixture:
            expect_error(
                lambda: fixture.transport().request("agent.start", {"name": "owned-child", "kind": "sh"}),
                "unsupported_herdr",
            )
            assert not fixture.native_requests()
    scenarios.append("unsupported-handshake-prevents-dispatch")

    with CoreFixture(root) as fixture:
        adapter = fixture.transport()
        for method, params in [
            ("agent.read", {"target": "hc:core-a:t1", "source": "detection"}),
            ("agent.read", {"target": "hc:core-a:t1", "format": "ansi"}),
            ("agent.prompt", {"target": "hc:core-a:t1", "text": "work", "wait": {"until": ["done"]}}),
        ]:
            expect_error(lambda: adapter.request(method, params), "unsupported_herdr")
        expect_error(
            lambda: adapter.request("agent.start", {"name": "bad", "kind": "sh", "args": ["nul\x00"]}),
            "malformed_response",
        )
        expect_error(
            lambda: adapter.request("agent.prompt", {"target": "hc:core-a:t1", "text": "x" * 300000}),
            "malformed_response",
        )
        assert not fixture.native_requests()
    scenarios.append("unsupported-semantics-and-request-bounds-fail-before-send")

    absent = HerdrCoreTransport(project_root=root, socket_path=root / "absent.sock")
    expect_error(absent.probe, "transport_unavailable")
    scenarios.append("missing-core-does-not-autostart")
    return scenarios


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="trellis-hc-project-") as directory:
        scenarios = exercise(Path(directory).resolve())
    print(json.dumps({"status": "passed", "evidence_level": "L1/L2", "real_hc_l3": "not_verified", "scenarios": scenarios}))


if __name__ == "__main__":
    main()

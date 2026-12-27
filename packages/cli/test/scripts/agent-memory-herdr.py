"""Focused L1/L2 Herdr facade and MCP JSONL fixture."""

from __future__ import annotations

import io
import json
import argparse
import hashlib
import os
import subprocess
import sys
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Mapping

from agent_memory.adapters import CodexTrellisAdapter
from agent_memory.herdr_facade import (
    HERDR_SCHEMA_DIGEST,
    MCP_PROTOCOL_VERSION,
    HerdrAdapterError,
    HerdrFacade,
    McpStdioServer,
)
from agent_memory.herdr_transport import FakeHerdrTransport, NativeHerdrTransport, TransportError
from agent_memory.store import EventScope, MemoryStore


def _scope() -> EventScope:
    return EventScope("project", "worktree", "task", "session", "agent-001", "run")


def _call_request(tool: str, scope: EventScope, **arguments: object) -> dict[str, object]:
    return {"scope": scope.as_dict(), **arguments}


def run(evidence_root: Path | None = None) -> None:
    context = (
        TemporaryDirectory(prefix="agent-memory-herdr-")
        if evidence_root is None
        else nullcontext(str(evidence_root))
    )
    with context as directory:
        root = Path(directory)
        scope = _scope()
        store = MemoryStore(root / "store")
        adapter = CodexTrellisAdapter(store, scope)
        transport = FakeHerdrTransport(output="done output")
        facade = HerdrFacade(adapter, transport=transport, evidence_dir=root / "evidence")

        definitions = facade.list_tools()["tools"]
        assert [item["name"] for item in definitions] == [
            "spawn_agent",
            "list_active_agents",
            "send_to_agent",
            "get_agent_status",
            "get_agent_result",
            "checkpoint_task",
            "record_agent_memory",
            "resume_task",
        ]
        spawn_schema = definitions[0]["inputSchema"]
        assert "pane_id" in spawn_schema["required"]

        server = McpStdioServer(facade)
        unsupported = server.handle({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "unsupported"},
        })
        assert unsupported["error"]["data"]["code"] == "unsupported_protocol"
        initialized = server.handle({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "initialize",
            "params": {"protocolVersion": "2025-06-18"},
        })
        assert initialized["result"]["protocolVersion"] == "2025-06-18"
        assert server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
        listed = server.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
        assert len(listed["result"]["tools"]) == 8

        try:
            facade.call(
                "spawn_agent",
                _call_request(
                    "spawn_agent",
                    scope,
                    idempotency_key="missing-pane",
                    name="worker",
                    kind="test",
                ),
            )
        except HerdrAdapterError as error:
            assert error.code == "invalid_parameters"
        else:
            raise AssertionError("missing pane must be rejected")
        assert transport.invocation_counts["agent.start"] == 0

        foreign_scope = EventScope("other", "worktree", "task", "session", "agent-001", "run")
        try:
            facade.call("list_active_agents", {"scope": foreign_scope.as_dict()})
        except HerdrAdapterError as error:
            assert error.code == "scope_forbidden"
        else:
            raise AssertionError("foreign scope must be rejected")
        assert transport.invocation_counts["agent.list"] == 0

        spawn_arguments = _call_request(
            "spawn_agent",
            scope,
            idempotency_key="spawn-1",
            name="worker",
            kind="test",
            pane_id="pane-1",
        )
        started = facade.call("spawn_agent", spawn_arguments)
        assert started["ok"] is True
        assert started["observation"]["status"] == "working"
        assert started["source"]["adapter_id"] == "herdr"
        assert set(started["scope"]) == {
            "project_id",
            "worktree_id",
            "task_id",
            "session_id",
            "agent_id",
            "run_id",
        }

        replay = facade.call("spawn_agent", spawn_arguments)
        assert replay["replayed"] is True
        assert transport.invocation_counts["agent.start"] == 1
        conflict = dict(spawn_arguments, pane_id="pane-2")
        try:
            facade.call("spawn_agent", conflict)
        except HerdrAdapterError as error:
            assert error.code == "idempotency_conflict"
        else:
            raise AssertionError("same key with changed input must conflict")
        assert transport.invocation_counts["agent.start"] == 1

        listed_agents = facade.call("list_active_agents", {"scope": scope.as_dict()})
        assert listed_agents["observation"]["agents"][0]["pane_id"] == "pane-1"
        sent = facade.call(
            "send_to_agent",
            _call_request(
                "send_to_agent",
                scope,
                idempotency_key="prompt-1",
                target="agent-001",
                text="continue",
                wait={"until": ["working"], "timeout_ms": 10},
            ),
        )
        assert sent["observation"]["status"] == "working"
        status = facade.call(
            "get_agent_status",
            _call_request("get_agent_status", scope, target="agent-001"),
        )
        assert status["observation"]["status"] == "working"
        result = facade.call(
            "get_agent_result",
            _call_request(
                "get_agent_result",
                scope,
                target="agent-001",
                source="visible",
            ),
        )
        assert result["observation"]["read"]["pane_id"] == "pane-1"

        transport.set_agent_status("agent-001", "done")
        done = facade.call(
            "get_agent_status",
            _call_request("get_agent_status", scope, target="agent-001"),
        )
        assert done["observation"]["status"] == "done"
        assert done["verification"] == "unknown"
        assert done["acceptance"] == "not_granted"

        adapter.sync_checkpoint(verification={"result": "failed"})
        failed_done = facade.call(
            "get_agent_status",
            _call_request("get_agent_status", scope, target="agent-001"),
        )
        assert failed_done["observation"]["status"] == "done"
        assert failed_done["verification"] == "failed"
        assert failed_done["acceptance"] == "not_granted"

        transport.fail_next(
            "agent.start",
            code="transport_disconnected",
            uncertain=True,
        )
        uncertain_arguments = dict(spawn_arguments, idempotency_key="uncertain-1", pane_id="pane-3")
        try:
            facade.call("spawn_agent", uncertain_arguments)
        except HerdrAdapterError as error:
            assert error.code == "transport_disconnected"
        else:
            raise AssertionError("uncertain mutation must fail")
        try:
            facade.call("spawn_agent", uncertain_arguments)
        except HerdrAdapterError as error:
            assert error.code == "recovery_required"
        else:
            raise AssertionError("pending mutation must require reconciliation")

        transport.fail_next(
            "agent.prompt",
            code="target_not_found",
            uncertain=False,
        )
        error_arguments = _call_request(
            "send_to_agent",
            scope,
            idempotency_key="target-error",
            target="agent-001",
            text="missing",
        )
        try:
            facade.call("send_to_agent", error_arguments)
        except HerdrAdapterError as error:
            assert error.code == "target_not_found"
        else:
            raise AssertionError("target error must be returned")
        prompt_calls = transport.invocation_counts["agent.prompt"]
        try:
            facade.call("send_to_agent", error_arguments)
        except HerdrAdapterError as error:
            assert error.code == "target_not_found"
        else:
            raise AssertionError("error replay must retain its error")
        assert transport.invocation_counts["agent.prompt"] == prompt_calls

        local = HerdrFacade(
            adapter,
            evidence_dir=root / "local-evidence",
        )
        checkpoint = local.call(
            "checkpoint_task",
            _call_request(
                "checkpoint_task",
                scope,
                idempotency_key="local-checkpoint",
                checkpoint={"state": "active"},
            ),
        )
        assert checkpoint["observation"]["status"] == "persisted"
        memory = local.call(
            "record_agent_memory",
            _call_request(
                "record_agent_memory",
                scope,
                idempotency_key="local-memory",
                kind="constraint",
                memory={"value": "offline-safe"},
            ),
        )
        assert memory["observation"]["kind"] == "constraint"
        resumed = local.call("resume_task", {"scope": scope.as_dict()})
        assert "herdr_transport_unavailable" in resumed["observation"]["gaps"]

        stream_in = io.StringIO(
            "\n".join(
                [
                    "{not-json}",
                    json.dumps({
                        "jsonrpc": "2.0",
                        "id": 10,
                        "method": "initialize",
                        "params": {"protocolVersion": "2025-06-18"},
                    }),
                    json.dumps({"jsonrpc": "2.0", "id": 11, "method": "unknown"}),
                ]
            )
            + "\n"
        )
        stream_out = io.StringIO()
        stream_err = io.StringIO()
        assert McpStdioServer(facade).run(stream_in, stream_out, stream_err) == 0
        output_lines = stream_out.getvalue().splitlines()
        assert len(output_lines) == 3
        for line in output_lines:
            document = json.loads(line)
            assert document["jsonrpc"] == "2.0"
        assert stream_err.getvalue() == ""

        events = store.read_events(scope)
        herdr_events = [event for event in events if event.kind.startswith("herdr_")]
        assert herdr_events
        assert all(event.payload.get("source", {}).get("adapter_id") in {"herdr", "trellis-local"} for event in herdr_events)


def _fixture(root: Path, transport: FakeHerdrTransport | None = None) -> HerdrFacade:
    return HerdrFacade(
        CodexTrellisAdapter(MemoryStore(root / "store"), _scope()),
        transport=transport,
        evidence_dir=root / "evidence",
    )


def _expect_error(
    facade: HerdrFacade,
    code: str,
    tool: str,
    arguments: Mapping[str, Any],
) -> HerdrAdapterError:
    try:
        facade.call(tool, arguments)
    except HerdrAdapterError as error:
        assert error.code == code, (error.code, code)
        return error
    raise AssertionError(f"{tool} must fail with {code}")


def _spawn_arguments() -> dict[str, Any]:
    return {
        "scope": _scope().as_dict(),
        "idempotency_key": "spawn",
        "name": "worker",
        "kind": "test",
        "pane_id": "pane-1",
    }


def _authorization(root: Path) -> None:
    transport = FakeHerdrTransport()
    facade = _fixture(root, transport)
    for field in _scope().as_dict():
        foreign = replace(_scope(), **{field: "foreign"})
        _expect_error(facade, "scope_forbidden", "list_active_agents", {"scope": foreign.as_dict()})
        _expect_error(facade, "scope_forbidden", "spawn_agent", {
            **_spawn_arguments(), "scope": foreign.as_dict(),
        })
        incomplete = _scope().as_dict()
        del incomplete[field]
        _expect_error(facade, "missing_binding", "list_active_agents", {"scope": incomplete})
    _expect_error(facade, "invalid_parameters", "list_active_agents", {
        "scope": {**_scope().as_dict(), "extra": "not-authority"},
    })
    _expect_error(facade, "scope_forbidden", "get_agent_status", {
        "scope": _scope().as_dict(), "target": "foreign",
    })
    _expect_error(facade, "scope_forbidden", "send_to_agent", {
        "scope": _scope().as_dict(), "target": "foreign", "text": "no",
        "idempotency_key": "foreign",
    })
    assert sum(transport.invocation_counts.values()) == 0

    for field in ("task_id", "agent_id", "run_id"):
        unassigned = replace(_scope(), **{field: "__unassigned__"})
        unbound = HerdrFacade(
            CodexTrellisAdapter(MemoryStore(root / field), unassigned),
            transport=transport,
        )
        _expect_error(unbound, "missing_binding", "spawn_agent", {
            **_spawn_arguments(), "scope": unassigned.as_dict(),
        })
        resumed = unbound.call("resume_task", {"scope": unassigned.as_dict()})
        assert resumed["binding"] == "unassigned"
    assert sum(transport.invocation_counts.values()) == 0


def _parameter_validation(root: Path) -> None:
    transport = FakeHerdrTransport()
    facade = _fixture(root, transport)
    scope = _scope().as_dict()
    invalid = [
        ("list_active_agents", {"scope": scope, "checkpoint": {}}),
        ("spawn_agent", {**_spawn_arguments(), "name": "x" * 257}),
        ("spawn_agent", {**_spawn_arguments(), "timeout_ms": True}),
        ("spawn_agent", {**_spawn_arguments(), "timeout_ms": 3000}),
        ("send_to_agent", {
            "scope": scope, "idempotency_key": "bad-wait", "target": "agent-001",
            "text": "continue", "wait": {"timeout_ms": True},
        }),
        ("get_agent_result", {"scope": scope, "target": "agent-001", "source": "visible", "lines": 2001}),
        ("get_agent_result", {"scope": scope, "target": "agent-001", "source": "unsupported"}),
        ("resume_task", {"scope": scope, "max_chars": 255}),
        ("resume_task", {"scope": scope, "max_chars": 20001}),
        ("resume_task", {"scope": scope, "recent_limit": 201}),
        ("checkpoint_task", {"scope": scope, "idempotency_key": "bad-cursor", "checkpoint": {
            "last_semantic_cursor": True,
        }}),
        ("checkpoint_task", {"scope": scope, "idempotency_key": "bad-state", "checkpoint": {
            "state": "approved",
        }}),
    ]
    for tool, arguments in invalid:
        _expect_error(facade, "invalid_parameters", tool, arguments)
    assert sum(transport.invocation_counts.values()) == 0


def _source_and_replay(root: Path) -> None:
    transport = FakeHerdrTransport(output="fixture result")
    facade = _fixture(root, transport)
    started = facade.call("spawn_agent", _spawn_arguments())
    reopened = _fixture(root, transport)
    replayed = reopened.call("spawn_agent", _spawn_arguments())
    assert replayed["replayed"] is True
    assert replayed["evidence"] == started["evidence"]
    assert transport.invocation_counts["agent.start"] == 1
    _expect_error(reopened, "idempotency_conflict", "spawn_agent", {
        **_spawn_arguments(), "pane_id": "pane-2",
    })
    assert transport.invocation_counts["agent.start"] == 1
    scope = _scope().as_dict()
    reopened.call("send_to_agent", {
        "scope": scope, "idempotency_key": "send", "target": "agent-001", "text": "continue",
    })
    reopened.call("get_agent_status", {"scope": scope, "target": "agent-001"})
    reopened.call("get_agent_result", {"scope": scope, "target": "agent-001", "source": "visible"})
    transport.request("agent.start", {"name": "foreign", "kind": "test", "pane_id": "foreign-pane"})
    listed = reopened.call("list_active_agents", {"scope": scope})
    assert [agent["pane_id"] for agent in listed["observation"]["agents"]] == ["pane-1"]
    assert listed["observation"]["filtered_unbound_agents"] == 1
    events = MemoryStore(root / "store").read_events(_scope())
    assert {"herdr_lifecycle", "herdr_message", "herdr_status", "herdr_result"} <= {
        event.kind for event in events
    }
    for event in events:
        assert event.scope.as_dict() == scope
        if event.kind == "herdr_pending":
            continue
        source = event.payload["source"]
        assert source["adapter_id"] == "herdr"
        assert source["adapter_version"] == "0.7.0"
        assert source["event_name"] in {
            "agent.start", "agent.prompt", "agent.list", "agent.get", "agent.read",
        }
        assert event.payload["schema_digest"] == HERDR_SCHEMA_DIGEST
        raw = (root / "evidence" / source["raw_ref"]).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == source["raw_digest"]
        assert json.loads(raw)["scope"] == scope
        assert event.payload["_herdr"]["response"]["evidence"]["correlation_id"]


def _offline_and_done(root: Path) -> None:
    transport = FakeHerdrTransport()
    facade = _fixture(root, transport)
    facade.call("spawn_agent", _spawn_arguments())
    transport.set_agent_status("agent-001", "done")
    scope = _scope().as_dict()
    for verification in ("unknown", "failed"):
        facade.adapter.sync_checkpoint(verification={"result": verification})
        done = facade.call("get_agent_status", {"scope": scope, "target": "agent-001"})
        assert done["observation"]["status"] == "done"
        assert done["verification"] == verification
        assert done["acceptance"] == "not_granted"
        resumed = _fixture(root).call("resume_task", {"scope": scope})
        assert resumed["verification"] == verification
        assert resumed["acceptance"] == "not_granted"
        status_event = [
            event for event in MemoryStore(root / "store").read_events(_scope())
            if event.kind == "herdr_status"
        ][-1]
        assert status_event.payload["_herdr"]["response"]["verification"] == verification
    memory = facade.call("record_agent_memory", {
        "scope": scope, "idempotency_key": "local-memory",
        "kind": "constraint", "memory": {"value": "offline-safe"},
    })
    assert memory["source"]["adapter_id"] == "trellis-local"
    assert memory["observation"]["promotion"] == "not_granted"
    event = next(
        event for event in MemoryStore(root / "store").read_events(_scope())
        if event.event_id == memory["observation"]["memory_event_id"]
    )
    assert event.payload["observation"]["memory"] == {"value": "offline-safe"}
    assert event.payload["authority"] == "observation"
    replayed = _fixture(root).call("record_agent_memory", {
        "scope": scope, "idempotency_key": "local-memory",
        "kind": "constraint", "memory": {"value": "offline-safe"},
    })
    assert replayed["evidence"] == memory["evidence"]
    assert replayed["observation"]["memory_event_id"] == event.event_id


def _failure_recovery(root: Path) -> None:
    scope = _scope().as_dict()
    for code in ("transport_disconnected", "transport_timeout", "interrupted"):
        location = root / code
        transport = FakeHerdrTransport()
        transport.fail_next("agent.start", code=code, uncertain=True)
        facade = _fixture(location, transport)
        failed = _expect_error(facade, code, "spawn_agent", _spawn_arguments())
        assert failed.retryable is False
        assert failed.evidence["durable"] is True
        reopened = _fixture(location, transport)
        _expect_error(reopened, "recovery_required", "spawn_agent", _spawn_arguments())
        assert transport.invocation_counts["agent.start"] == 1
        connected_resume = reopened.call("resume_task", {"scope": scope})
        assert any(gap.startswith("herdr_pending_mutation:") for gap in connected_resume["observation"]["gaps"])
        local = _fixture(location)
        checkpoint = local.call("checkpoint_task", {
            "scope": scope, "idempotency_key": "offline-checkpoint",
            "checkpoint": {"state": "blocked", "verification": {"result": "unknown"}},
        })
        assert checkpoint["evidence"]["durable"] is True
        local.call("record_agent_memory", {
            "scope": scope, "idempotency_key": "offline-memory",
            "memory": {"blocker": code},
        })
        resumed = local.call("resume_task", {"scope": scope})
        assert "herdr_transport_unavailable" in resumed["observation"]["gaps"]
        assert any(gap.startswith("herdr_unknown:") for gap in resumed["observation"]["gaps"])
        assert "reconcile" in resumed["observation"]["reconciliation_action"]
        assert resumed["verification"] == "unknown"
        assert resumed["acceptance"] == "not_granted"
        unknown = MemoryStore(location / "store").read_events(_scope())
        assert any(event.payload.get("transport_outcome") == "unknown" for event in unknown)


def _process_interruption(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    script = """
import json, os, sys
from pathlib import Path
from agent_memory.adapters import CodexTrellisAdapter
from agent_memory.herdr_facade import HerdrFacade
from agent_memory.herdr_transport import FakeHerdrTransport
from agent_memory.store import EventScope, MemoryStore
class InterruptedTransport(FakeHerdrTransport):
    def request(self, method, params, **kwargs):
        os._exit(23)
scope = EventScope("project", "worktree", "task", "session", "agent-001", "run")
adapter = CodexTrellisAdapter(MemoryStore(Path(sys.argv[1]) / "store"), scope)
HerdrFacade(adapter, transport=InterruptedTransport()).call(
    "spawn_agent", json.loads(sys.argv[2]))
"""
    completed = subprocess.run(
        [sys.executable, "-c", script, str(root), json.dumps(_spawn_arguments())],
        capture_output=True, text=True, timeout=15, check=False,
    )
    assert completed.returncode == 23, completed.stderr
    assert completed.stdout == ""
    assert completed.stderr == ""
    transport = FakeHerdrTransport()
    reopened = _fixture(root, transport)
    _expect_error(reopened, "recovery_required", "spawn_agent", _spawn_arguments())
    assert transport.invocation_counts["agent.start"] == 0
    resumed = _fixture(root).call("resume_task", {"scope": _scope().as_dict()})
    assert any(gap.startswith("herdr_pending_mutation:") for gap in resumed["observation"]["gaps"])
    assert resumed["verification"] == "unknown"
    assert resumed["acceptance"] == "not_granted"


class _ForeignReadTransport(FakeHerdrTransport):
    def request(
        self, method: str, params: Mapping[str, Any], *,
        request_id: str | None = None, timeout_ms: int | None = None,
    ) -> Mapping[str, Any]:
        response = dict(super().request(
            method, params, request_id=request_id, timeout_ms=timeout_ms,
        ))
        if method == "agent.read":
            response["read"] = {"pane_id": "foreign-pane", "text": "foreign-private-result"}
        return response


def _response_binding(root: Path) -> None:
    unbound_transport = _ForeignReadTransport()
    unbound_transport.request("agent.start", {
        "name": "worker",
        "kind": "test",
        "pane_id": "pane-1",
    })
    facade = _fixture(root / "unbound", unbound_transport)
    unbound_error = _expect_error(facade, "scope_forbidden", "get_agent_result", {
        "scope": _scope().as_dict(), "target": "agent-001", "source": "visible",
    })
    assert "foreign-private-result" not in json.dumps(unbound_error.to_record())
    transport = _ForeignReadTransport()
    facade = _fixture(root / "bound", transport)
    facade.call("spawn_agent", _spawn_arguments())
    error = _expect_error(facade, "scope_forbidden", "get_agent_result", {
        "scope": _scope().as_dict(), "target": "agent-001", "source": "visible",
    })
    assert "foreign-private-result" not in json.dumps(error.to_record())


def _successful_mutation_pending_resolution(root: Path) -> None:
    transport = FakeHerdrTransport()
    facade = _fixture(root, transport)
    facade.call("spawn_agent", _spawn_arguments())
    facade.call("send_to_agent", {
        "scope": _scope().as_dict(),
        "idempotency_key": "send",
        "target": "agent-001",
        "text": "continue",
    })
    resumed = facade.call("resume_task", {"scope": _scope().as_dict()})
    assert not any(
        gap.startswith("herdr_pending_mutation:")
        for gap in resumed["observation"]["gaps"]
    )
    events = MemoryStore(root / "store").read_events(_scope())
    pending = [event for event in events if event.kind == "herdr_pending"]
    assert pending
    final_markers = [
        event.payload.get("_herdr")
        for event in events
        if isinstance(event.payload, Mapping) and isinstance(event.payload.get("_herdr"), Mapping)
    ]
    assert any(marker.get("pending_storage_key") == "herdr:pending:spawn_agent:spawn" for marker in final_markers)
    assert any(marker.get("pending_storage_key") == "herdr:pending:send_to_agent:send" for marker in final_markers)


def _bounded_evidence(root: Path) -> None:
    facade = HerdrFacade(
        CodexTrellisAdapter(MemoryStore(root / "store"), _scope()),
        evidence_dir=root / "evidence", max_evidence_bytes=1024,
    )
    recorded = facade.call("record_agent_memory", {
        "scope": _scope().as_dict(), "idempotency_key": "bounded-memory",
        "memory": {f"field-{number}": "\\\n" * 8000 for number in range(64)},
    })
    raw = (root / "evidence" / recorded["evidence"]["raw_ref"]).read_bytes()
    assert len(raw) <= 1024, len(raw)
    assert hashlib.sha256(raw).hexdigest() == recorded["evidence"]["raw_digest"]
    assert json.loads(raw)["truncated"] is True
    assert not list((root / "evidence").glob("*.tmp"))


def _stdio_subprocess(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    scope_file = root / "scope.json"
    scope_file.write_text(json.dumps(_scope().as_dict()), encoding="utf-8")
    requests: list[Any] = [
        "{not-json}",
        [],
        {"jsonrpc": "1.0", "id": 1, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": {}, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "initialize", "params": {"protocolVersion": "unsupported"}},
        {"jsonrpc": "2.0", "id": 4, "method": "initialize", "params": {"protocolVersion": MCP_PROTOCOL_VERSION}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 5, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "unknown_tool", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "resume_task", "arguments": []}},
        {"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "resume_task", "arguments": {"scope": _scope().as_dict()}}},
        {"jsonrpc": "2.0", "id": 9, "method": "unknown"},
        {"jsonrpc": "2.0", "method": "unknown_notification"},
    ]
    input_text = "\n".join(
        request if isinstance(request, str) else json.dumps(request) for request in requests
    ) + "\n"
    command = [
        sys.executable, "-m", "agent_memory.herdr_mcp",
        "--store", str(root / "store"), "--scope", str(scope_file),
    ]
    environment = os.environ.copy()
    pythonpath = []
    for entry in environment.get("PYTHONPATH", "").split(os.pathsep):
        if not entry:
            continue
        path = Path(entry)
        pythonpath.append(str(path if path.is_absolute() else (Path.cwd() / path).resolve()))
    environment["PYTHONPATH"] = os.pathsep.join(pythonpath)
    completed = subprocess.run(
        command, input=input_text, capture_output=True, text=True, cwd=root, timeout=15,
        check=False, env=environment,
    )
    (root / "stdin.jsonl").write_text(input_text, encoding="utf-8")
    (root / "stdout.jsonl").write_text(completed.stdout, encoding="utf-8")
    (root / "stderr.txt").write_text(completed.stderr, encoding="utf-8")
    assert completed.returncode == 0, completed.stderr
    assert completed.stderr == ""
    responses = [json.loads(line) for line in completed.stdout.splitlines()]
    assert len(responses) == len(requests) - 2
    assert all(response["jsonrpc"] == "2.0" for response in responses)
    assert responses[0]["error"]["code"] == -32700
    assert responses[1]["error"]["code"] == -32600
    assert responses[3]["id"] is None
    assert responses[3]["error"]["code"] == -32600
    indexed = {
        response["id"]: response
        for response in responses
        if isinstance(response.get("id"), (str, int, float))
        and not isinstance(response.get("id"), bool)
    }
    assert indexed[2]["error"]["data"]["code"] == "not_initialized"
    assert indexed[3]["error"]["data"]["code"] == "unsupported_protocol"
    assert indexed[4]["result"]["protocolVersion"] == MCP_PROTOCOL_VERSION
    assert len(indexed[5]["result"]["tools"]) == 8
    assert indexed[6]["error"]["data"]["code"] == "unknown_tool"
    assert indexed[7]["error"]["data"]["code"] == "invalid_parameters"
    assert indexed[8]["result"]["structuredContent"]["acceptance"] == "not_granted"
    assert indexed[9]["error"]["code"] == -32601
    bad_scope = root / "bad-scope.json"
    bad_scope.write_text("[]", encoding="utf-8")
    failed = subprocess.run(
        [*command[:-1], str(bad_scope)], input="", capture_output=True,
        text=True, cwd=root, timeout=15, check=False, env=environment,
    )
    assert failed.returncode == 2
    assert failed.stdout == ""
    assert "startup failed" in failed.stderr
    assert "Traceback" not in failed.stderr
    (root / "startup-stderr.txt").write_text(failed.stderr, encoding="utf-8")


def _native_contract(root: Path) -> None:
    try:
        NativeHerdrTransport(socket_path="relative.sock", validate=False)
    except TransportError as error:
        assert error.code == "transport_unavailable"
    else:
        raise AssertionError("native transport must require an absolute socket")
    native = NativeHerdrTransport(socket_path=root / "missing.sock", validate=False)
    assert native.mode == "native-experimental"
    try:
        native.request("agent.get", {"target": "missing"})
    except TransportError as error:
        assert error.code == "transport_unavailable"
        assert error.uncertain is False
    else:
        raise AssertionError("missing native socket must be explicit")


def _execute(root: Path) -> dict[str, Any]:
    scenarios = [
        ("baseline-tools-and-jsonrpc", run),
        ("scope-and-authorization", _authorization),
        ("parameter-validation", _parameter_validation),
        ("source-evidence-and-durable-replay", _source_and_replay),
        ("offline-memory-and-done-negative", _offline_and_done),
        ("disconnect-timeout-interruption-recovery", _failure_recovery),
        ("subprocess-interruption-pending-recovery", _process_interruption),
        ("response-target-binding", _response_binding),
        ("successful-mutation-pending-resolution", _successful_mutation_pending_resolution),
        ("bounded-evidence-digests", _bounded_evidence),
        ("mcp-subprocess-protocol-purity", _stdio_subprocess),
        ("native-experimental-contract", _native_contract),
    ]
    completed = []
    for name, scenario in scenarios:
        location = root / name
        location.mkdir(parents=True)
        scenario(location)
        completed.append({"scenario": name, "status": "passed"})
    summary = {
        "status": "passed", "evidence_level": "L1/L2", "native": "experimental",
        "real_herdr_l3": "not_verified", "scenarios": completed, "evidence_dir": str(root),
    }
    manifest = {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*")) if path.is_file()
    }
    (root / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (root / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", type=Path)
    args = parser.parse_args()
    if args.evidence_dir is not None:
        root = args.evidence_dir.resolve()
        root.mkdir(parents=True, exist_ok=False)
        summary = _execute(root)
    else:
        with TemporaryDirectory(prefix="agent-memory-herdr-") as directory:
            summary = _execute(Path(directory))
    print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    main()

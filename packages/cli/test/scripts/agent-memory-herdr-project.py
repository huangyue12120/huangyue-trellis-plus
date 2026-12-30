"""Project MCP binding, read-only diagnostics and receipt-owned child regressions."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Mapping
from unittest.mock import patch

sys.dont_write_bytecode = True

import agent_memory
from agent_memory.herdr_facade import HerdrAdapterError, McpStdioServer
from agent_memory.herdr_project import ProjectHerdrFacade
from agent_memory.herdr_transport import FakeHerdrTransport, TransportError
from agent_memory.runtime import HookSettings


class ModernTransport(FakeHerdrTransport):
    mode = "herdr-core"
    allocates_panes = True

    def __init__(self) -> None:
        super().__init__()
        self.core = "core-one"
        self.probes = 0
        self.children: dict[str, dict[str, Any]] = {}
        self.conflicting = False

    def probe(self) -> dict[str, Any]:
        self.probes += 1
        return {"available": True, "mode": self.mode, "caller_terminal": "not_authenticated"}

    def request(
        self,
        method: str,
        params: Mapping[str, Any],
        *,
        request_id: str | None = None,
        timeout_ms: int | None = None,
    ) -> Mapping[str, Any]:
        self.invocation_counts[method] += 1
        self.calls.append({"method": method, "params": dict(params)})
        failure = self._next_failure(method)
        if failure is not None:
            raise failure
        if method == "agent.start":
            target = f"hc:{self.core}:t{len(self.children) + 1}"
            agent = {"agent_id": target, "pane_id": target, "name": params["name"], "status": "working"}
            self.children[target] = agent
            return {"type": "agent_started", "agent": agent, "status": "working"}
        if method == "agent.list":
            unrelated = [
                {"agent_id": f"hc:{self.core}:other-{index}", "pane_id": f"other-{index}",
                 "name": "worker", "cwd": "unrelated-private-path", "output": "unrelated-private-body"}
                for index in range(90)
            ]
            return {
                "type": "agent_list", "agents": unrelated + list(self.children.values()),
                "unrelated_top_level": "unrelated-private-body",
            }
        target = params["target"]
        if target not in self.children or not target.startswith(f"hc:{self.core}:"):
            raise TransportError("target_not_found", "target is not in this core")
        agent = dict(self.children[target])
        if self.conflicting:
            agent["pane_id"] = "hc:foreign:t1"
        if method == "agent.read":
            return {"type": "pane_read", "read": {**agent, "output": "owned-output"}, "status": "working"}
        return {
            "type": "agent_prompted" if method == "agent.prompt" else "agent_info",
            "agent": agent, "status": "working",
        }


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def project(root: Path) -> dict[str, Any]:
    config = {
        "schema_version": 1, "enabled": True, "project_id": "project",
        "worktree_id": "worktree", "store": ".agent-memory", "sessions": {},
    }
    write_json(root / ".codex/agent-memory.json", config)
    write_json(root / ".trellis/optional-features.json", {
        "schema_version": 1, "agent_memory": {"enabled": True}, "herdr_mcp": {"enabled": True},
    })
    scripts = Path(agent_memory.__file__).resolve().parent.parent
    shutil.copytree(scripts / "common", root / ".trellis/scripts/common", ignore=shutil.ignore_patterns("__pycache__"))
    return config


def bind(root: Path, config: dict[str, Any], task: str = "task-one", session: str = "thread-one") -> None:
    directory = root / ".trellis/tasks" / task
    write_json(directory / "task.json", {"id": task})
    (directory / "prd.md").write_text("# Fixture task", encoding="utf-8")
    config["sessions"][session] = {"task_path": f".trellis/tasks/{task}"}
    write_json(root / ".codex/agent-memory.json", config)


def expect_error(facade: ProjectHerdrFacade, code: str, tool: str, arguments: dict[str, Any]) -> HerdrAdapterError:
    try:
        facade.call(tool, arguments)
    except HerdrAdapterError as error:
        assert error.code == code, (error.code, code)
        return error
    raise AssertionError(f"{tool} must reject with {code}")


def readonly_and_dynamic(root: Path) -> None:
    config = project(root)
    transport = ModernTransport()
    facade = ProjectHerdrFacade(root, transport=transport, session_id="thread-one")
    before = sorted(str(path.relative_to(root)) for path in root.rglob("*"))
    diagnostic = facade.call("diagnose", {})
    assert diagnostic["binding"]["state"] == "missing"
    assert diagnostic["backend"]["state"] == "reachable"
    assert diagnostic["caller"]["origin"] == "unverified"
    assert diagnostic["acceptance"] == "not_granted"
    assert before == sorted(str(path.relative_to(root)) for path in root.rglob("*"))
    error = expect_error(facade, "missing_binding", "resume_task", {})
    assert "task.py" in error.evidence["next_actions"][0]
    assert not (root / ".agent-memory").exists()
    bind(root, config)
    first = facade.call("resume_task", {})
    assert first["scope"]["session_id"] == "thread-one"
    assert first["scope"]["task_id"] == "task-one"
    for field in first["scope"]:
        supplied = {**first["scope"], field: "foreign"}
        expect_error(facade, "scope_forbidden", "resume_task", {"scope": supplied})
    bind(root, config, "task-two")
    assert facade.call("resume_task", {})["scope"]["task_id"] == "task-two"
    (root / ".trellis/tasks/task-two/prd.md").unlink()
    expect_error(facade, "invalid_configuration", "resume_task", {})
    bind(root, config, "task-two")
    with patch.dict(os.environ, {"HC_SESSION": "../invalid"}):
        offline = ProjectHerdrFacade(root, session_id="thread-one")
        assert offline.call("checkpoint_task", {
            "idempotency_key": "checkpoint", "checkpoint": {"state": "active"},
        })["ok"]
        assert offline.call("record_agent_memory", {
            "idempotency_key": "memory", "memory": {"value": "local-only"},
        })["ok"]
        assert offline.call("resume_task", {})["ok"]
    write_json(root / ".trellis/optional-features.json", {"herdr_mcp": {"enabled": False}})
    expect_error(facade, "feature_disabled", "resume_task", {})
    assert facade.call("diagnose", {})["backend"]["state"] == "disabled"


def owned_children(root: Path) -> None:
    config = project(root)
    bind(root, config)
    transport = ModernTransport()
    facade = ProjectHerdrFacade(root, transport=transport, session_id="thread-one")
    spawn = {"idempotency_key": "spawn", "name": "worker", "kind": "codex"}
    started = facade.call("spawn_agent", spawn)
    target = started["observation"]["agent"]["agent_id"]
    assert started["runtime_notice"]["owner_binding"] == "confirmed"
    assert started["runtime_notice"]["child_session_binding"] == "not_observed"
    reopened = ProjectHerdrFacade(root, transport=transport, session_id="thread-one")
    assert reopened.call("spawn_agent", spawn)["replayed"]
    assert transport.invocation_counts["agent.start"] == 1
    listed = reopened.call("list_active_agents", {})["observation"]
    assert [item["agent_id"] for item in listed["agents"]] == [target]
    assert listed["filtered_unbound_agents"] == 90
    assert reopened.call("get_agent_status", {"target": target})["ok"]
    assert reopened.call("send_to_agent", {
        "target": target, "text": "continue", "idempotency_key": "send",
    })["ok"]
    assert reopened.call("get_agent_result", {"target": target, "source": "visible"})["ok"]
    expect_error(reopened, "scope_forbidden", "get_agent_status", {"target": "hc:core-one:other-1"})
    transport.conflicting = True
    expect_error(reopened, "scope_forbidden", "get_agent_status", {"target": target})
    transport.conflicting = False
    transport.core = "core-two"
    expect_error(reopened, "target_not_found", "get_agent_status", {"target": target})
    transport.core = "core-one"
    for path in (root / ".agent-memory").rglob("*"):
        if path.is_file() and path.suffix in {".json", ".jsonl"}:
            contents = path.read_text(encoding="utf-8")
            assert "unrelated-private-body" not in contents
            assert "unrelated-private-path" not in contents
    bind(root, config, "task-other")
    expect_error(reopened, "missing_binding", "get_agent_status", {"target": target})
    bind(root, config)
    transport.fail_next("agent.start", uncertain=True)
    uncertain = {**spawn, "idempotency_key": "uncertain"}
    expect_error(reopened, "transport_disconnected", "spawn_agent", uncertain)
    expect_error(reopened, "recovery_required", "spawn_agent", uncertain)
    assert transport.invocation_counts["agent.start"] == 2
    assert any("herdr_pending_mutation" in gap for gap in reopened.call("resume_task", {})["observation"]["gaps"])


def host_metadata(root: Path) -> None:
    config = project(root)
    bind(root, config, "task-one", "thread-one")
    bind(root, config, "task-two", "thread-two")
    facade = ProjectHerdrFacade(root, auto_transport=False)
    server = McpStdioServer(facade)
    server.handle({
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18"},
    })

    def request(metadata: Any = None, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        response = server.handle({
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": "resume_task", "arguments": arguments or {}, "_meta": metadata},
        })
        assert response is not None
        return response

    with patch.dict(os.environ, {"CODEX_THREAD_ID": "thread-one", "HC_TERMINAL_ID": "stale"}):
        assert request()["error"]["data"]["code"] == "missing_binding"
        assert request({"sessionId": "thread-one"})["error"]["data"]["code"] == "missing_binding"
        assert request({"threadId": ["thread-one"]})["error"]["data"]["code"] == "missing_binding"
        assert request({"threadId": "thread-one"})["result"]["structuredContent"]["scope"]["task_id"] == "task-one"
        assert request({"threadId": "thread-two"})["result"]["structuredContent"]["scope"]["task_id"] == "task-two"
        assert request({"threadId": "thread-one"}, {"threadId": "thread-two"})["error"]["data"]["code"] == "invalid_parameters"
        foreign = HookSettings.load(root).scope("thread-two", "thread-two", "task-two").as_dict()
        assert request({"threadId": "thread-one"}, {"scope": foreign})["error"]["data"]["code"] == "scope_forbidden"
        assert request()["error"]["data"]["code"] == "missing_binding"


def subprocess_boundary(root: Path) -> None:
    config = project(root)
    bind(root, config)
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "diagnose", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {
            "name": "resume_task", "arguments": {}, "_meta": {"threadId": "thread-one"},
        }},
    ]
    result = subprocess.run(
        [sys.executable, "-m", "agent_memory.herdr_mcp", "--project-root", str(root), "--transport", "disabled"],
        cwd=root.parent, env={
            **os.environ, "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": str(Path(agent_memory.__file__).resolve().parent.parent),
        },
        input="\n".join(json.dumps(request) for request in requests) + "\n",
        text=True, capture_output=True, timeout=15, check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    responses = [json.loads(line) for line in result.stdout.splitlines()]
    assert len(responses) == 4
    tools = responses[1]["result"]["tools"]
    assert len(tools) == 9
    assert "scope" not in tools[0]["inputSchema"]["required"]
    assert "pane_id" not in tools[0]["inputSchema"]["required"]
    assert responses[2]["result"]["structuredContent"]["binding"]["state"] == "missing"
    assert responses[3]["result"]["structuredContent"]["scope"]["session_id"] == "thread-one"


def run() -> None:
    scenarios = (readonly_and_dynamic, owned_children, host_metadata, subprocess_boundary)
    with TemporaryDirectory(prefix="trellis-herdr-project-") as directory:
        for scenario in scenarios:
            scenario(Path(directory) / scenario.__name__)
    print(json.dumps({"status": "passed", "scenarios": [scenario.__name__ for scenario in scenarios]}))


if __name__ == "__main__":
    run()

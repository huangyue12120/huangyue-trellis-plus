"""Synthetic host stimuli against an installed candidate, never live-host proof."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from agent_memory.workflow_trace import TraceSpan, WorkflowTrace, body_hash


def run(project: Path, store: Path) -> dict[str, Any]:
    fixture_root = Path(os.environ["AGENT_MEMORY_CANDIDATE_FIXTURE_ROOT"]).resolve()
    assert project.parent == fixture_root == store.parent
    assert project.name == "project" and store.name == "memory-store"
    assert (project / ".git").is_dir() and not store.exists()
    scenarios: list[dict[str, Any]] = []
    commands: list[dict[str, Any]] = []

    def invoke(identifier: str, arguments: list[str], *, payload: Any = None,
               expected: int = 0, environment: dict[str, str] | None = None) -> str:
        started = time.monotonic()
        result = subprocess.run(
            [sys.executable, *arguments], cwd=project,
            env={**os.environ, **(environment or {})},
            input=json.dumps(payload) if payload is not None else None,
            capture_output=True, encoding="utf8", timeout=30, check=False,
        )
        commands.append({
            "id": identifier, "executable": Path(sys.executable).name, "argv_sha256": body_hash(arguments),
            "exit_code": result.returncode, "expected_exit_code": expected,
            "stdout_sha256": hashlib.sha256(result.stdout.encode()).hexdigest(),
            "stderr_sha256": hashlib.sha256(result.stderr.encode()).hexdigest(),
            "stdout_bytes": len(result.stdout.encode()), "stderr_bytes": len(result.stderr.encode()),
            "duration_ms": round((time.monotonic() - started) * 1000), "process_error": None, "source": "synthetic",
        })
        if result.returncode != expected:
            raise AssertionError(f"{identifier}: unexpected exit {result.returncode}")
        scenarios.append({"id": identifier, "status": "passed", "source": "synthetic"})
        return result.stdout

    task_script = str(project / ".trellis/scripts/task.py")
    invoke("task_create", [task_script, "create", "Synthetic observability task", "--slug",
                          "dev-observability", "--description", "Synthetic isolated workflow",
                          "--assignee", "synthetic-dev", "--no-start"])
    task_paths = list((project / ".trellis/tasks").glob("*-dev-observability"))
    assert len(task_paths) == 1
    task = task_paths[0]
    invoke("task_start", [task_script, "start", str(task), "--allow-empty-context"])
    invoke("task_current", [task_script, "current", "--json"])
    task_id = json.loads((task / "task.json").read_text(encoding="utf8"))["id"]
    os.environ["AGENT_MEMORY_TRACE_TASK_ID"] = task_id
    memory = ["-m", "agent_memory", "--store", str(store)]
    config_path = project / ".codex/agent-memory.json"
    existing = json.loads(config_path.read_text(encoding="utf8")) if config_path.exists() else None
    if existing:
        assert not existing.get("sessions") and not (project / ".agent-memory").exists()
        config_path.rename(fixture_root / "baseline-project-memory-config.json")
    invoke("memory_install", [*memory, "install", "--worktree-root", str(project),
                             "--project-id", "synthetic-project", "--worktree-id", "synthetic-worktree"])
    project_identity = json.loads((project / ".trellis/project.json").read_text(encoding="utf8"))
    project_identity["project_id"] = "synthetic-project"
    (project / ".trellis/project.json").write_text(json.dumps(project_identity, indent=2) + "\n", encoding="utf8")
    config = json.loads(config_path.read_text(encoding="utf8"))
    config["sessions"] = {"synthetic-session": {"task_path": str(task.relative_to(project))}}
    config_path.write_text(json.dumps(config), encoding="utf8")
    scope = {
        "project_id": "synthetic-project", "worktree_id": "synthetic-worktree",
        "task_id": task_id, "session_id": "synthetic-session",
        "agent_id": "synthetic-session", "run_id": "synthetic-session",
    }
    scope_path = store.parent / "synthetic-scope.json"
    scope_path.write_text(json.dumps(scope), encoding="utf8")
    scoped = [*memory, "--scope", str(scope_path)]
    with TraceSpan("skill", "skill.invoke", source="synthetic"):
        for index, name in enumerate((
            "SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse",
            "PreCompact", "PostCompact", "SubagentStart", "SubagentStop", "Stop", "SessionEnd",
        )):
            envelope = {
                "hook_event_name": name, "session_id": "synthetic-session",
                "event_id": f"synthetic-hook-{index}", "cwd": str(project),
                "tool_use_id": f"synthetic-tool-{index}", "tool_name": "Bash",
                "tool_input": {"command": "PRIVATE_SYNTHETIC_BODY_DO_NOT_EXPORT"},
                "prompt": "PRIVATE_SYNTHETIC_BODY_DO_NOT_EXPORT",
                "source": "resume" if name == "SessionStart" else "unknown", "trigger": "manual",
            }
            if name.startswith("Subagent"):
                envelope.update({"agent_id": "synthetic-child", "parent_agent_id": "synthetic-session"})
            if name == "PostToolUse":
                envelope["tool_response"] = {"exit_code": 0}
            invoke(f"hook_{name}", [str(project / ".codex/hooks/agent-memory.py")], payload=envelope)
    invoke("memory_capture", [*scoped, "capture", "--key", "synthetic-manual", "--kind", "task_memory"],
           payload={"source": "manual", "actor": "user",
                    "semantic_action": {"type": "constraint", "value": "PRIVATE_SYNTHETIC_BODY_DO_NOT_EXPORT"}})
    invoke("memory_sync", [*scoped, "sync"])
    invoke("memory_semantic", [*scoped, "semantic"])
    invoke("memory_checkpoint", [*scoped, "checkpoint"], payload={})
    recovered = invoke("memory_recover_reopened", [*scoped, "recover"])
    assert recovered.strip()
    invoke("tool_nonzero", ["-m", "agent_memory.workflow_trace", "--store",
                           os.environ["AGENT_MEMORY_TRACE_STORE"], "run", "--component", "tool",
                           "--operation", "tool.invoke", "--source", "synthetic", "--",
                           sys.executable, "-c", "raise SystemExit(2)"], expected=2)
    with TraceSpan("tool", "tool.invoke", source="synthetic", attempt=2):
        invoke("tool_retry", ["-c", "raise SystemExit(0)"])
    invoke("agent_timeout", ["-m", "agent_memory.workflow_trace", "--store",
                            os.environ["AGENT_MEMORY_TRACE_STORE"], "run", "--component", "agent",
                            "--operation", "agent.invoke", "--source", "synthetic", "--timeout", "0.05",
                            "--", sys.executable, "-c", "import time; time.sleep(10)"], expected=1)
    invoke("missing_terminal", ["-c", "from agent_memory.workflow_trace import TraceSpan; import os; "
                               "TraceSpan('agent', 'agent.invoke', source='synthetic'); os._exit(3)"], expected=3)
    trace = WorkflowTrace.from_environment()
    assert trace is not None
    for component in ("hook", "skill", "tool", "agent", "compact"):
        assert trace.emit(component, "host.boundary", "unknown", event_kind="observation",
                          source="host_unavailable", reason_code="host_unavailable")
        scenarios.append({"id": f"live_host_{component}", "status": "unknown", "source": "host_unavailable"})
    diagnostics = json.loads(invoke("hook_diagnostics", [*memory, "diagnostics", "--worktree-root", str(project)]))
    assert diagnostics["invocations"]
    ledger = store / "events.jsonl"
    return {
        "schema_version": 1, "source": "synthetic", "scenarios": scenarios, "commands": commands,
        "memory_ledger": {"sha256": hashlib.sha256(ledger.read_bytes()).hexdigest(), "bytes": ledger.stat().st_size},
        "limitations": [
            "Hook envelopes, prompts and skill invocations are synthetic; local runtime stages are observed.",
            "No live host delivery, trust, actual compaction or real agent dispatch is asserted.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--store", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    arguments = parser.parse_args()
    result = run(arguments.project.resolve(), arguments.store.resolve())
    arguments.output.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()

import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

const SCRIPTS = path.resolve(__dirname, "../../src/templates/trellis/scripts");
const WRAPPER = path.resolve(__dirname, "../../src/templates/codex/hooks/agent-memory.py");
const PYTHON = process.platform === "win32" ? "python" : "python3";

describe("AgentMemory portable Python runtime", () => {
  let tmpDir: string;

  beforeEach(() => {
    tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "trellis-memory-runtime-"));
  });

  afterEach(() => {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  });

  function runPython(source: string): void {
    const result = spawnSync(PYTHON, ["-c", source, tmpDir], {
      encoding: "utf-8",
      env: { ...process.env, PYTHONPATH: SCRIPTS },
    });
    expect(result.stderr).toBe("");
    expect(result.status).toBe(0);
  }

  it("#1 Windows imports avoid fcntl and acquire/release one-byte locks even on failure", () => {
    runPython(`
import builtins
import importlib.util
import os
import sys
import agent_memory.store
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

calls = []
windows = SimpleNamespace(
    LK_LOCK=1,
    LK_UNLCK=2,
    locking=lambda descriptor, mode, length: calls.append((mode, length)),
)
original_import = builtins.__import__
def platform_import(name, *args, **kwargs):
    if name == "fcntl":
        raise AssertionError("Windows must not import fcntl")
    return original_import(name, *args, **kwargs)

source = Path(os.environ["PYTHONPATH"]) / "agent_memory" / "store.py"
spec = importlib.util.spec_from_file_location("windows_memory_store", source)
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
with patch.dict(sys.modules, {"msvcrt": windows}), patch.object(os, "name", "nt"), patch.object(builtins, "__import__", platform_import):
    spec.loader.exec_module(module)
module.os = SimpleNamespace(name="nt", SEEK_END=os.SEEK_END)
store = module.MemoryStore(Path(sys.argv[1]) / "memory")
calls.clear()
try:
    with store.transaction():
        with store.transaction():
            raise RuntimeError("interrupted")
except RuntimeError:
    pass
assert calls == [(windows.LK_LOCK, 1), (windows.LK_UNLCK, 1)], calls
assert (store.root / ".store.lock").read_bytes() == b"\\0"
module._sync_directory(store.root)
`);
  });

  it("#2 the installed wrapper resolves its own project from another working directory", () => {
    const project = path.join(tmpDir, "project with spaces");
    const hooks = path.join(project, ".codex/hooks");
    fs.mkdirSync(hooks, { recursive: true });
    fs.cpSync(SCRIPTS, path.join(project, ".trellis/scripts"), { recursive: true });
    const wrapper = path.join(hooks, "agent-memory.py");
    fs.copyFileSync(WRAPPER, wrapper);
    fs.writeFileSync(path.join(project, ".codex/agent-memory.json"), JSON.stringify({
      schema_version: 1,
      project_id: "explicit-project",
      worktree_id: "explicit-worktree",
      store: ".agent-memory",
      sessions: {},
    }));
    fs.mkdirSync(path.join(project, ".trellis/tasks/recent-task"), { recursive: true });
    fs.writeFileSync(path.join(project, ".trellis/tasks/recent-task/task.json"), '{"id":"recent-task"}');
    fs.writeFileSync(path.join(project, ".trellis/tasks/recent-task/prd.md"), "Unbound task");

    const result = spawnSync(PYTHON, [wrapper], {
      cwd: tmpDir,
      encoding: "utf-8",
      env: { ...process.env, AGENT_MEMORY_STORE: "" },
      input: JSON.stringify({
        hook_event_name: "SessionStart",
        source: "startup",
        session_id: "unbound-session",
        event_id: "start-1",
        cwd: project,
      }),
    });

    expect(result.status, result.stderr).toBe(0);
    expect(result.stderr).toContain("no explicit task");
    const output = JSON.parse(result.stdout) as {
      hookSpecificOutput: { additionalContext: string };
    };
    expect(output.hookSpecificOutput.additionalContext).toContain("task_binding_missing");
    const records = fs.readFileSync(path.join(project, ".agent-memory/events.jsonl"), "utf-8")
      .trim().split("\n").map((line) => JSON.parse(line) as {
        scope: { task_id: string; project_id: string; worktree_id: string };
      });
    expect(records.length).toBeGreaterThan(0);
    for (const record of records) {
      expect(record.scope).toMatchObject({
        project_id: "explicit-project",
        worktree_id: "explicit-worktree",
        task_id: "__unassigned__",
      });
    }
    expect(fs.existsSync(path.join(tmpDir, ".agent-memory"))).toBe(false);
  });
});

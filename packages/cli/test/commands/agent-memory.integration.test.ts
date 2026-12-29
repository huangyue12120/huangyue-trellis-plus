import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("figlet", () => ({
  default: { textSync: vi.fn(() => "TRELLIS") },
}));

vi.mock("inquirer", () => ({
  default: { prompt: vi.fn().mockResolvedValue({ proceed: true }) },
}));

vi.mock("node:child_process", () => ({
  execSync: vi.fn().mockImplementation((command: string) => {
    const python = process.platform === "win32" ? "python" : "python3";
    return command === `${python} --version` ? "Python 3.11.12" : "";
  }),
}));

import { init } from "../../src/commands/init.js";
import { update } from "../../src/commands/update.js";
import { uninstall } from "../../src/commands/uninstall.js";
import { configureCodex } from "../../src/configurators/codex.js";
import { setWriteMode } from "../../src/utils/file-writer.js";
import { loadHashes } from "../../src/utils/template-hash.js";

interface MemoryConfig {
  project_id: string;
  worktree_id: string;
  enabled: boolean;
  sessions: Record<string, unknown>;
}

interface HookGroup {
  matcher?: string;
  hooks: { type: string; command: string }[];
}

interface HooksConfig {
  custom?: string;
  hooks: Record<string, HookGroup[]>;
}

describe("AgentMemory lifecycle integration", () => {
  let tmpDir: string;

  function write(relativePath: string, content: string): void {
    const target = path.join(tmpDir, relativePath);
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.writeFileSync(target, content);
  }

  function read(relativePath: string): string {
    return fs.readFileSync(path.join(tmpDir, relativePath), "utf-8");
  }

  function memoryConfig(): MemoryConfig {
    return JSON.parse(read(".codex/agent-memory.json")) as MemoryConfig;
  }

  beforeEach(() => {
    tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "trellis-memory-lifecycle-"));
    vi.spyOn(process, "cwd").mockReturnValue(tmpDir);
    vi.spyOn(console, "log").mockImplementation(vi.fn());
    vi.spyOn(console, "error").mockImplementation(vi.fn());
  });

  afterEach(() => {
    setWriteMode("ask");
    vi.restoreAllMocks();
    fs.rmSync(tmpDir, { recursive: true, force: true });
  });

  it("#1 Codex init installs explicit identity, portable runtime and hooks together", async () => {
    await init({ yes: true, codex: true, force: true });

    const project = JSON.parse(read(".trellis/project.json")) as {
      project_id: string;
    };
    const config = memoryConfig();
    const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
    expect(config.project_id).toMatch(uuid);
    expect(config.worktree_id).toMatch(uuid);
    expect(config.project_id).toBe(project.project_id);
    expect(config.sessions).toEqual({});
    expect(read(".trellis/scripts/agent_memory/store.py")).toContain("class MemoryStore");
    expect(read(".codex/hooks/agent-memory.py")).toContain('root / ".trellis" / "scripts"');
    expect(read(".gitignore")).toContain("/.agent-memory/");
    const hashes = loadHashes(tmpDir);
    expect(hashes).toHaveProperty(".trellis/project.json");
    expect(hashes).toHaveProperty(".codex/agent-memory.json");
    expect(hashes).toHaveProperty(".trellis/scripts/agent_memory/runtime.py");
  });

  it("#2 non-Codex init still establishes project identity without Codex config", async () => {
    await init({ yes: true, claude: true, force: true });

    expect(JSON.parse(read(".trellis/project.json"))).toHaveProperty("project_id");
    expect(fs.existsSync(path.join(tmpDir, ".codex/agent-memory.json"))).toBe(false);
  });

  it("#3 explicit memory opt-out and update preserve identities, session bindings and user hook handlers", async () => {
    await init({ yes: true, codex: true, force: true, memory: true });
    const config = memoryConfig();
    config.enabled = false;
    config.sessions = { "session-a": { task_id: "task-a" } };
    write(".codex/agent-memory.json", JSON.stringify(config));
    const hooks = JSON.parse(read(".codex/hooks.json")) as HooksConfig;
    hooks.custom = "user-owned";
    const userHandler = { type: "command", command: "echo user-hook" };
    hooks.hooks.SessionStart.push({ matcher: "user-matcher", hooks: [userHandler] });
    write(".codex/hooks.json", JSON.stringify(hooks));

    await init({ yes: true, codex: true, force: true, noMemory: true });
    await update({ force: true });

    expect(memoryConfig()).toEqual(config);
    const after = JSON.parse(read(".codex/hooks.json")) as HooksConfig;
    expect(after.custom).toBe("user-owned");
    expect(after.hooks.SessionStart).toContainEqual({
      matcher: "user-matcher",
      hooks: [userHandler],
    });
    const memoryHandlers = after.hooks.SessionStart.flatMap((group) =>
      group.hooks.filter((handler) => handler.command.includes("agent-memory.py")),
    );
    expect(memoryHandlers).toHaveLength(0);
  });

  it.each(["skip", "append"] as const)("#4 %s mode retains existing memory config and hooks", async (mode) => {
    await init({ yes: true, codex: true, force: true });
    const hooks = JSON.stringify({ custom: "keep", hooks: {} });
    write(".codex/hooks.json", hooks);
    const configBefore = read(".codex/agent-memory.json");
    setWriteMode(mode);

    await configureCodex(tmpDir);

    expect(read(".codex/hooks.json")).toBe(hooks);
    expect(read(".codex/agent-memory.json")).toBe(configBefore);
  });

  it("#5 uninstall retains tasks, specs, journals, config and memory bytes while removing runtime hooks", async () => {
    await init({ yes: true, codex: true, force: true });
    const preserved = new Map([
      [".trellis/tasks/task-a/prd.md", "task requirements"],
      [".trellis/spec/custom.md", "project convention"],
      [".trellis/workspace/alice/journal.md", "journal"],
      [".trellis/project.json", read(".trellis/project.json")],
      [".trellis/config.yaml", read(".trellis/config.yaml")],
      [".trellis/custom-state.json", '{"user":"data"}'],
      [".codex/agent-memory.json", read(".codex/agent-memory.json")],
      [".agent-memory/events.jsonl", '{"kind":"observation"}\n'],
    ]);
    for (const [relativePath, content] of preserved) write(relativePath, content);
    const hooks = JSON.parse(read(".codex/hooks.json")) as HooksConfig;
    const userHandler = { type: "command", command: "echo user-hook" };
    hooks.hooks.SessionStart.push({ hooks: [userHandler] });
    write(".codex/hooks.json", JSON.stringify(hooks));

    await uninstall({ yes: true });
    await uninstall({ yes: true });

    for (const [relativePath, content] of preserved) {
      expect(read(relativePath)).toBe(content);
    }
    expect(fs.existsSync(path.join(tmpDir, ".trellis/scripts/agent_memory"))).toBe(false);
    expect(fs.existsSync(path.join(tmpDir, ".codex/hooks/agent-memory.py"))).toBe(false);
    const after = JSON.parse(read(".codex/hooks.json")) as HooksConfig;
    expect(after.hooks.SessionStart).toEqual([{ hooks: [userHandler] }]);
    expect(read(".codex/hooks.json")).not.toContain("agent-memory.py");
  });

  it("#6 rejects inconsistent project identity without reassigning the memory config", async () => {
    await init({ yes: true, codex: true, force: true });
    const previous = read(".codex/agent-memory.json");
    write(".trellis/project.json", JSON.stringify({
      schema_version: 1,
      project_id: "another-project",
    }));
    await expect(configureCodex(tmpDir)).rejects.toThrow("identity mismatch");
    expect(read(".codex/agent-memory.json")).toBe(previous);
  });
});

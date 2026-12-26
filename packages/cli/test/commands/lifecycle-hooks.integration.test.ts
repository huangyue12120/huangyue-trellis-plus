import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { disable, enable } from "../../src/commands/lifecycle.js";
import { writeDistributionIdentity } from "../../src/utils/distribution.js";

const templates = path.resolve(__dirname, "../../src/templates");
const pythonAvailable = spawnSync("python3", ["--version"]).status === 0;

describe.skipIf(!pythonAvailable)("project-level hook disable", () => {
  let cwd: string;

  beforeEach(() => {
    cwd = fs.mkdtempSync(path.join(os.tmpdir(), "trellis-hook-lifecycle-"));
    fs.mkdirSync(path.join(cwd, ".trellis", "scripts"), { recursive: true });
    fs.cpSync(
      path.join(templates, "trellis", "scripts"),
      path.join(cwd, ".trellis", "scripts"),
      { recursive: true },
    );
    writeDistributionIdentity(cwd);
    fs.writeFileSync(path.join(cwd, ".trellis", ".version"), "1.0.0\n");
    fs.writeFileSync(
      path.join(cwd, ".trellis", "workflow.md"),
      "# Workflow\n\n## Phase Index\n\n[workflow-state:no_task]\nSelect a task.\n[/workflow-state:no_task]\n\n## Phase 1: Plan\n",
    );
    fs.mkdirSync(path.join(cwd, ".codex", "hooks"), { recursive: true });
    fs.copyFileSync(
      path.join(templates, "codex", "hooks", "agent-memory.py"),
      path.join(cwd, ".codex", "hooks", "agent-memory.py"),
    );
    fs.writeFileSync(
      path.join(cwd, ".codex", "agent-memory.json"),
      JSON.stringify({
        schema_version: 1,
        project_id: "fixture-project",
        worktree_id: "fixture-worktree",
        store: ".agent-memory",
        enabled: true,
      }),
    );
    vi.spyOn(console, "log").mockImplementation(() => undefined);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    fs.rmSync(cwd, { recursive: true, force: true });
  });

  function runHook(
    script: string,
    event: string,
  ): Promise<{
    status: number | null;
    signal: NodeJS.Signals | null;
    stdout: string;
    stderr: string;
    error?: Error;
  }> {
    return new Promise((resolve) => {
      const child = spawn("python3", [script], {
        cwd,
        env: {
          ...process.env,
          PYTHONDONTWRITEBYTECODE: "1",
          TRELLIS_HOOKS: "1",
          TRELLIS_DISABLE_HOOKS: "0",
          CODEX_NON_INTERACTIVE: "0",
          CLAUDE_PROJECT_DIR: cwd,
          AGENT_MEMORY_STORE: path.join(cwd, ".agent-memory"),
        },
      });
      let stdout = "";
      let stderr = "";
      let settled = false;
      const finish = (result: {
        status: number | null;
        signal: NodeJS.Signals | null;
        stdout: string;
        stderr: string;
        error?: Error;
      }) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        resolve(result);
      };
      const timer = setTimeout(() => {
        child.kill("SIGTERM");
        finish({
          status: null,
          signal: "SIGTERM",
          stdout,
          stderr,
          error: new Error("hook process timed out after 10 seconds"),
        });
      }, 10_000);

      child.stdout.setEncoding("utf-8");
      child.stderr.setEncoding("utf-8");
      child.stdout.on("data", (chunk: string) => {
        stdout += chunk;
      });
      child.stderr.on("data", (chunk: string) => {
        stderr += chunk;
      });
      child.on("error", (error) => {
        finish({ status: null, signal: null, stdout, stderr, error });
      });
      child.on("close", (status, signal) => {
        finish({ status, signal, stdout, stderr });
      });
      child.stdin.end(
        JSON.stringify({
          cwd,
          hook_event_name: event,
          session_id: "fixture-session",
          prompt: "continue",
          agent_type: "trellis-research",
          tool_input: { command: "python3 .trellis/scripts/task.py list" },
        }),
      );
    });
  }

  it.each([
    ["codex/hooks/session-start.py", "SessionStart"],
    ["shared-hooks/session-start.py", "SessionStart"],
    ["shared-hooks/inject-workflow-state.py", "UserPromptSubmit"],
    ["shared-hooks/inject-subagent-context.py", "SubagentStart"],
    ["shared-hooks/inject-shell-session-context.py", "PreToolUse"],
  ])(
    "suppresses %s without rewriting user configuration",
    async (relativePath, event) => {
      const configPath = path.join(cwd, ".codex", "agent-memory.json");
      const config = fs.readFileSync(configPath);
      disable(cwd);

      const result = await runHook(path.join(templates, relativePath), event);

      expect(result.status, String(result.stderr)).toBe(0);
      expect(result.stdout).toBe("");
      expect(fs.readFileSync(configPath)).toEqual(config);
      expect(fs.existsSync(path.join(cwd, ".agent-memory"))).toBe(false);
    },
  );

  it("keeps automatic memory hooks from creating an event store", async () => {
    disable(cwd);

    const result = await runHook(
      path.join(cwd, ".codex", "hooks", "agent-memory.py"),
      "SessionStart",
    );

    expect(result.status, String(result.stderr)).toBe(0);
    expect(result.stdout).toBe("");
    expect(fs.existsSync(path.join(cwd, ".agent-memory"))).toBe(false);
  });

  it("restores SessionStart output after enable", async () => {
    disable(cwd);
    enable(cwd);

    const result = await runHook(
      path.join(templates, "codex", "hooks", "session-start.py"),
      "SessionStart",
    );

    expect(result.status, String(result.stderr)).toBe(0);
    expect(JSON.parse(String(result.stdout))).toMatchObject({
      hookSpecificOutput: { hookEventName: "SessionStart" },
    });
  });
});

/**
 * Binding and archive-boundary regressions for the shipped Trellis scripts.
 */

import { afterEach, describe, expect, it } from "vitest";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const TEMPLATE_SCRIPTS = path.resolve(
  __dirname,
  "../../src/templates/trellis/scripts",
);

function taskPath(repo: string, name: string): string {
  return path.join(repo, ".trellis", "tasks", name);
}

function writeTask(
  repo: string,
  name: string,
  status: string,
  extra: Record<string, unknown> = {},
): void {
  const dir = taskPath(repo, name);
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(
    path.join(dir, "task.json"),
    `${JSON.stringify({
      id: name,
      name,
      title: name,
      status,
      children: [],
      ...extra,
    })}\n`,
  );
}

function runTask(
  repo: string,
  args: string[],
  contextId?: string,
): ReturnType<typeof spawnSync> {
  const environment = Object.fromEntries(
    Object.entries(process.env).filter(
      ([key]) =>
        !/^(TRELLIS_|CODEX_|CLAUDE_|CURSOR_|GEMINI_|COPILOT_|QODER_|KIRO_|OPENCODE_)/.test(
          key,
        ),
    ),
  );
  if (contextId) environment.TRELLIS_CONTEXT_ID = contextId;
  return spawnSync(
    "python3",
    [path.join(TEMPLATE_SCRIPTS, "task.py"), ...args],
    { cwd: repo, encoding: "utf-8", env: environment },
  );
}

function setupRepo(): string {
  const repo = fs.mkdtempSync(path.join(os.tmpdir(), "trellis-binding-"));
  fs.mkdirSync(path.join(repo, ".trellis", "tasks"), { recursive: true });
  fs.cpSync(TEMPLATE_SCRIPTS, path.join(repo, ".trellis", "scripts"), {
    recursive: true,
  });
  return repo;
}

describe("task binding and archive boundaries", () => {
  const repos: string[] = [];

  afterEach(() => {
    for (const repo of repos.splice(0)) {
      fs.rmSync(repo, { recursive: true, force: true });
    }
  });

  it("requires a session identity and keeps bind-only at planning", () => {
    const repo = setupRepo();
    repos.push(repo);
    writeTask(repo, "bind-me", "planning");

    const unbound = runTask(repo, ["start", "bind-me"]);
    expect(unbound.status).toBe(1);
    expect(JSON.parse(fs.readFileSync(
      path.join(taskPath(repo, "bind-me"), "task.json"),
      "utf8",
    )).status).toBe("planning");

    const bound = runTask(repo, ["start", "bind-me", "--bind-only"], "session-a");
    expect(bound.status).toBe(0);
    expect(bound.stdout).toContain("Session bound");
    expect(JSON.parse(fs.readFileSync(
      path.join(taskPath(repo, "bind-me"), "task.json"),
      "utf8",
    )).status).toBe("planning");
  });

  it("rejects completed tasks before activation", () => {
    const repo = setupRepo();
    repos.push(repo);
    writeTask(repo, "done", "completed");

    const result = runTask(repo, ["start", "done", "--bind-only"], "session-a");
    expect(result.status).toBe(1);
    expect(`${result.stdout}${result.stderr}`).toContain(
      "completed or archived tasks cannot be activated",
    );
  });

  it("blocks a parent archive while a child is incomplete", () => {
    const repo = setupRepo();
    repos.push(repo);
    writeTask(repo, "parent", "in_progress", { children: ["child"] });
    writeTask(repo, "child", "in_progress", { parent: "parent" });

    const result = runTask(repo, ["archive", "parent", "--no-commit"]);
    expect(result.status).toBe(1);
    expect(`${result.stdout}${result.stderr}`).toContain("child: status=in_progress");
    expect(fs.existsSync(taskPath(repo, "parent"))).toBe(true);
  });

  it("rejects missing, cyclic, and malformed descendant graphs", () => {
    const cases: {
      name: string;
      parent: Record<string, unknown>;
      children: [string, string, Record<string, unknown>][];
      expected: string;
    }[] = [
      {
        name: "missing-child",
        parent: { children: ["missing"] },
        children: [],
        expected: "missing: missing task",
      },
      {
        name: "cycle",
        parent: { children: ["child"] },
        children: [["child", "completed", { parent: "parent", children: ["parent"] }]],
        expected: "parent: cycle",
      },
      {
        name: "malformed-children",
        parent: { children: "child" },
        children: [],
        expected: "parent: unknown children",
      },
    ];

    for (const testCase of cases) {
      const repo = setupRepo();
      repos.push(repo);
      writeTask(repo, "parent", "in_progress", testCase.parent);
      for (const [name, status, extra] of testCase.children) {
        writeTask(repo, name, status, extra);
      }
      const result = runTask(repo, ["archive", "parent", "--no-commit"]);
      expect(result.status, testCase.name).toBe(1);
      expect(`${result.stdout}${result.stderr}`, testCase.name).toContain(
        testCase.expected,
      );
    }
  });

  it("records partial delivery and preserves parent links", () => {
    const repo = setupRepo();
    repos.push(repo);
    writeTask(repo, "parent", "in_progress", { children: ["child"] });
    writeTask(repo, "child", "in_progress", { parent: "parent" });

    const result = runTask(repo, [
      "archive",
      "parent",
      "--exception-reason",
      "child remains",
      "--incomplete-scope",
      "child implementation",
      "--confirm-incomplete",
      "--no-commit",
    ]);
    expect(result.status).toBe(0);

    const archiveRoot = path.join(repo, ".trellis", "tasks", "archive");
    const month = fs.readdirSync(archiveRoot).find((name) =>
      fs.existsSync(path.join(archiveRoot, name, "parent")),
    );
    expect(month).toBeDefined();
    const archivedJson = path.join(
      repo,
      ".trellis",
      "tasks",
      "archive",
      month ?? "",
      "parent",
      "task.json",
    );
    const data = JSON.parse(fs.readFileSync(archivedJson, "utf8"));
    expect(data.status).toBe("in_progress");
    expect(data.archive_outcome.delivery).toBe("partial");
    expect(JSON.parse(fs.readFileSync(
      path.join(taskPath(repo, "child"), "task.json"),
      "utf8",
    )).parent).toBe("parent");
  });
});

import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { randomUUID } from "node:crypto";
import { afterEach, describe, expect, it } from "vitest";

const ROOT = path.resolve(__dirname, "../../../..");
const PYTHON = process.platform === "win32" ? "python" : "python3";
const temporary: string[] = [];
afterEach(() => {
  for (const directory of temporary.splice(0)) fs.rmSync(directory, { recursive: true, force: true });
});

describe("opt-in workflow trace contract", () => {
  for (const scripts of [".trellis/scripts", "packages/cli/src/templates/trellis/scripts"]) {
    it(`bounds, redacts, correlates and disables Python tracing in ${scripts}`, () => {
      const result = spawnSync(PYTHON, [path.join(__dirname, "workflow-trace-fixture.py")], {
        cwd: ROOT, encoding: "utf8", timeout: 30000,
        env: { ...process.env, PYTHONPATH: path.join(ROOT, scripts), PYTHONDONTWRITEBYTECODE: "1" },
      });
      expect(result.error).toBeUndefined();
      expect(result.status, result.stdout + result.stderr).toBe(0);
    }, 35000);
  }

  for (const library of [".opencode/lib", "packages/cli/src/templates/opencode/lib"]) {
    it(`shares Python configuration, parent/sequence and retention with ${library}`, () => {
      const directory = fs.mkdtempSync(path.join(os.tmpdir(), "workflow-js-"));
      temporary.push(directory);
      const store = path.join(directory, "store");
      const run = randomUUID();
      const parent = randomUUID();
      const env = {
        ...process.env, PYTHONDONTWRITEBYTECODE: "1", PYTHONPATH: path.join(ROOT, ".trellis/scripts"),
        AGENT_MEMORY_TRACE_STORE: store, AGENT_MEMORY_TRACE_RUN_ID: run, AGENT_MEMORY_TRACE: "1",
        AGENT_MEMORY_TRACE_PARENT_ID: parent,
        AGENT_MEMORY_TRACE_PROJECT_ID: "synthetic-project",
        AGENT_MEMORY_TRACE_WORKTREE_ID: "synthetic-worktree",
        AGENT_MEMORY_TRACE_TASK_ID: "synthetic-task",
        AGENT_MEMORY_TRACE_SESSION_ID: "synthetic-session-关联",
      };
      const modulePath = JSON.stringify(path.join(ROOT, library, "trellis-context.js"));
      const script = `const {debugLog} = await import(${modulePath}); debugLog("private", {body:"PRIVATE_JS_SENTINEL"});`;
      const disabled = spawnSync(process.execPath, ["--input-type=module", "-e", script], { cwd: ROOT, encoding: "utf8", env: { ...env, AGENT_MEMORY_TRACE: "0" } });
      expect(disabled.status, disabled.stderr).toBe(0);
      expect(fs.existsSync(store)).toBe(false);
      const started = spawnSync(PYTHON, ["-c", "from agent_memory.workflow_trace import WorkflowTrace; assert WorkflowTrace.from_environment().emit('tool', 'tool.invoke', 'started')"], { cwd: ROOT, encoding: "utf8", env });
      expect(started.status, started.stderr).toBe(0);
      const result = spawnSync(process.execPath, ["--input-type=module", "-e", script], { cwd: ROOT, encoding: "utf8", env });
      expect(result.error).toBeUndefined();
      expect(result.status, result.stderr).toBe(0);
      const filename = path.join(store, "workflow-traces", run, "events.jsonl");
      const contents = fs.readFileSync(filename, "utf8");
      expect(contents).not.toContain("PRIVATE_JS_SENTINEL");
      const records = contents.trim().split("\n").map((line) => JSON.parse(line) as Record<string, unknown>);
      expect(records.map((record) => record.sequence)).toEqual([1, 2]);
      expect(records[1].parent_event_id).toBe(parent);
      expect(records[1].event_kind).toBe("observation");
      expect(records[1].status).toBe("unknown");
      expect(records[1].scope_hashes).toEqual(records[0].scope_hashes);
      for (let index = 1; index < 20; index += 1) fs.mkdirSync(path.join(store, "workflow-traces", randomUUID()));
      const capped = spawnSync(process.execPath, ["--input-type=module", "-e", script], { cwd: ROOT, encoding: "utf8", env: { ...env, AGENT_MEMORY_TRACE_RUN_ID: randomUUID() } });
      expect(capped.status, capped.stderr).toBe(0);
      expect(fs.readdirSync(path.join(store, "workflow-traces")).length).toBe(20);
      const report = spawnSync(PYTHON, ["-m", "agent_memory.workflow_trace", "--store", store, "report", "--run", run], { cwd: ROOT, encoding: "utf8", env });
      expect(report.status, report.stderr).toBe(0);
      const summary = JSON.parse(report.stdout);
      expect(summary.unknown).toBe(2);
      expect(summary.unknown_spans).toBe(1);
      expect(summary.unknown_observations).toBe(1);
    }, 15000);
  }
});

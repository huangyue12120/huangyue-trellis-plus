import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { describe, expect, it } from "vitest";

const PYTHON = process.platform === "win32" ? "python" : "python3";
const SOURCE = path.resolve(__dirname, "../../../../.trellis/scripts");
const TEMPLATE = path.resolve(__dirname, "../../src/templates/trellis/scripts");

describe("experimental Antigravity explicit-memory adapter", () => {
  it("keeps the independent adapter and command runtime byte-identical", () => {
    for (const filename of ["antigravity.py", "antigravity_cli.py"]) {
      expect(fs.readFileSync(path.join(SOURCE, "agent_memory", filename))).toEqual(
        fs.readFileSync(path.join(TEMPLATE, "agent_memory", filename)),
      );
    }
  });

  for (const [name, scripts] of [
    ["source", SOURCE],
    ["template", TEMPLATE],
  ]) {
    it(`verifies ${name} L1/L2 without claiming Antigravity Hook acceptance`, () => {
      const evidence = fs.mkdtempSync(path.join(os.tmpdir(), `antigravity-${name}-evidence-`));
      try {
        const result = spawnSync(
          PYTHON,
          [path.join(__dirname, "agent-memory-antigravity.py"), "--evidence-dir", evidence],
          {
            encoding: "utf-8",
            env: { ...process.env, PYTHONPATH: scripts },
            timeout: 60000,
            maxBuffer: 4 * 1024 * 1024,
          },
        );
        expect(result.stderr, `${evidence}: ${result.stdout}`).toBe("");
        expect(result.status, evidence).toBe(0);
        const report = JSON.parse(result.stdout);
        expect(report.cases.length).toBeGreaterThanOrEqual(7);
        expect(report.cases).toContain(
          "persisted_invalid_bindings_and_stale_task_fail_before_memory_store_creation",
        );
        expect(report.cases).toContain(
          "fresh_process_cross_host_resume_preserves_scope_foreign_provenance_and_authority_unknown",
        );
        expect(Object.values(report.l3)).toEqual(Array(8).fill("not_verified"));
      } finally {
        if (fs.existsSync(path.join(evidence, "result.json"))) {
          fs.rmSync(evidence, { recursive: true, force: true });
        }
      }
    }, 65000);
  }
});

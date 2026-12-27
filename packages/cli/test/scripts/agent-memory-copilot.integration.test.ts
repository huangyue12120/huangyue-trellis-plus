import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { describe, expect, it } from "vitest";

const PYTHON = process.platform === "win32" ? "python" : "python3";
const SOURCE = path.resolve(__dirname, "../../../../.trellis/scripts");
const TEMPLATE = path.resolve(__dirname, "../../src/templates/trellis/scripts");

describe("experimental Copilot CLI AgentMemory adapter", () => {
  it("keeps the independent adapter and command runtime byte-identical", () => {
    for (const filename of ["copilot.py", "copilot_cli.py"]) {
      expect(
        fs.readFileSync(path.join(SOURCE, "agent_memory", filename)),
      ).toEqual(
        fs.readFileSync(path.join(TEMPLATE, "agent_memory", filename)),
      );
    }
  });

  for (const [name, scripts] of [
    ["source", SOURCE],
    ["template", TEMPLATE],
  ]) {
    it(`verifies ${name} L1/L2 without claiming Copilot host acceptance`, () => {
      const evidence = fs.mkdtempSync(
        path.join(os.tmpdir(), `copilot-${name}-evidence-`),
      );
      try {
        const result = spawnSync(
          PYTHON,
          [
            path.join(__dirname, "agent-memory-copilot.py"),
            "--evidence-dir",
            evidence,
          ],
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
        expect(report.cases.length).toBeGreaterThanOrEqual(16);
        expect(report.cases).toContain(
          "cross_host_explicit_source_handoff_preserves_foreign_adapter_provenance",
        );
        expect(report.cases).toContain(
          "prompt_exclusion_marks_provenance_and_coverage_unavailable",
        );
        expect(Object.values(report.l3)).toEqual(
          Array(8).fill("not_verified"),
        );
      } finally {
        if (fs.existsSync(path.join(evidence, "result.json"))) {
          fs.rmSync(evidence, { recursive: true, force: true });
        }
      }
    }, 65000);
  }
});

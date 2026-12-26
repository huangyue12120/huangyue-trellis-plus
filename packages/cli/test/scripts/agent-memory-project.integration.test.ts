import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

const TEMPLATE = path.resolve(__dirname, "../../src/templates/trellis/scripts");
const SOURCE = path.resolve(TEMPLATE, "../../../../../..", ".trellis/scripts");
const PYTHON = process.platform === "win32" ? "python" : "python3";

describe("AgentMemory project memory and governance", () => {
  let evidenceDirectory: string;

  beforeEach(() => {
    evidenceDirectory = fs.mkdtempSync(path.join(os.tmpdir(), "trellis-project-memory-evidence-"));
  });

  afterEach(() => {
    fs.rmSync(evidenceDirectory, { recursive: true, force: true });
  });

  for (const [name, scripts] of [["source", SOURCE], ["template", TEMPLATE]]) {
    it(`checks source-bound governance, intent, corrections, and retained evidence in ${name}`, () => {
      const result = spawnSync(
        PYTHON,
        [path.join(__dirname, "agent-memory-project.py"), "--evidence-dir", evidenceDirectory],
        {
          encoding: "utf-8",
          env: { ...process.env, PYTHONPATH: scripts },
          timeout: 180000,
          maxBuffer: 8 * 1024 * 1024,
        },
      );
      expect(result.stderr, `${name} stderr`).toBe("");
      expect(result.status, `${name} stdout=${result.stdout}`).toBe(0);
      const summary = JSON.parse(result.stdout) as {
        status: string;
        assertion_count: number;
        command_count: number;
        evidence_dir: string;
        scenarios: { scenario: string; status: string }[];
        export_verification: {
          project_cleaned: boolean;
          manifest_entries_verified: number;
          exported_ledgers_readable: number;
        };
      };
      expect(summary.status).toBe("passed");
      expect(summary.assertion_count).toBeGreaterThan(100);
      expect(summary.command_count).toBeGreaterThan(30);
      expect(summary.scenarios).toHaveLength(7);
      expect(summary.scenarios.every((scenario) => scenario.status === "passed")).toBe(true);
      expect(summary.export_verification.project_cleaned).toBe(true);
      expect(summary.export_verification.manifest_entries_verified).toBeGreaterThan(0);
      expect(summary.export_verification.exported_ledgers_readable).toBeGreaterThan(0);
      expect(fs.existsSync(path.join(summary.evidence_dir, "manifest.json"))).toBe(true);
    }, 185000);
  }
});

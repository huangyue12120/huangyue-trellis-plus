import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

const TEMPLATE = path.resolve(__dirname, "../../src/templates/trellis/scripts");
const SOURCE = path.resolve(TEMPLATE, "../../../../../..", ".trellis/scripts");
const PYTHON = process.platform === "win32" ? "python" : "python3";

describe("optional Herdr MCP adapter", () => {
  let temporaryDirectory: string;

  beforeEach(() => {
    temporaryDirectory = fs.mkdtempSync(path.join(os.tmpdir(), "trellis-herdr-contract-"));
  });

  afterEach(() => {
    fs.rmSync(temporaryDirectory, { recursive: true, force: true });
  });

  for (const [name, scripts] of [["source", SOURCE], ["template", TEMPLATE]]) {
    it(`checks scoped orchestration, offline recovery, and protocol boundaries in ${name}`, () => {
      const evidenceDirectory = path.join(temporaryDirectory, "evidence");
      const result = spawnSync(
        PYTHON,
        [path.join(__dirname, "agent-memory-herdr.py"), "--evidence-dir", evidenceDirectory],
        {
          cwd: temporaryDirectory,
          encoding: "utf-8",
          env: { ...process.env, PYTHONPATH: scripts },
          timeout: 45000,
          maxBuffer: 4 * 1024 * 1024,
        },
      );
      expect(result.error, `${name} spawn error`).toBeUndefined();
      expect(result.stderr, `${name} stderr`).toBe("");
      expect(result.status, `${name} stdout=${result.stdout}`).toBe(0);
      const summary = JSON.parse(result.stdout) as {
        status: string;
        evidence_level: string;
        native: string;
        real_herdr_l3: string;
        scenarios: { scenario: string; status: string }[];
      };
      expect(summary.status).toBe("passed");
      expect(summary.evidence_level).toBe("L1/L2");
      expect(summary.native).toBe("experimental");
      expect(summary.real_herdr_l3).toBe("not_verified");
      expect(summary.scenarios.every((scenario) => scenario.status === "passed")).toBe(true);
      expect(fs.existsSync(path.join(evidenceDirectory, "manifest.json"))).toBe(true);
      expect(
        fs.readFileSync(
          path.join(evidenceDirectory, "mcp-subprocess-protocol-purity", "stderr.txt"),
          "utf-8",
        ),
      ).toBe("");
    }, 50000);
  }
});

import { spawnSync } from "node:child_process";
import path from "node:path";
import { describe, expect, it } from "vitest";

const TEMPLATE = path.resolve(__dirname, "../../src/templates/trellis/scripts");
const SOURCE = path.resolve(TEMPLATE, "../../../../../..", ".trellis/scripts");
const PYTHON = process.platform === "win32" ? "python" : "python3";

describe("project-aware Herdr MCP", () => {
  for (const [name, scripts] of [["source", SOURCE], ["template", TEMPLATE]]) {
    it(`uses per-call host identity, dynamic task binding and receipt-owned children in ${name}`, () => {
      const result = spawnSync(
        PYTHON,
        [path.join(__dirname, "agent-memory-herdr-project.py")],
        {
          encoding: "utf-8",
          env: { ...process.env, PYTHONPATH: scripts, PYTHONDONTWRITEBYTECODE: "1" },
          timeout: 45000,
          maxBuffer: 4 * 1024 * 1024,
        },
      );
      expect(result.error).toBeUndefined();
      expect(result.stderr, `${name}: ${result.stdout}`).toBe("");
      expect(result.status, `${name}: ${result.stdout}`).toBe(0);
      const summary = JSON.parse(result.stdout) as { status: string; scenarios: string[] };
      expect(summary.status).toBe("passed");
      expect(summary.scenarios).toHaveLength(4);
    }, 50000);
  }
});

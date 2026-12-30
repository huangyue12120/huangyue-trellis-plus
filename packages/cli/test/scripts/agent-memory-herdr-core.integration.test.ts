import { spawnSync } from "node:child_process";
import os from "node:os";
import path from "node:path";
import { describe, expect, it } from "vitest";

const TEMPLATE = path.resolve(__dirname, "../../src/templates/trellis/scripts");
const SOURCE = path.resolve(TEMPLATE, "../../../../../..", ".trellis/scripts");
const PYTHON = process.platform === "win32" ? "python" : "python3";

describe.skipIf(process.platform === "win32")(
  "generation-one HC socket adapter",
  () => {
    for (const [name, scripts] of [
      ["source", SOURCE],
      ["template", TEMPLATE],
    ]) {
      it(`preserves core identity, explicit argv, bounded evidence, and mutation uncertainty in ${name}`, () => {
        const result = spawnSync(
          PYTHON,
          [path.join(__dirname, "agent-memory-herdr-core.py")],
          {
            cwd: os.tmpdir(),
            encoding: "utf-8",
            env: { ...process.env, PYTHONPATH: scripts },
            timeout: 30000,
            maxBuffer: 1024 * 1024,
          },
        );
        expect(result.error, `${name} spawn error`).toBeUndefined();
        expect(result.stderr, `${name} stderr`).toBe("");
        expect(result.status, `${name} stdout=${result.stdout}`).toBe(0);
        const summary = JSON.parse(result.stdout) as {
          status: string;
          evidence_level: string;
          real_hc_l3: string;
          scenarios: string[];
        };
        expect(summary.status).toBe("passed");
        expect(summary.evidence_level).toBe("L1/L2");
        expect(summary.real_hc_l3).toBe("not_verified");
        expect(summary.scenarios).toHaveLength(13);
      }, 35000);
    }
  },
);

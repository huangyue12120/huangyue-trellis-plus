import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

const TEMPLATE = path.resolve(__dirname, "../../src/templates/trellis/scripts");
const SOURCE = path.resolve(TEMPLATE, "../../../../../..", ".trellis/scripts");
const PYTHON = process.platform === "win32" ? "python" : "python3";

describe("runtime status notices", () => {
  let temporaryDirectory: string;

  beforeEach(() => {
    temporaryDirectory = fs.mkdtempSync(
      path.join(os.tmpdir(), "trellis-runtime-notices-"),
    );
  });

  afterEach(() => {
    fs.rmSync(temporaryDirectory, { recursive: true, force: true });
  });

  for (const [name, scripts] of [
    ["source", SOURCE],
    ["template", TEMPLATE],
  ]) {
    it(`keeps bounded status and per-agent deduplication truthful in ${name}`, () => {
      const result = spawnSync(
        PYTHON,
        [path.join(__dirname, "agent-memory-runtime-notices.py")],
        {
          cwd: temporaryDirectory,
          encoding: "utf-8",
          env: { ...process.env, PYTHONPATH: scripts },
          timeout: 20000,
          maxBuffer: 1024 * 1024,
        },
      );
      expect(result.error, `${name} spawn error`).toBeUndefined();
      expect(result.stderr, `${name} stderr`).toBe("");
      expect(result.status, `${name} stdout=${result.stdout}`).toBe(0);
      expect(result.stdout).toBe("");
    });
  }
});

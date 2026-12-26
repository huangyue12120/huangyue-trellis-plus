import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { diagnose } from "../../src/commands/diagnose.js";
import { writeDistributionIdentity } from "../../src/utils/distribution.js";
import {
  createInitialReleaseState,
  writeReleaseState,
} from "../../src/utils/release-state.js";

describe("diagnose", () => {
  let cwd: string;

  beforeEach(() => {
    cwd = fs.mkdtempSync(path.join(os.tmpdir(), "trellis-diagnose-"));
    vi.stubEnv("AGENT_MEMORY_STORE", "");
    vi.spyOn(console, "log").mockImplementation(() => undefined);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllEnvs();
    fs.rmSync(cwd, { recursive: true, force: true });
  });

  function initialize(): void {
    fs.mkdirSync(path.join(cwd, ".trellis"));
    writeDistributionIdentity(cwd);
    fs.writeFileSync(path.join(cwd, ".trellis", ".version"), "1.0.0\n");
    fs.writeFileSync(path.join(cwd, ".trellis", "workflow.md"), "# Workflow\n");
  }

  it("reports a clean directory without creating project files", async () => {
    const report = await diagnose({ json: true }, cwd);

    expect(report).toMatchObject({
      schemaVersion: 1,
      project: { initialized: false, installedVersion: "unknown" },
      release: { status: "missing" },
      backup: { status: "missing" },
      manifest: { status: "missing" },
      memory: { status: "missing", eventCount: 0 },
    });
    expect(fs.readdirSync(cwd)).toEqual([]);
    expect(
      JSON.parse(vi.mocked(console.log).mock.calls[0][0] as string),
    ).toEqual(report);
  });

  it("reports release version drift and a missing backup without changing state", async () => {
    initialize();
    const state = {
      ...createInitialReleaseState("2.0.0"),
      backupPath: ".trellis/.backup-missing",
    };
    writeReleaseState(cwd, state);
    const before = fs.readFileSync(
      path.join(cwd, ".trellis", ".release-state.json"),
    );

    const report = await diagnose({}, cwd);

    expect(report.release.diagnostic).toContain(
      "does not match installed project version",
    );
    expect(report.backup).toMatchObject({
      status: "invalid",
      path: state.backupPath,
    });
    expect(
      fs.readFileSync(path.join(cwd, ".trellis", ".release-state.json")),
    ).toEqual(before);
  });

  it("reads the configured JSONL path and rejects unknown event schemas", async () => {
    initialize();
    fs.mkdirSync(path.join(cwd, ".codex"));
    fs.mkdirSync(path.join(cwd, "custom-memory"));
    fs.writeFileSync(
      path.join(cwd, ".codex", "agent-memory.json"),
      JSON.stringify({ schema_version: 1, store: "custom-memory" }),
    );
    const events = [
      JSON.stringify({ schema_version: 1, kind: "synthetic" }),
      JSON.stringify({ schema_version: 2, kind: "future" }),
      "null",
      "",
    ].join("\n");
    fs.writeFileSync(path.join(cwd, "custom-memory", "events.jsonl"), events);

    const report = await diagnose({}, cwd);

    expect(report.memory).toEqual({
      eventsPath: path.join("custom-memory", "events.jsonl"),
      status: "invalid",
      eventCount: 1,
      malformedLines: 2,
    });
    expect(
      fs.readFileSync(path.join(cwd, "custom-memory", "events.jsonl"), "utf-8"),
    ).toBe(events);
  });

  it("honors the runtime memory store environment override", async () => {
    fs.mkdirSync(path.join(cwd, "override"));
    fs.writeFileSync(
      path.join(cwd, "override", "events.jsonl"),
      `${JSON.stringify({ schema_version: 1 })}\n`,
    );
    vi.stubEnv("AGENT_MEMORY_STORE", path.join(cwd, "override"));

    const report = await diagnose({}, cwd);

    expect(report.memory).toMatchObject({
      eventsPath: path.join("override", "events.jsonl"),
      status: "readable",
      eventCount: 1,
      malformedLines: 0,
    });
  });

  it("reports malformed ownership and release metadata without repairing it", async () => {
    initialize();
    fs.writeFileSync(
      path.join(cwd, ".trellis", ".release-state.json"),
      '{"schemaVersion":2}',
    );
    fs.writeFileSync(
      path.join(cwd, ".trellis", ".template-hashes.json"),
      '{"__version":2,"hashes":[]}',
    );

    const report = await diagnose({}, cwd);

    expect(report.release.status).toBe("invalid");
    expect(report.manifest.status).toBe("invalid");
    expect(
      fs.readFileSync(
        path.join(cwd, ".trellis", ".release-state.json"),
        "utf-8",
      ),
    ).toBe('{"schemaVersion":2}');
  });
});

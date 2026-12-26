import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { PACKAGE_NAME } from "../../src/constants/version.js";
import {
  assertReleaseStateCompatible,
  createInitialReleaseState,
  findLatestSuccessfulBackup,
  isSafeReleaseBackupPath,
  readReleaseState,
  writeReleaseBackupManifest,
  writeReleaseState,
  type ReleaseBackupManifest,
} from "../../src/utils/release-state.js";

describe("release state", () => {
  let cwd: string;

  beforeEach(() => {
    cwd = fs.mkdtempSync(path.join(os.tmpdir(), "trellis-release-state-"));
    fs.mkdirSync(path.join(cwd, ".trellis"));
  });

  afterEach(() => {
    fs.rmSync(cwd, { recursive: true, force: true });
  });

  it("writes and reads a valid state atomically", () => {
    const state = createInitialReleaseState("1.2.3");

    writeReleaseState(cwd, state);

    expect(readReleaseState(cwd)).toEqual({
      status: "valid",
      state,
      error: null,
    });
    expect(fs.readdirSync(path.join(cwd, ".trellis"))).toEqual([
      ".release-state.json",
    ]);
  });

  it("reports unsupported schema without deleting the file", () => {
    const statePath = path.join(cwd, ".trellis", ".release-state.json");
    const contents = JSON.stringify({
      ...createInitialReleaseState("1.2.3"),
      schemaVersion: 2,
    });
    fs.writeFileSync(statePath, contents);

    const result = readReleaseState(cwd);

    expect(result.status).toBe("invalid");
    expect(fs.readFileSync(statePath, "utf-8")).toBe(contents);
  });

  it("rejects version drift and cross-distribution state", () => {
    const state = createInitialReleaseState("1.2.3");

    expect(() =>
      assertReleaseStateCompatible(state, PACKAGE_NAME, "1.2.4"),
    ).toThrow("does not match installed project version");
    expect(() => assertReleaseStateCompatible(state, "other-product")).toThrow(
      "Cross-distribution recovery is not supported",
    );
  });

  it("allows in-progress state to describe a partially stamped version", () => {
    const state = {
      ...createInitialReleaseState("1.2.3"),
      status: "in_progress" as const,
      phase: "template-writes",
    };

    expect(() =>
      assertReleaseStateCompatible(state, PACKAGE_NAME, "1.2.4"),
    ).not.toThrow();
  });

  it("rejects backup path traversal and non-direct backup paths", () => {
    expect(isSafeReleaseBackupPath(".trellis/.backup-2026-12-26T120000Z")).toBe(
      true,
    );
    expect(isSafeReleaseBackupPath(".trellis/../outside")).toBe(false);
    expect(isSafeReleaseBackupPath(".trellis/.backup-safe/nested")).toBe(false);
    expect(isSafeReleaseBackupPath("/tmp/.backup-safe")).toBe(false);
  });

  it("rejects a symlinked state file", () => {
    const statePath = path.join(cwd, ".trellis", ".release-state.json");
    const targetPath = path.join(cwd, "outside.json");
    fs.writeFileSync(targetPath, "user data");
    fs.symlinkSync(targetPath, statePath);

    const result = readReleaseState(cwd);

    expect(result.status).toBe("invalid");
    expect(fs.readFileSync(targetPath, "utf-8")).toBe("user data");
  });

  it("selects only the newest completed release backup", () => {
    const files = { ".trellis/.version": { before: null, after: null } };
    const makeManifest = (
      createdAt: string,
      completedAt: string | null,
    ): ReleaseBackupManifest => ({
      schemaVersion: 1,
      distribution: PACKAGE_NAME,
      sourceVersion: "1.0.0",
      targetVersion: "1.1.0",
      createdAt,
      completedAt,
      files,
    });
    const earlierPath = ".trellis/.backup-2026-12-26T100000Z";
    const laterPath = ".trellis/.backup-2026-12-26T110000Z";
    const pendingPath = ".trellis/.backup-2026-12-26T120000Z";
    for (const backupPath of [earlierPath, laterPath, pendingPath]) {
      fs.mkdirSync(path.join(cwd, backupPath), { recursive: true });
    }
    writeReleaseBackupManifest(
      cwd,
      earlierPath,
      makeManifest("2026-12-26T10:00:00.000Z", "2026-12-26T10:05:00.000Z"),
    );
    writeReleaseBackupManifest(
      cwd,
      laterPath,
      makeManifest("2026-12-26T11:00:00.000Z", "2026-12-26T11:05:00.000Z"),
    );
    writeReleaseBackupManifest(
      cwd,
      pendingPath,
      makeManifest("2026-12-26T12:00:00.000Z", null),
    );

    expect(findLatestSuccessfulBackup(cwd)?.path).toBe(laterPath);
  });
});

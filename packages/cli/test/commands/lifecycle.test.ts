import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PACKAGE_NAME } from "../../src/constants/version.js";
import { writeDistributionIdentity } from "../../src/utils/distribution.js";
import {
  createInitialReleaseState,
  fingerprintFile,
  readReleaseState,
  writeReleaseBackupManifest,
  writeReleaseState,
} from "../../src/utils/release-state.js";
import { disable, enable, rollback } from "../../src/commands/lifecycle.js";

describe("release lifecycle commands", () => {
  let cwd: string;

  beforeEach(() => {
    cwd = fs.mkdtempSync(path.join(os.tmpdir(), "trellis-lifecycle-"));
    fs.mkdirSync(path.join(cwd, ".trellis"));
    writeDistributionIdentity(cwd);
    fs.writeFileSync(path.join(cwd, ".trellis", ".version"), "1.0.0\n");
  });

  afterEach(() => {
    vi.restoreAllMocks();
    fs.rmSync(cwd, { recursive: true, force: true });
  });

  function createCompletedBackup(): string {
    const backupPath = ".trellis/.backup-test";
    const backupDir = path.join(cwd, backupPath);
    fs.mkdirSync(backupDir, { recursive: true });
    const backupFile = path.join(backupDir, "managed.txt");
    fs.writeFileSync(backupFile, "before\n");
    fs.writeFileSync(path.join(cwd, "managed.txt"), "after\n");
    const before = fingerprintFile(backupFile);
    const after = fingerprintFile(path.join(cwd, "managed.txt"));
    if (!before || !after)
      throw new Error("Test fixture fingerprints are missing.");
    writeReleaseBackupManifest(cwd, backupPath, {
      schemaVersion: 1,
      distribution: PACKAGE_NAME,
      sourceVersion: "1.0.0",
      targetVersion: "1.1.0",
      createdAt: "2026-12-26T10:00:00.000Z",
      completedAt: "2026-12-26T10:01:00.000Z",
      files: { "managed.txt": { before, after } },
    });
    writeReleaseState(cwd, {
      ...createInitialReleaseState("1.0.0"),
      backupPath,
      completedAt: "2026-12-26T10:01:00.000Z",
    });
    return backupPath;
  }

  it("rolls back only a completed backup when the current file is unchanged since update", () => {
    const backupPath = createCompletedBackup();

    rollback({ backupPath }, cwd);

    expect(fs.readFileSync(path.join(cwd, "managed.txt"), "utf-8")).toBe(
      "before\n",
    );
    expect(readReleaseState(cwd)).toMatchObject({
      status: "valid",
      state: { phase: "rollback", backupPath, status: "ready" },
    });
  });

  it("refuses rollback when the selected backup is incomplete", () => {
    const backupPath = ".trellis/.backup-pending";
    const backupDir = path.join(cwd, backupPath);
    fs.mkdirSync(backupDir, { recursive: true });
    fs.writeFileSync(path.join(backupDir, "managed.txt"), "before\n");
    fs.writeFileSync(path.join(cwd, "managed.txt"), "after\n");
    const fingerprint = fingerprintFile(path.join(backupDir, "managed.txt"));
    if (!fingerprint) throw new Error("Test fixture fingerprint is missing.");
    writeReleaseBackupManifest(cwd, backupPath, {
      schemaVersion: 1,
      distribution: PACKAGE_NAME,
      sourceVersion: "1.0.0",
      targetVersion: "1.1.0",
      createdAt: "2026-12-26T10:00:00.000Z",
      completedAt: null,
      files: { "managed.txt": { before: fingerprint, after: fingerprint } },
    });

    expect(() => rollback({ backupPath }, cwd)).toThrow("incomplete");
    expect(fs.readFileSync(path.join(cwd, "managed.txt"), "utf-8")).toBe(
      "after\n",
    );
  });

  it("refuses rollback conflicts without changing the user's file", () => {
    const backupPath = createCompletedBackup();
    fs.writeFileSync(path.join(cwd, "managed.txt"), "user edit\n");

    expect(() => rollback({ backupPath }, cwd)).toThrow("conflicts");
    expect(fs.readFileSync(path.join(cwd, "managed.txt"), "utf-8")).toBe(
      "user edit\n",
    );
  });

  it("restores the managed version file from the update snapshot", () => {
    const backupPath = ".trellis/.backup-version";
    const backupDir = path.join(cwd, backupPath);
    fs.mkdirSync(path.join(backupDir, ".trellis"), { recursive: true });
    const versionBackup = path.join(backupDir, ".trellis/.version");
    const versionPath = path.join(cwd, ".trellis/.version");
    fs.writeFileSync(versionBackup, "1.0.0\n");
    fs.writeFileSync(versionPath, "1.1.0");
    const before = fingerprintFile(versionBackup);
    const after = fingerprintFile(versionPath);
    if (!before || !after) throw new Error("Version fingerprints are missing.");
    writeReleaseBackupManifest(cwd, backupPath, {
      schemaVersion: 1,
      distribution: PACKAGE_NAME,
      sourceVersion: "1.0.0",
      targetVersion: "1.1.0",
      createdAt: "2026-12-26T10:00:00.000Z",
      completedAt: "2026-12-26T10:01:00.000Z",
      files: { ".trellis/.version": { before, after } },
    });
    writeReleaseState(cwd, {
      ...createInitialReleaseState("1.1.0"),
      backupPath,
    });

    rollback({ backupPath }, cwd);

    expect(fs.readFileSync(versionPath, "utf-8")).toBe("1.0.0\n");
  });

  it("refuses a user-edited managed version file", () => {
    const backupPath = ".trellis/.backup-version-conflict";
    const backupDir = path.join(cwd, backupPath);
    fs.mkdirSync(path.join(backupDir, ".trellis"), { recursive: true });
    const versionBackup = path.join(backupDir, ".trellis/.version");
    const versionPath = path.join(cwd, ".trellis/.version");
    fs.writeFileSync(versionBackup, "1.0.0\n");
    fs.writeFileSync(versionPath, "1.1.0");
    const before = fingerprintFile(versionBackup);
    const after = fingerprintFile(versionPath);
    if (!before || !after) throw new Error("Version fingerprints are missing.");
    writeReleaseBackupManifest(cwd, backupPath, {
      schemaVersion: 1,
      distribution: PACKAGE_NAME,
      sourceVersion: "1.0.0",
      targetVersion: "1.1.0",
      createdAt: "2026-12-26T10:00:00.000Z",
      completedAt: "2026-12-26T10:01:00.000Z",
      files: { ".trellis/.version": { before, after } },
    });
    writeReleaseState(cwd, {
      ...createInitialReleaseState("1.1.0"),
      backupPath,
    });
    fs.writeFileSync(versionPath, "user-version\n");

    expect(() => rollback({ backupPath }, cwd)).toThrow("conflicts");
    expect(fs.readFileSync(versionPath, "utf-8")).toBe("user-version\n");
  });

  it("makes repeated rollback a no-op after restoring the snapshot", () => {
    const backupPath = createCompletedBackup();
    rollback({ backupPath }, cwd);
    const state = fs.readFileSync(
      path.join(cwd, ".trellis", ".release-state.json"),
    );

    rollback({ backupPath }, cwd);

    expect(
      fs.readFileSync(path.join(cwd, ".trellis", ".release-state.json")),
    ).toEqual(state);
    expect(fs.readFileSync(path.join(cwd, "managed.txt"), "utf-8")).toBe(
      "before\n",
    );
  });

  it("refuses a tampered backup before restoring any file", () => {
    const backupPath = createCompletedBackup();
    fs.writeFileSync(path.join(cwd, backupPath, "managed.txt"), "tampered\n");

    expect(() => rollback({ backupPath }, cwd)).toThrow("backup changed");
    expect(fs.readFileSync(path.join(cwd, "managed.txt"), "utf-8")).toBe(
      "after\n",
    );
  });

  it("does not follow a destination parent symlink", () => {
    const backupPath = createCompletedBackup();
    fs.mkdirSync(path.join(cwd, backupPath, "nested"));
    fs.copyFileSync(
      path.join(cwd, backupPath, "managed.txt"),
      path.join(cwd, backupPath, "nested", "managed.txt"),
    );
    const manifestPath = path.join(cwd, backupPath, ".release-backup.json");
    const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf-8")) as {
      files: Record<string, unknown>;
    };
    manifest.files["nested/managed.txt"] = manifest.files["managed.txt"];
    delete manifest.files["managed.txt"];
    fs.writeFileSync(manifestPath, JSON.stringify(manifest));
    const outside = path.join(cwd, "outside");
    fs.mkdirSync(outside);
    fs.writeFileSync(path.join(outside, "managed.txt"), "user data\n");
    fs.symlinkSync(outside, path.join(cwd, "nested"), "dir");

    expect(() => rollback({ backupPath }, cwd)).toThrow("symbolic link");
    expect(fs.readFileSync(path.join(outside, "managed.txt"), "utf-8")).toBe(
      "user data\n",
    );
  });

  it("refuses disable and enable while an update is unfinished", () => {
    writeReleaseState(cwd, {
      ...createInitialReleaseState("1.0.0"),
      status: "in_progress",
      phase: "template-writes",
    });
    const state = readReleaseState(cwd);

    expect(() => disable(cwd)).toThrow("in progress");
    expect(() => enable(cwd)).toThrow("in progress");
    expect(readReleaseState(cwd)).toEqual(state);
  });

  it("refuses a backup entry whose parent is a symlink", () => {
    const backupPath = ".trellis/.backup-symlink";
    const backupDir = path.join(cwd, backupPath);
    const outside = fs.mkdtempSync(
      path.join(os.tmpdir(), "trellis-lifecycle-outside-"),
    );
    fs.mkdirSync(backupDir, { recursive: true });
    fs.writeFileSync(path.join(outside, "managed.txt"), "outside\n");
    fs.symlinkSync(outside, path.join(backupDir, "nested"), "dir");
    expect(() =>
      writeReleaseBackupManifest(cwd, backupPath, {
        schemaVersion: 1,
        distribution: PACKAGE_NAME,
        sourceVersion: "1.0.0",
        targetVersion: "1.1.0",
        createdAt: "2026-12-26T10:00:00.000Z",
        completedAt: "2026-12-26T10:01:00.000Z",
        files: { "nested/managed.txt": { before: null, after: null } },
      }),
    ).toThrow("symbolic link");
    fs.rmSync(outside, { recursive: true, force: true });
  });

  it("makes disable and enable idempotent", () => {
    const log = vi.spyOn(console, "log").mockImplementation(() => undefined);

    disable(cwd);
    const first = readReleaseState(cwd);
    disable(cwd);
    const second = readReleaseState(cwd);
    expect(first).toEqual(second);

    enable(cwd);
    const third = readReleaseState(cwd);
    enable(cwd);
    const fourth = readReleaseState(cwd);
    expect(third).toEqual(fourth);
    expect(log).toHaveBeenCalled();
  });
});

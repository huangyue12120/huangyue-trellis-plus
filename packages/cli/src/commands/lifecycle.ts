import fs from "node:fs";
import path from "node:path";
import chalk from "chalk";

import { VERSION, PACKAGE_NAME } from "../constants/version.js";
import { DIR_NAMES } from "../constants/paths.js";
import { requireMatchingDistribution } from "../utils/distribution.js";
import {
  assertReleaseStateCompatible,
  createInitialReleaseState,
  findLatestSuccessfulBackup,
  fingerprintFile,
  isSafeReleaseBackupPath,
  readReleaseBackupManifest,
  readReleaseState,
  resolveSafeRelativePath,
  resolveReleaseBackupPath,
  writeReleaseState,
  type ReleaseBackupManifest,
  type ReleaseState,
} from "../utils/release-state.js";

export interface LifecycleOptions {
  backupPath?: string;
}

const PROTECTED_PATHS = new Set([
  ".trellis/workspace",
  ".trellis/tasks",
  ".trellis/spec",
  ".trellis/backlog",
  ".trellis/project.json",
  ".trellis/.developer",
  ".trellis/.current-task",
  ".trellis/.release-state.json",
  ".trellis/.distribution.json",
  ".agent-memory",
  ".codex/agent-memory.json",
]);

function normalized(relativePath: string): string {
  return relativePath.replace(/\\/g, "/").replace(/\/$/, "");
}

function isProtected(relativePath: string): boolean {
  const value = normalized(relativePath);
  for (const protectedPath of PROTECTED_PATHS) {
    if (value === protectedPath || value.startsWith(`${protectedPath}/`))
      return true;
  }
  if (
    value === ".trellis/.release-backup.json" ||
    value.endsWith("/.release-backup.json")
  ) {
    return true;
  }
  if (value.startsWith(".trellis/.backup-")) return true;
  return false;
}

function projectVersion(cwd: string): string {
  const versionPath = path.join(cwd, DIR_NAMES.WORKFLOW, ".version");
  if (!fs.existsSync(versionPath)) return "unknown";
  return fs.readFileSync(versionPath, "utf-8").trim() || "unknown";
}

function loadState(cwd: string, allowVersionMismatch = false): ReleaseState {
  const result = readReleaseState(cwd);
  if (result.status === "invalid") throw new Error(result.error);
  if (result.status === "missing")
    return createInitialReleaseState(projectVersion(cwd));
  assertReleaseStateCompatible(
    result.state,
    PACKAGE_NAME,
    allowVersionMismatch ? undefined : projectVersion(cwd),
  );
  return result.state;
}

function writeLifecycleState(cwd: string, state: ReleaseState): void {
  writeReleaseState(cwd, {
    ...state,
    schemaVersion: 1,
    distribution: PACKAGE_NAME,
    status: "ready",
    phase: state.disabled ? "disabled" : "ready",
    error: null,
    completedAt: new Date().toISOString(),
  });
}

function restoreFile(
  cwd: string,
  backupDir: string,
  relativePath: string,
): void {
  const destination = resolveSafeRelativePath(
    cwd,
    relativePath,
    "rollback destination path",
  );
  const source = resolveSafeRelativePath(
    backupDir,
    relativePath,
    "rollback backup entry path",
  );
  const sourceStat = fs.lstatSync(source);
  if (sourceStat.isSymbolicLink() || !sourceStat.isFile()) {
    throw new Error(
      `Rollback backup entry is not a regular file: ${relativePath}`,
    );
  }
  const destinationStat = (() => {
    try {
      return fs.lstatSync(destination);
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code === "ENOENT") return null;
      throw error;
    }
  })();
  if (
    destinationStat?.isSymbolicLink() ||
    (destinationStat && !destinationStat.isFile())
  ) {
    throw new Error(
      `Rollback destination is not a regular file: ${relativePath}`,
    );
  }
  fs.mkdirSync(path.dirname(destination), { recursive: true });
  const temporary = path.join(
    path.dirname(destination),
    `.${path.basename(destination)}.${process.pid}.rollback.tmp`,
  );
  try {
    fs.copyFileSync(source, temporary);
    if (process.platform !== "win32")
      fs.chmodSync(temporary, sourceStat.mode & 0o7777);
    fs.renameSync(temporary, destination);
  } finally {
    fs.rmSync(temporary, { force: true });
  }
}

function rollbackConflicts(
  cwd: string,
  backupDir: string,
  manifest: ReleaseBackupManifest,
): string[] {
  const conflicts: string[] = [];
  for (const [relativePath, entry] of Object.entries(manifest.files)) {
    if (isProtected(relativePath)) continue;
    const currentPath = resolveSafeRelativePath(
      cwd,
      relativePath,
      "rollback destination path",
    );
    const current = fingerprintFile(currentPath);
    if (entry.before === null) {
      if (
        current !== null &&
        JSON.stringify(current) !== JSON.stringify(entry.after)
      ) {
        conflicts.push(relativePath);
      }
      continue;
    }
    if (
      JSON.stringify(current) !== JSON.stringify(entry.after) &&
      JSON.stringify(current) !== JSON.stringify(entry.before)
    ) {
      conflicts.push(relativePath);
    }
    const backup = resolveSafeRelativePath(
      backupDir,
      relativePath,
      "rollback backup entry path",
    );
    try {
      const backupFingerprint = fingerprintFile(backup);
      if (JSON.stringify(backupFingerprint) !== JSON.stringify(entry.before)) {
        conflicts.push(`${relativePath} (backup changed)`);
      }
    } catch {
      conflicts.push(`${relativePath} (backup missing or unsafe)`);
    }
  }
  return conflicts;
}

function removeCreatedFile(cwd: string, relativePath: string): void {
  const destination = resolveSafeRelativePath(
    cwd,
    relativePath,
    "rollback destination path",
  );
  const destinationStat = (() => {
    try {
      return fs.lstatSync(destination);
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code === "ENOENT") return null;
      throw error;
    }
  })();
  if (!destinationStat) return;
  if (destinationStat.isSymbolicLink() || !destinationStat.isFile()) {
    throw new Error(
      `Rollback destination is not a regular file: ${relativePath}`,
    );
  }
  fs.unlinkSync(destination);
}

export function disable(cwd = process.cwd()): void {
  requireMatchingDistribution(cwd);
  const state = loadState(cwd);
  if (state.status === "in_progress") {
    throw new Error("Cannot disable Trellis while an update is in progress.");
  }
  if (state.disabled) {
    console.log(
      chalk.green(
        "Supported Trellis hooks and update notices are already disabled.",
      ),
    );
    return;
  }
  writeLifecycleState(cwd, { ...state, disabled: true });
  console.log(
    chalk.green(
      "Supported Trellis hooks and update notices disabled. Start a fresh agent session.",
    ),
  );
}

export function enable(cwd = process.cwd()): void {
  requireMatchingDistribution(cwd);
  const state = loadState(cwd);
  if (state.status === "in_progress") {
    throw new Error("Cannot enable Trellis while an update is in progress.");
  }
  if (!state.disabled) {
    console.log(
      chalk.green(
        "Supported Trellis hooks and update notices are already enabled.",
      ),
    );
    return;
  }
  writeLifecycleState(cwd, { ...state, disabled: false });
  console.log(
    chalk.green(
      "Supported Trellis hooks and update notices enabled. Start a fresh agent session.",
    ),
  );
}

export function rollback(
  options: LifecycleOptions = {},
  cwd = process.cwd(),
): void {
  requireMatchingDistribution(cwd);
  const state = loadState(cwd, true);
  const selected = options.backupPath
    ? {
        path: options.backupPath,
        manifest: readReleaseBackupManifest(cwd, options.backupPath),
      }
    : state.backupPath
      ? {
          path: state.backupPath,
          manifest: readReleaseBackupManifest(cwd, state.backupPath),
        }
      : findLatestSuccessfulBackup(cwd);
  if (!selected)
    throw new Error("No completed release backup is available for rollback.");
  if (!isSafeReleaseBackupPath(selected.path))
    throw new Error(`Invalid release backup path: ${selected.path}`);
  if (!selected.manifest.completedAt) {
    throw new Error(
      `Release backup is incomplete and cannot be used for rollback: ${selected.path}`,
    );
  }
  const backupDir = resolveReleaseBackupPath(cwd, selected.path);
  const conflicts = rollbackConflicts(cwd, backupDir, selected.manifest);
  if (conflicts.length > 0) {
    throw new Error(
      `Rollback refused due to conflicts:\n${conflicts.map((item) => `  - ${item}`).join("\n")}`,
    );
  }
  const alreadyRestored = Object.entries(selected.manifest.files).every(
    ([relativePath, entry]) =>
      isProtected(relativePath) ||
      JSON.stringify(
        fingerprintFile(resolveSafeRelativePath(cwd, relativePath)),
      ) === JSON.stringify(entry.before),
  );
  if (
    alreadyRestored &&
    state.phase === "rollback" &&
    state.backupPath === selected.path
  ) {
    console.log(
      chalk.green(`Release backup ${selected.path} is already restored.`),
    );
    return;
  }
  for (const relativePath of Object.keys(selected.manifest.files)) {
    if (isProtected(relativePath)) continue;
    const entry = selected.manifest.files[relativePath];
    if (
      JSON.stringify(
        fingerprintFile(resolveSafeRelativePath(cwd, relativePath)),
      ) === JSON.stringify(entry.before)
    ) {
      continue;
    }
    if (entry.before === null) {
      removeCreatedFile(cwd, relativePath);
    } else {
      restoreFile(cwd, backupDir, relativePath);
    }
  }
  writeReleaseState(cwd, {
    ...state,
    status: "ready",
    phase: "rollback",
    installedVersion:
      selected.manifest.sourceVersion === "unknown"
        ? projectVersion(cwd)
        : selected.manifest.sourceVersion,
    backupPath: selected.path,
    startedAt: state.startedAt,
    completedAt: new Date().toISOString(),
    error: null,
    disabled: state.disabled,
  });
  console.log(chalk.green(`Rollback complete from ${selected.path}.`));
}

export function lifecycleVersion(): string {
  return VERSION;
}

import { createHash } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { z } from "zod";

import { PACKAGE_NAME } from "../constants/version.js";
import { writeFileAtomic } from "./atomic-write.js";

export const RELEASE_STATE_SCHEMA_VERSION = 1;
export const RELEASE_STATE_PATH = ".trellis/.release-state.json";
export const RELEASE_BACKUP_MANIFEST = ".release-backup.json";

export type ReleaseStatus = "ready" | "in_progress";

export interface ReleaseState {
  schemaVersion: 1;
  distribution: string;
  installedVersion: string;
  status: ReleaseStatus;
  phase: string;
  backupPath: string | null;
  startedAt: string | null;
  completedAt: string | null;
  error: string | null;
  disabled: boolean;
}

export interface FileFingerprint {
  sha256: string;
  size: number;
  mode: number;
}

export interface ReleaseBackupEntry {
  before: FileFingerprint | null;
  after: FileFingerprint | null;
}

export interface ReleaseBackupManifest {
  schemaVersion: 1;
  distribution: string;
  sourceVersion: string;
  targetVersion: string;
  createdAt: string;
  completedAt: string | null;
  files: Record<string, ReleaseBackupEntry>;
}

export type ReleaseStateReadResult =
  | { status: "missing"; state: null; error: null }
  | { status: "valid"; state: ReleaseState; error: null }
  | { status: "invalid"; state: null; error: string };

const fingerprintSchema = z
  .object({
    sha256: z.string().regex(/^[a-f0-9]{64}$/),
    size: z.number().int().nonnegative(),
    mode: z.number().int().nonnegative(),
  })
  .strict();

const releaseStateSchema = z
  .object({
    schemaVersion: z.literal(RELEASE_STATE_SCHEMA_VERSION),
    distribution: z.string().min(1),
    installedVersion: z.string().min(1),
    status: z.enum(["ready", "in_progress"]),
    phase: z.string().min(1),
    backupPath: z.string().nullable(),
    startedAt: z.iso.datetime().nullable(),
    completedAt: z.iso.datetime().nullable(),
    error: z.string().nullable(),
    disabled: z.boolean(),
  })
  .strict();

const backupManifestSchema = z
  .object({
    schemaVersion: z.literal(1),
    distribution: z.string().min(1),
    sourceVersion: z.string().min(1),
    targetVersion: z.string().min(1),
    createdAt: z.iso.datetime(),
    completedAt: z.iso.datetime().nullable(),
    files: z.record(
      z.string(),
      z
        .object({
          before: fingerprintSchema.nullable(),
          after: fingerprintSchema.nullable(),
        })
        .strict(),
    ),
  })
  .strict();

function inside(root: string, candidate: string): boolean {
  const relative = path.relative(root, candidate);
  return (
    relative === "" ||
    (!relative.startsWith(`..${path.sep}`) &&
      relative !== ".." &&
      !path.isAbsolute(relative))
  );
}

function assertNoSymlinkAncestors(root: string, candidate: string): void {
  const relative = path.relative(root, candidate);
  if (
    relative === "" ||
    relative.startsWith(`..${path.sep}`) ||
    relative === ".." ||
    path.isAbsolute(relative)
  ) {
    throw new Error("Release path escapes its allowed root.");
  }
  let current = root;
  for (const segment of relative.split(path.sep)) {
    current = path.join(current, segment);
    const stat = lstatIfPresent(current);
    if (stat?.isSymbolicLink()) {
      throw new Error(
        `Release path contains a symbolic link: ${path.relative(root, current)}`,
      );
    }
  }
}

function validateRelativePath(relativePath: string, label: string): string[] {
  if (
    relativePath.length === 0 ||
    relativePath.includes("\0") ||
    relativePath.includes("\\") ||
    path.posix.isAbsolute(relativePath) ||
    path.win32.isAbsolute(relativePath)
  ) {
    throw new Error(`Invalid ${label}: ${JSON.stringify(relativePath)}`);
  }
  const segments = relativePath.split("/");
  if (
    segments.some((segment) => !segment || segment === "." || segment === "..")
  ) {
    throw new Error(`Invalid ${label}: ${JSON.stringify(relativePath)}`);
  }
  return segments;
}

export function resolveSafeRelativePath(
  root: string,
  relativePath: string,
  label = "relative path",
): string {
  const rootPath = path.resolve(root);
  const segments = validateRelativePath(relativePath, label);
  const candidate = path.resolve(rootPath, ...segments);
  if (!inside(rootPath, candidate)) {
    throw new Error(
      `${label} escapes its allowed root: ${JSON.stringify(relativePath)}`,
    );
  }
  assertNoSymlinkAncestors(rootPath, candidate);
  return candidate;
}

function resolvedTrellisDir(cwd: string): string {
  const projectRoot = path.resolve(cwd);
  const trellisPath = path.join(projectRoot, ".trellis");
  const stat = fs.lstatSync(trellisPath);
  if (!stat.isDirectory() && !stat.isSymbolicLink()) {
    throw new Error("Project .trellis path is not a directory.");
  }
  const realPath = fs.realpathSync(trellisPath);
  if (!inside(projectRoot, realPath)) {
    throw new Error("Project .trellis path resolves outside the project root.");
  }
  if (!fs.statSync(realPath).isDirectory()) {
    throw new Error("Project .trellis path is not a directory.");
  }
  return realPath;
}

function assertSafeStatePath(cwd: string): string {
  const trellisDir = resolvedTrellisDir(cwd);
  const statePath = path.join(trellisDir, ".release-state.json");
  if (!inside(trellisDir, statePath)) {
    throw new Error("Release state path escapes .trellis.");
  }
  const stat = lstatIfPresent(statePath);
  if (stat?.isSymbolicLink()) {
    throw new Error("Release state path must not be a symbolic link.");
  }
  if (stat && !stat.isFile()) {
    throw new Error("Release state path is not a regular file.");
  }
  return statePath;
}

export function isSafeReleaseBackupPath(relativePath: string): boolean {
  if (
    relativePath.includes("\0") ||
    relativePath.includes("\\") ||
    path.posix.isAbsolute(relativePath) ||
    path.win32.isAbsolute(relativePath)
  ) {
    return false;
  }
  const segments = relativePath.split("/");
  if (
    segments.some(
      (segment) => segment === "" || segment === "." || segment === "..",
    )
  ) {
    return false;
  }
  return (
    segments.length === 2 &&
    segments[0] === ".trellis" &&
    /^\.backup-[A-Za-z0-9T_-]+$/.test(segments[1] ?? "")
  );
}

export function resolveReleaseBackupPath(
  cwd: string,
  relativePath: string,
): string {
  if (!isSafeReleaseBackupPath(relativePath)) {
    throw new Error(
      `Invalid release backup path: ${JSON.stringify(relativePath)}`,
    );
  }
  const trellisDir = resolvedTrellisDir(cwd);
  const backupDir = path.resolve(trellisDir, path.basename(relativePath));
  if (!inside(trellisDir, backupDir)) {
    throw new Error("Release backup path escapes .trellis.");
  }
  assertNoSymlinkAncestors(trellisDir, backupDir);
  const stat = lstatIfPresent(backupDir);
  if (stat?.isSymbolicLink()) {
    throw new Error("Release backup path must not be a symbolic link.");
  }
  if (stat && !stat.isDirectory()) {
    throw new Error("Release backup path is not a directory.");
  }
  return backupDir;
}

export function lstatIfPresent(fullPath: string): fs.Stats | null {
  try {
    return fs.lstatSync(fullPath);
  } catch (error) {
    if (
      error instanceof Error &&
      "code" in error &&
      (error as NodeJS.ErrnoException).code === "ENOENT"
    ) {
      return null;
    }
    throw error;
  }
}

function validateBackupEntryPath(relativePath: string): void {
  validateRelativePath(relativePath, "release backup entry path");
}

export function readReleaseState(cwd: string): ReleaseStateReadResult {
  let statePath: string;
  try {
    statePath = assertSafeStatePath(cwd);
  } catch (error) {
    if (
      error instanceof Error &&
      "code" in error &&
      (error as NodeJS.ErrnoException).code === "ENOENT"
    ) {
      return { status: "missing", state: null, error: null };
    }
    return {
      status: "invalid",
      state: null,
      error: error instanceof Error ? error.message : String(error),
    };
  }
  if (!fs.existsSync(statePath)) {
    return { status: "missing", state: null, error: null };
  }
  try {
    const parsed: unknown = JSON.parse(fs.readFileSync(statePath, "utf-8"));
    const result = releaseStateSchema.safeParse(parsed);
    if (!result.success) {
      return {
        status: "invalid",
        state: null,
        error: `Release state schema is unsupported or invalid: ${result.error.issues.map((issue) => issue.path.join(".") || "<root>").join(", ")}`,
      };
    }
    if (
      result.data.backupPath !== null &&
      !isSafeReleaseBackupPath(result.data.backupPath)
    ) {
      return {
        status: "invalid",
        state: null,
        error: `Release state contains an unsafe backup path: ${JSON.stringify(result.data.backupPath)}`,
      };
    }
    return { status: "valid", state: result.data, error: null };
  } catch (error) {
    return {
      status: "invalid",
      state: null,
      error: `Release state is unreadable: ${error instanceof Error ? error.message : String(error)}`,
    };
  }
}

export function assertReleaseStateCompatible(
  state: ReleaseState,
  distribution: string = PACKAGE_NAME,
  installedVersion?: string,
): void {
  if (state.distribution !== distribution) {
    throw new Error(
      `Release state belongs to ${state.distribution}, not ${distribution}. Cross-distribution recovery is not supported.`,
    );
  }
  if (
    state.status === "ready" &&
    installedVersion !== undefined &&
    installedVersion !== "unknown" &&
    state.installedVersion !== installedVersion
  ) {
    throw new Error(
      `Release state version ${state.installedVersion} does not match installed project version ${installedVersion}. Run trellis diagnose before continuing.`,
    );
  }
}

export function writeReleaseState(cwd: string, state: ReleaseState): void {
  const result = releaseStateSchema.safeParse(state);
  if (!result.success) {
    throw new Error(`Refusing invalid release state: ${result.error.message}`);
  }
  if (state.distribution !== PACKAGE_NAME) {
    throw new Error(
      "Refusing to write release state for another distribution.",
    );
  }
  if (state.backupPath !== null) {
    resolveReleaseBackupPath(cwd, state.backupPath);
  }
  const statePath = assertSafeStatePath(cwd);
  writeFileAtomic(statePath, `${JSON.stringify(state, null, 2)}\n`);
}

export function createInitialReleaseState(
  installedVersion: string,
  disabled = false,
): ReleaseState {
  return {
    schemaVersion: RELEASE_STATE_SCHEMA_VERSION,
    distribution: PACKAGE_NAME,
    installedVersion,
    status: "ready",
    phase: "ready",
    backupPath: null,
    startedAt: null,
    completedAt: null,
    error: null,
    disabled,
  };
}

export function fingerprintFile(fullPath: string): FileFingerprint | null {
  const stat = lstatIfPresent(fullPath);
  if (!stat) return null;
  if (stat.isSymbolicLink() || !stat.isFile()) {
    throw new Error(`Release backup only supports regular files: ${fullPath}`);
  }
  const content = fs.readFileSync(fullPath);
  return {
    sha256: createHash("sha256").update(content).digest("hex"),
    size: content.byteLength,
    mode: process.platform === "win32" ? 0 : stat.mode & 0o7777,
  };
}

export function writeReleaseBackupManifest(
  cwd: string,
  backupPath: string,
  manifest: ReleaseBackupManifest,
): void {
  const backupDir = resolveReleaseBackupPath(cwd, backupPath);
  const result = backupManifestSchema.safeParse(manifest);
  if (!result.success) {
    throw new Error(
      `Refusing invalid release backup manifest: ${result.error.message}`,
    );
  }
  for (const relativePath of Object.keys(manifest.files)) {
    validateBackupEntryPath(relativePath);
    resolveSafeRelativePath(
      backupDir,
      relativePath,
      "release backup entry path",
    );
  }
  const manifestPath = path.join(backupDir, RELEASE_BACKUP_MANIFEST);
  const stat = lstatIfPresent(manifestPath);
  if (stat?.isSymbolicLink() || (stat && !stat.isFile())) {
    throw new Error("Release backup manifest is not a regular file.");
  }
  writeFileAtomic(manifestPath, `${JSON.stringify(manifest, null, 2)}\n`);
}

export function readReleaseBackupManifest(
  cwd: string,
  backupPath: string,
): ReleaseBackupManifest {
  const backupDir = resolveReleaseBackupPath(cwd, backupPath);
  if (!fs.existsSync(backupDir)) {
    throw new Error(`Release backup does not exist: ${backupPath}`);
  }
  const manifestPath = path.join(backupDir, RELEASE_BACKUP_MANIFEST);
  const stat = lstatIfPresent(manifestPath);
  if (!stat || stat.isSymbolicLink() || !stat.isFile()) {
    throw new Error(
      `Release backup manifest is missing or unsafe: ${backupPath}`,
    );
  }
  const parsed: unknown = JSON.parse(fs.readFileSync(manifestPath, "utf-8"));
  const result = backupManifestSchema.safeParse(parsed);
  if (!result.success) {
    throw new Error(
      `Release backup manifest is invalid: ${result.error.message}`,
    );
  }
  if (result.data.distribution !== PACKAGE_NAME) {
    throw new Error("Release backup belongs to another distribution.");
  }
  for (const relativePath of Object.keys(result.data.files)) {
    validateBackupEntryPath(relativePath);
    resolveSafeRelativePath(
      backupDir,
      relativePath,
      "release backup entry path",
    );
  }
  return result.data;
}

export function findLatestSuccessfulBackup(
  cwd: string,
): { path: string; manifest: ReleaseBackupManifest } | null {
  const trellisDir = resolvedTrellisDir(cwd);
  const names = fs
    .readdirSync(trellisDir)
    .filter((name) => name.startsWith(".backup-"));
  const candidates: { path: string; manifest: ReleaseBackupManifest }[] = [];
  for (const name of names) {
    const backupPath = `.trellis/${name}`;
    try {
      const manifest = readReleaseBackupManifest(cwd, backupPath);
      if (manifest.completedAt) candidates.push({ path: backupPath, manifest });
    } catch {
      continue;
    }
  }
  candidates.sort((left, right) =>
    (right.manifest.completedAt ?? "").localeCompare(
      left.manifest.completedAt ?? "",
    ),
  );
  return candidates[0] ?? null;
}

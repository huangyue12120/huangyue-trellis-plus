import fs from "node:fs";
import path from "node:path";
import { randomUUID } from "node:crypto";
import { PACKAGE_NAME } from "../constants/version.js";

export const DISTRIBUTION_PATH = ".trellis/.distribution.json";

function distributionMismatch(message: string): Error {
  return new Error(
    `${message} Cross-distribution migration is not supported yet.`,
  );
}

export function requireMatchingDistribution(cwd: string): void {
  const fullPath = path.join(cwd, DISTRIBUTION_PATH);
  if (!fs.existsSync(fullPath)) {
    throw distributionMismatch(
      "This project has no product distribution identity. Upstream Trellis and AgentMemory prototype versions cannot be updated as this product.",
    );
  }

  let value: unknown;
  try {
    value = JSON.parse(fs.readFileSync(fullPath, "utf-8"));
  } catch (error) {
    throw new Error(
      `Project distribution identity is unreadable: ${(error as Error).message}`,
      { cause: error },
    );
  }

  if (
    value === null ||
    typeof value !== "object" ||
    !("schema_version" in value) ||
    value.schema_version !== 1 ||
    !("package_name" in value) ||
    value.package_name !== PACKAGE_NAME
  ) {
    throw distributionMismatch(
      `Project distribution identity does not match ${PACKAGE_NAME}.`,
    );
  }
}

/**
 * Guard initialization of an existing workflow directory.
 *
 * A project with `.trellis/.version` but no product identity predates this
 * distribution (upstream Trellis or the AgentMemory prototype). Re-initializing
 * it would silently relabel its history, so refuse instead. Directories with
 * neither file are partial/aborted initializations and remain recoverable.
 */
export function requireCompatibleDistributionForInit(cwd: string): void {
  const distributionPath = path.join(cwd, DISTRIBUTION_PATH);
  if (fs.existsSync(distributionPath)) {
    requireMatchingDistribution(cwd);
    return;
  }

  const versionPath = path.join(cwd, ".trellis", ".version");
  if (fs.existsSync(versionPath)) {
    throw distributionMismatch(
      "This project was initialized by another distribution and has no product distribution identity.",
    );
  }
}

export function writeDistributionIdentity(cwd: string): void {
  const fullPath = path.join(cwd, DISTRIBUTION_PATH);
  const temporaryPath = `${fullPath}.${randomUUID()}.tmp`;
  try {
    fs.writeFileSync(
      temporaryPath,
      `${JSON.stringify({ schema_version: 1, package_name: PACKAGE_NAME }, null, 2)}\n`,
      { flag: "wx" },
    );
    fs.renameSync(temporaryPath, fullPath);
  } finally {
    fs.rmSync(temporaryPath, { force: true });
  }
}

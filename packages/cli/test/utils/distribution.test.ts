import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import {
  DISTRIBUTION_PATH,
  requireCompatibleDistributionForInit,
  requireMatchingDistribution,
  writeDistributionIdentity,
} from "../../src/utils/distribution.js";
import { PACKAGE_NAME } from "../../src/constants/version.js";

const temporaryDirectories: string[] = [];

afterEach(() => {
  for (const directory of temporaryDirectories.splice(0)) {
    fs.rmSync(directory, { recursive: true, force: true });
  }
});

function createProject(): string {
  const directory = fs.mkdtempSync(
    path.join(os.tmpdir(), "trellis-distribution-"),
  );
  fs.mkdirSync(path.join(directory, ".trellis"), { recursive: true });
  temporaryDirectories.push(directory);
  return directory;
}

describe("distribution identity", () => {
  it("writes and verifies the product identity atomically", () => {
    const cwd = createProject();

    writeDistributionIdentity(cwd);

    expect(fs.readFileSync(path.join(cwd, DISTRIBUTION_PATH), "utf8")).toBe(
      `{\n  "schema_version": 1,\n  "package_name": "${PACKAGE_NAME}"\n}\n`,
    );
    expect(() => requireMatchingDistribution(cwd)).not.toThrow();
  });

  it("rejects a missing identity instead of guessing an installation history", () => {
    const cwd = createProject();

    expect(() => requireMatchingDistribution(cwd)).toThrow(
      "no product distribution identity",
    );
  });

  it("rejects an upstream or foreign distribution identity", () => {
    const cwd = createProject();
    fs.writeFileSync(
      path.join(cwd, DISTRIBUTION_PATH),
      JSON.stringify({
        schema_version: 1,
        package_name: "@mindfoldhq/trellis",
      }),
    );

    expect(() => requireMatchingDistribution(cwd)).toThrow(
      `does not match ${PACKAGE_NAME}`,
    );
  });

  it("reports unreadable identity JSON instead of leaking a parse error", () => {
    const cwd = createProject();
    fs.writeFileSync(path.join(cwd, DISTRIBUTION_PATH), "{ not json");

    expect(() => requireMatchingDistribution(cwd)).toThrow(
      "Project distribution identity is unreadable",
    );
  });
});

describe("init distribution boundary", () => {
  it("accepts a fresh directory", () => {
    const cwd = createProject();

    expect(() => requireCompatibleDistributionForInit(cwd)).not.toThrow();
  });

  it("accepts a partial initialization without a version stamp", () => {
    const cwd = createProject();
    fs.mkdirSync(path.join(cwd, ".trellis", "tasks"), { recursive: true });

    expect(() => requireCompatibleDistributionForInit(cwd)).not.toThrow();
  });

  it("accepts an existing product project", () => {
    const cwd = createProject();
    writeDistributionIdentity(cwd);
    fs.writeFileSync(path.join(cwd, ".trellis", ".version"), "0.2.0");

    expect(() => requireCompatibleDistributionForInit(cwd)).not.toThrow();
  });

  it("refuses to relabel an existing upstream project as the product", () => {
    const cwd = createProject();
    fs.writeFileSync(path.join(cwd, ".trellis", ".version"), "0.6.17");

    expect(() => requireCompatibleDistributionForInit(cwd)).toThrow(
      "initialized by another distribution",
    );
  });

  it("refuses when an existing identity belongs to another distribution", () => {
    const cwd = createProject();
    fs.writeFileSync(
      path.join(cwd, DISTRIBUTION_PATH),
      JSON.stringify({
        schema_version: 1,
        package_name: "@mindfoldhq/trellis",
      }),
    );

    expect(() => requireCompatibleDistributionForInit(cwd)).toThrow(
      `does not match ${PACKAGE_NAME}`,
    );
  });
});

import fs from "node:fs";
import path from "node:path";
import readline from "node:readline";

import { PACKAGE_NAME, VERSION } from "../constants/version.js";
import { getConfiguredPlatforms } from "../configurators/index.js";
import { DIR_NAMES } from "../constants/paths.js";
import { DISTRIBUTION_PATH } from "../utils/distribution.js";
import {
  assertReleaseStateCompatible,
  readReleaseBackupManifest,
  readReleaseState,
  type ReleaseState,
} from "../utils/release-state.js";

export interface DiagnoseReport {
  schemaVersion: 1;
  project: {
    initialized: boolean;
    distribution: string | null;
    installedVersion: string;
    cliVersion: string;
  };
  release: {
    status: "missing" | "ready" | "in_progress" | "invalid";
    phase: string | null;
    disabled: boolean;
    backupPath: string | null;
    startedAt: string | null;
    completedAt: string | null;
    error: string | null;
    diagnostic: string | null;
  };
  platforms: string[];
  backup: {
    status: "missing" | "valid" | "incomplete" | "invalid";
    path: string | null;
    diagnostic: string | null;
  };
  manifest: {
    status: "missing" | "valid" | "invalid";
    trackedFiles: number;
    diagnostic: string | null;
  };
  protectedPaths: string[];
  memory: {
    eventsPath: string;
    status: "missing" | "readable" | "invalid";
    eventCount: number;
    malformedLines: number;
  };
}

const PROTECTED_PATHS = [
  ".trellis/workspace/",
  ".trellis/tasks/",
  ".trellis/spec/",
  ".trellis/.developer",
  ".trellis/.current-task",
  ".agent-memory/",
  ".codex/agent-memory.json",
];

function readDistribution(cwd: string): string | null {
  const fullPath = path.join(cwd, DISTRIBUTION_PATH);
  if (!fs.existsSync(fullPath)) return null;
  try {
    const value: unknown = JSON.parse(fs.readFileSync(fullPath, "utf-8"));
    if (
      value &&
      typeof value === "object" &&
      "package_name" in value &&
      typeof value.package_name === "string"
    ) {
      return value.package_name;
    }
  } catch {
    return "unreadable";
  }
  return "invalid";
}

function readManifest(cwd: string): DiagnoseReport["manifest"] {
  const fullPath = path.join(cwd, DIR_NAMES.WORKFLOW, ".template-hashes.json");
  if (!fs.existsSync(fullPath)) {
    return { status: "missing", trackedFiles: 0, diagnostic: null };
  }
  try {
    const value: unknown = JSON.parse(fs.readFileSync(fullPath, "utf-8"));
    if (
      !value ||
      typeof value !== "object" ||
      !("__version" in value) ||
      value.__version !== 2 ||
      !("hashes" in value) ||
      !value.hashes ||
      typeof value.hashes !== "object" ||
      Array.isArray(value.hashes)
    ) {
      return {
        status: "invalid",
        trackedFiles: 0,
        diagnostic: "Template hash manifest does not match schema v2.",
      };
    }
    const entries = Object.entries(value.hashes);
    if (entries.some(([, hash]) => typeof hash !== "string")) {
      return {
        status: "invalid",
        trackedFiles: 0,
        diagnostic: "Template hash manifest contains a non-string hash.",
      };
    }
    return { status: "valid", trackedFiles: entries.length, diagnostic: null };
  } catch (error) {
    return {
      status: "invalid",
      trackedFiles: 0,
      diagnostic: error instanceof Error ? error.message : String(error),
    };
  }
}

async function readMemoryEvents(
  cwd: string,
): Promise<DiagnoseReport["memory"]> {
  let storeLocation = ".agent-memory";
  const configPath = path.join(cwd, ".codex", "agent-memory.json");
  if (fs.existsSync(configPath)) {
    try {
      const config: unknown = JSON.parse(fs.readFileSync(configPath, "utf-8"));
      if (
        config &&
        typeof config === "object" &&
        !Array.isArray(config) &&
        "store" in config &&
        typeof config.store === "string" &&
        config.store.trim().length > 0
      ) {
        storeLocation = config.store;
      }
    } catch {
      return {
        eventsPath: ".codex/agent-memory.json",
        status: "invalid",
        eventCount: 0,
        malformedLines: 0,
      };
    }
  }
  if (process.env.AGENT_MEMORY_STORE?.trim()) {
    storeLocation = process.env.AGENT_MEMORY_STORE.trim();
  }
  const eventsPath = path.resolve(cwd, storeLocation, "events.jsonl");
  const relativePath = path.relative(cwd, eventsPath) || "events.jsonl";
  if (!fs.existsSync(eventsPath)) {
    return {
      eventsPath: relativePath,
      status: "missing",
      eventCount: 0,
      malformedLines: 0,
    };
  }
  let eventCount = 0;
  let malformedLines = 0;
  try {
    const lines = readline.createInterface({
      input: fs.createReadStream(eventsPath, { encoding: "utf-8" }),
      crlfDelay: Infinity,
    });
    for await (const line of lines) {
      if (!line.trim()) continue;
      try {
        const event: unknown = JSON.parse(line);
        if (
          !event ||
          typeof event !== "object" ||
          Array.isArray(event) ||
          !("schema_version" in event) ||
          event.schema_version !== 1
        ) {
          throw new Error("unsupported event schema");
        }
        eventCount += 1;
      } catch {
        malformedLines += 1;
      }
    }
    return {
      eventsPath: relativePath,
      status: malformedLines === 0 ? "readable" : "invalid",
      eventCount,
      malformedLines,
    };
  } catch {
    return {
      eventsPath: relativePath,
      status: "invalid",
      eventCount,
      malformedLines,
    };
  }
}

function stateFields(state: ReleaseState): DiagnoseReport["release"] {
  return {
    status: state.status,
    phase: state.phase,
    disabled: state.disabled,
    backupPath: state.backupPath,
    startedAt: state.startedAt,
    completedAt: state.completedAt,
    error: state.error,
    diagnostic: null,
  };
}

function readBackup(
  cwd: string,
  backupPath: string | null,
): DiagnoseReport["backup"] {
  if (backupPath === null) {
    return { status: "missing", path: null, diagnostic: null };
  }
  try {
    const manifest = readReleaseBackupManifest(cwd, backupPath);
    return {
      status: manifest.completedAt ? "valid" : "incomplete",
      path: backupPath,
      diagnostic: manifest.completedAt
        ? null
        : "Update is incomplete. Retry trellis update with the same CLI.",
    };
  } catch (error) {
    return {
      status: "invalid",
      path: backupPath,
      diagnostic: error instanceof Error ? error.message : String(error),
    };
  }
}

export async function diagnose(
  options: { json?: boolean } = {},
  cwd = process.cwd(),
): Promise<DiagnoseReport> {
  const versionPath = path.join(cwd, DIR_NAMES.WORKFLOW, ".version");
  const workflowPath = path.join(cwd, DIR_NAMES.WORKFLOW, "workflow.md");
  const installedVersion = fs.existsSync(versionPath)
    ? fs.readFileSync(versionPath, "utf-8").trim() || "unknown"
    : "unknown";
  const distribution = readDistribution(cwd);
  const stateResult = readReleaseState(cwd);
  let release: DiagnoseReport["release"];
  if (stateResult.status === "valid") {
    release = stateFields(stateResult.state);
    try {
      assertReleaseStateCompatible(
        stateResult.state,
        PACKAGE_NAME,
        installedVersion,
      );
    } catch (error) {
      release.diagnostic =
        error instanceof Error ? error.message : String(error);
    }
  } else if (stateResult.status === "invalid") {
    release = {
      status: "invalid",
      phase: null,
      disabled: false,
      backupPath: null,
      startedAt: null,
      completedAt: null,
      error: null,
      diagnostic: stateResult.error,
    };
  } else {
    release = {
      status: "missing",
      phase: null,
      disabled: false,
      backupPath: null,
      startedAt: null,
      completedAt: null,
      error: null,
      diagnostic: null,
    };
  }

  const report: DiagnoseReport = {
    schemaVersion: 1,
    project: {
      initialized: fs.existsSync(workflowPath),
      distribution,
      installedVersion,
      cliVersion: VERSION,
    },
    release,
    backup: readBackup(cwd, release.backupPath),
    platforms: [...getConfiguredPlatforms(cwd)].sort(),
    manifest: readManifest(cwd),
    protectedPaths: [...PROTECTED_PATHS],
    memory: await readMemoryEvents(cwd),
  };

  if (options.json) {
    console.log(JSON.stringify(report, null, 2));
  } else {
    console.log("Trellis diagnostics");
    console.log(
      `Project: ${report.project.initialized ? "initialized" : "not initialized"}`,
    );
    console.log(`Distribution: ${report.project.distribution ?? "missing"}`);
    console.log(
      `Version: ${report.project.installedVersion} (CLI ${report.project.cliVersion})`,
    );
    console.log(
      `Release state: ${report.release.status}${report.release.phase ? ` / ${report.release.phase}` : ""}`,
    );
    console.log(
      `Supported hooks and update notices: ${report.release.disabled ? "disabled" : "enabled"}`,
    );
    console.log(
      `Release backup: ${report.backup.status}${report.backup.path ? ` (${report.backup.path})` : ""}`,
    );
    console.log(
      `Template manifest: ${report.manifest.status} (${report.manifest.trackedFiles} files)`,
    );
    console.log(
      `Platforms: ${report.platforms.length > 0 ? report.platforms.join(", ") : "none detected"}`,
    );
    console.log(
      `Memory JSONL: ${report.memory.status} (${report.memory.eventCount} events, ${report.memory.malformedLines} malformed lines)`,
    );
    if (report.release.diagnostic)
      console.log(`Release diagnostic: ${report.release.diagnostic}`);
    if (report.release.error)
      console.log(`Last update error: ${report.release.error}`);
    if (report.backup.diagnostic)
      console.log(`Backup diagnostic: ${report.backup.diagnostic}`);
  }
  return report;
}

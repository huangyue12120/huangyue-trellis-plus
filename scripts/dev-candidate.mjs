import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createHash, randomUUID } from "node:crypto";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { parseDevVersion, PRODUCT_PACKAGES } from "../packages/cli/scripts/release-policy.js";
import { verifyPackage } from "./release-artifacts.mjs";
import { BUNDLE_FILES, INSTALLER, validateBundle } from "./dev-candidate-evidence.mjs";

export { validateBundle } from "./dev-candidate-evidence.mjs";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const PYTHON = process.platform === "win32" ? "python" : "python3";

function requireState(condition, message) {
  if (!condition) throw new Error(message);
}

function digest(value, algorithm = "sha256") {
  return createHash(algorithm).update(value).digest(algorithm === "sha512" ? "base64" : "hex");
}

function writeJSON(filename, value) {
  fs.writeFileSync(filename, JSON.stringify(value, null, 2) + "\n", { mode: 0o600 });
}

function readJSON(filename) {
  return JSON.parse(fs.readFileSync(filename, "utf8"));
}

function safePath(filename) {
  const absolute = path.resolve(filename);
  let current = absolute;
  while (true) {
    try {
      requireState(!fs.lstatSync(current).isSymbolicLink(), "Symlink path refused");
    } catch (error) {
      if (error.code !== "ENOENT") throw error;
    }
    const parent = path.dirname(current);
    if (parent === current) return absolute;
    current = parent;
  }
}

export function runCandidate({ output, baselineDirectory, storeDirectory }) {
  const destination = safePath(output || fs.mkdtempSync(path.join(os.tmpdir(), "agentmemory-dev-candidate-")));
  requireState(destination !== ROOT && !destination.startsWith(ROOT + path.sep), "Candidate work must be outside the source checkout");
  requireState(!fs.existsSync(destination) || fs.readdirSync(destination).length === 0, "Candidate output must be empty");
  fs.mkdirSync(destination, { recursive: true, mode: 0o700 });
  const artifacts = path.join(destination, "artifacts");
  const consumer = path.join(destination, "consumer");
  const project = path.join(destination, "project");
  const traceStore = path.join(destination, "trace-store");
  const memoryStore = path.join(destination, "memory-store");
  const evidence = path.join(destination, "evidence");
  for (const directory of [artifacts, consumer, project, evidence]) fs.mkdirSync(directory, { mode: 0o700 });
  const commands = [];
  const scenarios = [];
  const environment = {
    ...process.env, CI: "true", NO_COLOR: "1", PYTHONDONTWRITEBYTECODE: "1",
    AGENT_MEMORY_TRACE: "0", AGENT_MEMORY_TRACE_STORE: traceStore,
    AGENT_MEMORY_TRACE_SESSION_ID: "synthetic-session", AGENT_MEMORY_TRACE_PROJECT_ID: "synthetic-project",
    AGENT_MEMORY_TRACE_WORKTREE_ID: "synthetic-worktree", CODEX_SESSION_ID: "synthetic-session",
    CODEX_THREAD_ID: "synthetic-session", TRELLIS_CONTEXT_ID: "synthetic-candidate-session",
    AGENT_MEMORY_STORE: memoryStore, AGENT_MEMORY_TRACE_PARENT_ID: "",
    AGENT_MEMORY_CANDIDATE_FIXTURE_ROOT: destination,
  };
  delete environment.AGENT_MEMORY_TRACE_RUN_ID;
  delete environment.PYTHONPATH;
  const execute = (identifier, executable, argumentsList, cwd = project, options = {}) => {
    const started = Date.now();
    const result = spawnSync(executable, argumentsList, {
      cwd, env: environment, encoding: "utf8", timeout: 180000, maxBuffer: 16 * 1024 * 1024, ...options,
    });
    commands.push({
      id: identifier, executable: path.basename(executable), argv_sha256: digest(JSON.stringify(argumentsList)),
      exit_code: result.status, expected_exit_code: 0, duration_ms: Date.now() - started,
      stdout_sha256: digest(result.stdout || ""), stderr_sha256: digest(result.stderr || ""),
      stdout_bytes: Buffer.byteLength(result.stdout || ""), stderr_bytes: Buffer.byteLength(result.stderr || ""),
      process_error: result.error?.code || null, source: "observed",
    });
    requireState(!result.error && result.status === 0, `${identifier} failed (${result.error?.code || result.status}); command receipt recorded`);
    return (result.stdout || "").trim();
  };
  const scenario = (id) => scenarios.push({ id, status: "passed", source: "observed" });
  try {
    const version = readJSON(path.join(ROOT, "packages/cli/package.json")).version;
    parseDevVersion(version);
    requireState(readJSON(path.join(ROOT, "packages/core/package.json")).version === version, "Candidate pair versions differ");
    const managerVersion = execute("pnpm_version", "pnpm", ["--version"], ROOT);
    requireState(`pnpm@${managerVersion}` === readJSON(path.join(ROOT, "package.json")).packageManager,
      "Candidate manager must match pinned pnpm");
    const environmentSummary = {
      node: execute("node_version", process.execPath, ["--version"], ROOT).replace(/^v/, ""),
      pnpm: managerVersion, python: execute("python_version", PYTHON, ["--version"], ROOT).replace(/^Python /, ""),
      npm: execute("npm_version", "npm", ["--version"], ROOT), platform: process.platform, arch: process.arch,
    };
    const sourceCommit = execute("source_commit", "git", ["rev-parse", "HEAD"], ROOT);
    const sourceStatus = execute("source_status", "git", ["status", "--porcelain=v1", "--untracked-files=all"], ROOT);
    const sourceDiff = execute("source_diff", "git", ["diff", "--binary", "HEAD"], ROOT);
    const releaseRef = execute("source_ref", "git", ["branch", "--show-current"], ROOT);
    requireState(releaseRef === "v0.7-dev", "Candidate source must be the configured dev ref");
    const baselineRoot = safePath(baselineDirectory);
    const baselineReceipt = readJSON(path.join(baselineRoot, "baseline-receipt.json"));
    const baseline = {};
    const candidate = {};
    const inventories = [];
    for (const [key, name] of Object.entries(PRODUCT_PACKAGES)) {
      const entry = baselineReceipt.packages.find((item) => item.key === key && item.name === name);
      requireState(entry && entry.registry_integrity_match === true && /^[^/\\]+\.tgz$/.test(entry.filename), "Missing verified published baseline");
      const filename = safePath(path.join(baselineRoot, entry.filename));
      requireState(digest(fs.readFileSync(filename)) === entry.sha256 &&
        `sha512-${digest(fs.readFileSync(filename), "sha512")}` === entry.integrity, "Baseline integrity mismatch");
      baseline[key] = { ...entry, filename };
      execute(`pack_${key}`, "pnpm", ["pack", "--pack-destination", artifacts], path.join(ROOT, "packages", key));
      const archive = fs.readdirSync(artifacts).find((item) => {
        if (!item.endsWith(".tgz")) return false;
        const metadata = JSON.parse(execute(`inspect_${key}`, "tar", ["-xOf", path.join(artifacts, item), "package/package.json"]));
        return metadata.name === name && metadata.version === version;
      });
      requireState(archive, "Missing candidate tarball");
      const packed = path.join(artifacts, archive);
      verifyPackage(packed, key, version);
      const files = execute(`list_${key}`, "tar", ["-tzf", packed]).split("\n").sort();
      requireState(files.every((item) => item.startsWith("package/") && !item.includes("..") &&
        !/(^|\/)(?:\.agent-memory|\.git|\.env|research|backups|private-memory)(\/|$)|(?:^|\/)\.trellis\/(?:tasks|workspace|memory)(\/|$)/.test(item)),
      "Candidate package contains unreviewed local data");
      candidate[key] = {
        key, name, version, filename: packed, sha256: digest(fs.readFileSync(packed)),
        integrity: `sha512-${digest(fs.readFileSync(packed), "sha512")}`,
      };
      inventories.push({ key, name, version, files, sha256: candidate[key].sha256 });
    }
    requireState(baseline.core.version === baseline.cli.version, "Published baseline pair versions differ");
    scenario("pack_exact_candidate_pair");
    const installPair = (pair, label) => {
      writeJSON(path.join(consumer, "package.json"), {
        name: "isolated-dev-observability-consumer", private: true,
        packageManager: `pnpm@${managerVersion}`,
        dependencies: Object.fromEntries(Object.values(pair).map((item) => [item.name, `file:${item.filename}`])),
        pnpm: { overrides: { "@mindfoldhq/trellis-core": `file:${pair.core.filename}` } },
      });
      const install = ["install", "--offline", "--ignore-scripts", "--no-frozen-lockfile", "--reporter=append-only"];
      if (storeDirectory) install.push("--store-dir", safePath(storeDirectory));
      requireState(execute(`${label}_manager_version`, "pnpm", ["--version"], consumer) === managerVersion,
        "Consumer manager must match pinned pnpm");
      execute(label, "pnpm", install, consumer);
      const cliRoot = fs.realpathSync(path.join(consumer, "node_modules", PRODUCT_PACKAGES.cli));
      const core = readJSON(path.join(consumer, "node_modules", PRODUCT_PACKAGES.core, "package.json"));
      const alias = readJSON(path.join(cliRoot, "..", "..", "@mindfoldhq/trellis-core/package.json"));
      requireState(core.name === PRODUCT_PACKAGES.core && alias.name === core.name &&
        core.version === pair.core.version && alias.version === core.version, "Installed product core alias mismatch");
      const executable = path.join(cliRoot, "bin/trellis.js");
      requireState(execute(`${label}_version`, process.execPath, [executable, "--version"]).split("\n").at(-1) === pair.cli.version,
        "Installed CLI version mismatch");
      scenario(label);
      return executable;
    };
    execute("project_git_init", "git", ["init", "-q"]);
    let cli = installPair(baseline, "install_published_baseline_pair");
    execute("baseline_init", process.execPath, [cli, "init", "--codex", "--opencode", "--claude", "-y", "-u", "synthetic-dev", "--no-monorepo"]);
    scenario("initialize_published_baseline_project");
    cli = installPair(candidate, "upgrade_candidate_pair");
    execute("candidate_update", process.execPath, [cli, "update", "--force"]);
    requireState(fs.readFileSync(path.join(project, ".trellis/.version"), "utf8").trim() === version, "Candidate project update version mismatch");
    requireState(fs.existsSync(path.join(project, ".trellis/scripts/agent_memory/workflow_trace.py")), "Installed trace runtime missing");
    scenario("update_existing_project_from_tarball");
    environment.PYTHONPATH = path.join(project, ".trellis/scripts");
    const traceCommand = ["-m", "agent_memory.workflow_trace", "--store", traceStore];
    const enabled = JSON.parse(execute("trace_enable", PYTHON, [...traceCommand, "enable"]));
    environment.AGENT_MEMORY_TRACE = "1";
    environment.AGENT_MEMORY_TRACE_RUN_ID = enabled.run_id;
    for (const operation of ["plan", "pack", "install", "update"]) {
      execute(`trace_release_${operation}`, PYTHON, [...traceCommand, "event", "--component", "release",
        "--operation", `release.${operation}`, "--status", "passed", "--source", "observed"]);
    }
    const workflowOutput = path.join(destination, "synthetic-workflow.json");
    execute("installed_workflow", PYTHON, [
      path.join(ROOT, "packages/cli/test/scripts/dev-observability-workflow.py"),
      "--project", project, "--store", memoryStore, "--output", workflowOutput,
    ], project, { timeout: 120000 });
    const workflow = readJSON(workflowOutput);
    scenarios.push(...workflow.scenarios);
    commands.push(...workflow.commands);
    const traceFile = path.join(traceStore, "workflow-traces", enabled.run_id, "events.jsonl");
    const traceContents = fs.readFileSync(traceFile);
    const report = JSON.parse(execute("trace_report", PYTHON, [...traceCommand, "report", "--run", enabled.run_id]));
    requireState(report.unknown > 0 && report.unknown_spans > 0 && report.host_gaps.length >= 5,
      "Missing-terminal and live host gaps must remain unknown");
    fs.writeFileSync(path.join(evidence, "workflow-events.jsonl"), traceContents, { mode: 0o600 });
    writeJSON(path.join(evidence, "trace-report.json"), report);
    const memoryLedger = path.join(memoryStore, "events.jsonl");
    const memoryBefore = digest(fs.readFileSync(memoryLedger));
    execute("trace_disable", PYTHON, [...traceCommand, "disable"]);
    environment.AGENT_MEMORY_TRACE = "0";
    execute("normal_memory_smoke", PYTHON, ["-m", "agent_memory", "--store", memoryStore,
      "--scope", path.join(destination, "synthetic-scope.json"), "sync"]);
    requireState(digest(fs.readFileSync(traceFile)) === digest(traceContents), "Disabled tracing still writes");
    requireState(digest(fs.readFileSync(memoryLedger)) === memoryBefore, "Normal smoke unexpectedly rewrites ledger");
    scenario("normal_mode_silent_memory_smoke");
    execute("trace_cleanup", PYTHON, [...traceCommand, "cleanup", "--run", enabled.run_id]);
    requireState(!fs.existsSync(traceFile) && digest(fs.readFileSync(memoryLedger)) === memoryBefore, "Cleanup changed durable memory");
    scenario("trace_cleanup_preserves_memory");
    cli = installPair(baseline, "downgrade_published_baseline_pair");
    execute("baseline_downgrade_update", process.execPath, [cli, "update", "--force", "--allow-downgrade"]);
    requireState(fs.readFileSync(path.join(project, ".trellis/.version"), "utf8").trim() === baseline.cli.version,
      "Downgraded project version mismatch");
    execute("baseline_normal_smoke", process.execPath, [cli, "--help"]);
    requireState(digest(fs.readFileSync(memoryLedger)) === memoryBefore, "Downgrade changed durable memory");
    requireState(!fs.existsSync(traceFile), "Downgrade recreated disabled trace");
    scenario("downgrade_project_and_normal_smoke");
    writeJSON(path.join(evidence, "package-files.json"), inventories);
    writeJSON(path.join(evidence, "command-receipts.json"), commands);
    writeJSON(path.join(evidence, "scenario-ledger.json"), scenarios.map((item) => ({
      ...item,
      limitation: item.source === "host_unavailable" ? "live_host_unavailable" :
        item.source === "observed" ? "local_installation_only" : "synthetic_stimulus_not_live_host_delivery",
      evidence_refs: (item.source === "host_unavailable" ? ["workflow-events.jsonl"] :
        item.source === "observed" ? ["command-receipts.json"] : ["workflow-events.jsonl", "command-receipts.json"])
        .map((filename) => ({ path: filename, sha256: digest(fs.readFileSync(path.join(evidence, filename))) })),
    })));
    writeJSON(path.join(evidence, "candidate-summary.json"), {
      schema_version: 1, run_id: randomUUID(), trace_run_id: enabled.run_id, version, baseline_version: baseline.cli.version,
      source_commit: sourceCommit, source_worktree_dirty: sourceStatus.length > 0,
      source_status_sha256: digest(sourceStatus), source_tracked_diff_sha256: digest(sourceDiff),
      release_ref: releaseRef, tag: `v${version}`, environment: environmentSummary,
      debug: { enabled_for_run: true, disabled_after_run: true, trace_deleted: true, external_store: true,
        retention_max_bytes_per_run: 1048576, retention_max_runs: 20 },
      fixture_sha256: digest(fs.readFileSync(path.join(ROOT, "packages/cli/test/scripts/dev-observability-workflow.py"))),
      release_ready: false, public_side_effects: false,
      candidate_packages: Object.values(candidate).map(({ filename, ...metadata }) => ({ ...metadata, filename: path.basename(filename) })),
      baseline_receipt_sha256: digest(fs.readFileSync(path.join(baselineRoot, "baseline-receipt.json"))),
      installer: INSTALLER,
      memory_ledger_sha256_before_cleanup_and_downgrade: memoryBefore,
      memory_ledger_sha256_after_cleanup_and_downgrade: digest(fs.readFileSync(memoryLedger)),
      gates: {
        clean_tagged_source: "blocked_no_authorized_tag_or_clean_commit",
        full_source_public_scope: "blocked_pending_exact_path_blob_review",
        offline_source_rebuild: "not_run_without_approved_source_bundle",
        oidc_publish: "not_run_no_publication_authorization",
      },
      limitations: workflow.limitations,
    });
    const files = [...BUNDLE_FILES].sort().map((filename) => {
      const content = fs.readFileSync(path.join(evidence, filename));
      return { path: filename, bytes: content.length, sha256: digest(content) };
    });
    writeJSON(path.join(evidence, "bundle.json"), { schema_version: 1, redaction: "body_free", files });
    const validation = validateBundle(evidence);
    return { output: destination, evidence, validation, release_ready: false };
  } catch (error) {
    writeJSON(path.join(destination, "failure-receipts.json"), { commands, scenarios, release_ready: false, failure_code: "candidate_run_failed" });
    throw error;
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    const argumentsList = process.argv.slice(2);
    const options = {};
    const flags = { "--output": "output", "--baseline-dir": "baselineDirectory", "--store-dir": "storeDirectory" };
    if (argumentsList[0] === "verify" && argumentsList.length === 2) {
      console.log(JSON.stringify(validateBundle(argumentsList[1]), null, 2));
    } else {
      for (let index = 0; index < argumentsList.length; index += 2) {
        requireState(flags[argumentsList[index]] && argumentsList[index + 1], "Expected --baseline-dir, --output or --store-dir");
        options[flags[argumentsList[index]]] = argumentsList[index + 1];
      }
      requireState(options.baselineDirectory, "Verified published --baseline-dir is required");
      console.log(JSON.stringify(runCandidate(options), null, 2));
    }
  } catch (error) {
    console.error(`dev-candidate: ${error.message}`);
    process.exitCode = 1;
  }
}

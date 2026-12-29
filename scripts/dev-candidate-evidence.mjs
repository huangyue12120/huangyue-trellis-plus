import fs from "node:fs";
import path from "node:path";
import { createHash } from "node:crypto";
import { isDeepStrictEqual } from "node:util";
import { parseDevVersion, PRODUCT_PACKAGES } from "../packages/cli/scripts/release-policy.js";

export const BUNDLE_FILES = [
  "candidate-summary.json", "scenario-ledger.json", "command-receipts.json",
  "package-files.json", "trace-report.json", "workflow-events.jsonl",
];
export const INSTALLER = "pinned pnpm offline local tarballs with consumer-only exact product core alias override";
export const LIMITATIONS = [
  "Hook envelopes, prompts and skill invocations are synthetic; local runtime stages are observed.",
  "No live host delivery, trust, actual compaction or real agent dispatch is asserted.",
];
export const SCENARIO_IDS = [
  "pack_exact_candidate_pair", "install_published_baseline_pair", "initialize_published_baseline_project",
  "upgrade_candidate_pair", "update_existing_project_from_tarball", "task_create", "task_start", "task_current",
  "memory_install", ...["SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "PreCompact",
    "PostCompact", "SubagentStart", "SubagentStop", "Stop", "SessionEnd"].map((name) => `hook_${name}`),
  "memory_capture", "memory_sync", "memory_semantic", "memory_checkpoint", "memory_recover_reopened",
  "tool_nonzero", "tool_retry", "agent_timeout", "missing_terminal", "hook_diagnostics",
  ...["hook", "skill", "tool", "agent", "compact"].map((name) => `live_host_${name}`),
  "normal_mode_silent_memory_smoke", "trace_cleanup_preserves_memory", "downgrade_published_baseline_pair",
  "downgrade_project_and_normal_smoke",
];
const OBSERVED_SCENARIOS = new Set([
  "pack_exact_candidate_pair", "install_published_baseline_pair", "initialize_published_baseline_project",
  "upgrade_candidate_pair", "update_existing_project_from_tarball", "normal_mode_silent_memory_smoke",
  "trace_cleanup_preserves_memory", "downgrade_published_baseline_pair", "downgrade_project_and_normal_smoke",
]);
const COMMAND_IDS = new Set([
  ...SCENARIO_IDS, "pnpm_version", "node_version", "python_version", "npm_version", "pack_core", "pack_cli",
  "inspect_core", "inspect_cli", "list_core", "list_cli", "project_git_init",
  "install_published_baseline_pair_version", "upgrade_candidate_pair_version", "baseline_init",
  "candidate_update", "trace_enable", "installed_workflow", "trace_report", "trace_disable",
  "normal_memory_smoke", "trace_cleanup", "downgrade_published_baseline_pair_version",
  "baseline_downgrade_update", "baseline_normal_smoke", "source_commit", "source_status", "source_diff",
  "source_ref",
  ...["install_published_baseline_pair", "upgrade_candidate_pair", "downgrade_published_baseline_pair"]
    .map((name) => `${name}_manager_version`),
  ...["plan", "pack", "install", "update"].map((name) => `trace_release_${name}`),
]);
const COMPONENTS = new Set("task hook skill tool agent compact memory checkpoint recovery release".split(" "));
const STATUSES = new Set("started passed failed skipped not_triggered not_delivered unknown".split(" "));
const SOURCES = new Set(["observed", "synthetic", "host_unavailable"]);
const REASONS = new Set("observed completed nonzero_exit exception timeout host_unavailable missing_terminal disabled deferred unknown".split(" "));
const OPERATIONS = new Set([
  ..."create start current finish archive rename set-meta set-branch set-base-branch set-scope add-subtask remove-subtask list list-archive add-context validate list-context".split(" ").map((name) => `task.${name}`),
  ..."capture sync semantic checkpoint recover hook auto-hook doctor capabilities diagnostics install trellis engineering-record engineering-transition engineering-handoff engineering-resume engineering-status engineering-recover verification-start verification-terminal verification-failure verification-assess verification-reevaluate deliberation-record intent-view intent-render correction-view correction-render manifest project-create project-review project-lifecycle project-conflict project-resolve-conflict project-retrieve project-render project-status disclosure-preview disclosure-authorize disclosure-audit purge-preview purge-execute purge-restore retention".split(" ").map((name) => `memory.${name}`),
  ..."started disabled store_initializing lock_pending lock_acquired binding_pending capture_pending persisted snapshot_pending snapshot checkpoint_pending checkpoint recovery_pending recovery checkpoint_lag derived_work_deferred deferred_with_lag complete complete_with_lag failed_unknown".split(" ").map((name) => `hook.${name}`),
  ..."trace.run skill.invoke tool.invoke agent.invoke compact.pre compact.post host.boundary opencode.debug release.plan release.build release.pack release.install release.update release.rollback release.evidence unknown".split(" "),
]);
const EVENT_FIELDS = "schema_version run_id event_id parent_event_id timestamp sequence component operation event_kind status duration_ms attempt scope_hashes input_hash output_hash reason_code source artifact_refs redaction";
const HASH = /^[a-f0-9]{64}$/;
const UUID = /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/;
const GATES = {
  clean_tagged_source: "blocked_no_authorized_tag_or_clean_commit",
  full_source_public_scope: "blocked_pending_exact_path_blob_review",
  offline_source_rebuild: "not_run_without_approved_source_bundle",
  oidc_publish: "not_run_no_publication_authorization",
};

function ensure(condition, message) {
  if (!condition) throw new Error(message);
}

function exact(value, fields) {
  const expected = fields.split(" ");
  ensure(value !== null && typeof value === "object" && !Array.isArray(value) &&
    Object.keys(value).length === expected.length && Object.keys(value).every((key) => expected.includes(key)),
  "Unexpected evidence fields");
}

function hash(value) {
  return createHash("sha256").update(value).digest("hex");
}

function integer(value, minimum, maximum) {
  return Number.isSafeInteger(value) && value >= minimum && value <= maximum;
}

function matches(pattern, value) {
  return typeof value === "string" && pattern.test(value);
}

function safe(filename) {
  const absolute = path.resolve(filename);
  let current = absolute;
  while (true) {
    try {
      ensure(!fs.lstatSync(current).isSymbolicLink(), "Symlink evidence path refused");
    } catch (error) {
      if (error.code !== "ENOENT") throw error;
    }
    const parent = path.dirname(current);
    if (parent === current) return absolute;
    current = parent;
  }
}

function content(filename, limit) {
  const stat = fs.lstatSync(safe(filename));
  ensure(stat.isFile() && stat.nlink === 1 && stat.size <= limit, "Unsafe evidence entry");
  return fs.readFileSync(filename);
}

function archivePath(filename) {
  return typeof filename === "string" && filename.length <= 512 && /^package\/[A-Za-z0-9_.@+/-]+$/.test(filename) &&
    !filename.split("/").some((part) => part === "." || part === "..") &&
    !/(^|\/)(?:\.agent-memory|\.git|\.env(?:\.[^/]*)?|research|backups|private-memory)(\/|$)|(?:^|\/)\.trellis\/(?:tasks|workspace|memory)(\/|$)/i.test(filename);
}

function recordsFrom(contents) {
  ensure(contents.length > 0 && contents.length <= 1024 * 1024 && contents.endsWith("\n"), "Invalid trace size or framing");
  const records = contents.slice(0, -1).split("\n").map((line) => {
    ensure(Buffer.byteLength(line) <= 4096, "Oversized workflow record");
    const record = JSON.parse(line);
    exact(record, EVENT_FIELDS);
    exact(record.scope_hashes, "project worktree task session");
    ensure(record.schema_version === 1 && record.redaction === "body_free" && matches(UUID, record.run_id) &&
      matches(UUID, record.event_id) && (record.parent_event_id === null || matches(UUID, record.parent_event_id)),
    "Invalid workflow identity");
    ensure(typeof record.timestamp === "string" &&
      /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3,6}(?:Z|\+00:00)$/.test(record.timestamp) &&
      Number.isFinite(Date.parse(record.timestamp)), "Invalid workflow timestamp");
    ensure(COMPONENTS.has(record.component) && OPERATIONS.has(record.operation) && STATUSES.has(record.status) &&
      SOURCES.has(record.source) && REASONS.has(record.reason_code) &&
      ["span", "observation"].includes(record.event_kind), "Non-allowlisted workflow value");
    ensure(Number.isFinite(record.duration_ms) && record.duration_ms >= 0 && record.duration_ms <= 86400000 &&
      integer(record.attempt, 1, 100), "Invalid workflow duration or attempt");
    ensure(Object.values(record.scope_hashes).every((value) => typeof value === "string" && HASH.test(value)) &&
      [record.input_hash, record.output_hash].every((value) => value === null || typeof value === "string" && HASH.test(value)),
    "Invalid workflow body hash");
    ensure(Array.isArray(record.artifact_refs) && record.artifact_refs.length === 0, "Unsafe artifact reference");
    return record;
  });
  ensure(records.every((record, index) => record.sequence === index + 1 && record.run_id === records[0].run_id),
    "Invalid workflow order or run");
  return records;
}

function expectedReport(records, contents) {
  const terminals = new Map();
  const components = {};
  for (const record of records) {
    terminals.set(record.event_id, {
      event_id: record.event_id, event_kind: record.event_kind, component: record.component,
      operation: record.operation, source: record.source,
      status: record.status === "started" ? "unknown" : record.status,
      reason_code: record.status === "started" ? "missing_terminal" : record.reason_code,
    });
    components[record.component] = (components[record.component] || 0) + 1;
  }
  const outcomes = [...terminals.values()];
  const unknownSpans = outcomes.filter((item) => item.status === "unknown" && item.event_kind === "span").length;
  const unknownObservations = outcomes.filter((item) => item.status === "unknown" && item.event_kind === "observation").length;
  const hostGaps = outcomes.filter((item) => item.source === "host_unavailable" || item.status === "not_delivered");
  return {
    schema_version: 1, run_id: records[0].run_id, events: records.length, components,
    status: unknownSpans || unknownObservations || hostGaps.length ? "unknown" : "observed",
    coverage: "repository_boundaries_only", host_gaps: hostGaps, outcomes,
    unknown: unknownSpans + unknownObservations, unknown_spans: unknownSpans,
    unknown_observations: unknownObservations,
    observations: outcomes.filter((item) => item.event_kind === "observation").length,
    sha256: hash(contents),
    limitations: ["Only repository-owned boundaries are observed; absent live host events are not successes."],
  };
}

export function validateBundle(directory) {
  const base = safe(directory);
  const manifest = JSON.parse(content(path.join(base, "bundle.json"), 65536));
  exact(manifest, "schema_version redaction files");
  ensure(manifest.schema_version === 1 && manifest.redaction === "body_free" && Array.isArray(manifest.files) &&
    manifest.files.length === BUNDLE_FILES.length, "Unsupported or incomplete evidence inventory");
  const entries = new Map();
  for (const item of manifest.files) {
    exact(item, "path bytes sha256");
    ensure(BUNDLE_FILES.includes(item.path) && !entries.has(item.path) && matches(HASH, item.sha256),
      "Unlisted or duplicate evidence path");
    const bytes = content(path.join(base, item.path), 2 * 1024 * 1024);
    ensure(bytes.length === item.bytes && hash(bytes) === item.sha256, "Evidence digest mismatch");
    entries.set(item.path, bytes);
  }
  ensure(fs.readdirSync(base).length === BUNDLE_FILES.length + 1 &&
    fs.readdirSync(base).every((name) => name === "bundle.json" || entries.has(name)), "Unlisted evidence file");
  const json = (filename) => JSON.parse(entries.get(filename).toString("utf8"));
  const records = recordsFrom(entries.get("workflow-events.jsonl").toString("utf8"));
  const report = expectedReport(records, entries.get("workflow-events.jsonl"));
  ensure(isDeepStrictEqual(json("trace-report.json"), report), "Trace report is not the exact sanitized projection");
  ensure(report.unknown_spans > 0 && ["hook", "skill", "tool", "agent", "compact"].every((component) =>
    report.host_gaps.some((item) => item.component === component && item.source === "host_unavailable")),
  "Unobserved host or missing terminal was hidden");
  const summary = json("candidate-summary.json");
  exact(summary, "schema_version run_id trace_run_id version baseline_version source_commit source_worktree_dirty source_status_sha256 source_tracked_diff_sha256 release_ref tag environment debug fixture_sha256 release_ready public_side_effects candidate_packages baseline_receipt_sha256 installer memory_ledger_sha256_before_cleanup_and_downgrade memory_ledger_sha256_after_cleanup_and_downgrade gates limitations");
  parseDevVersion(summary.version);
  ensure(summary.schema_version === 1 && matches(UUID, summary.run_id) && summary.trace_run_id === report.run_id &&
    matches(/^\d+\.\d+\.\d+$/, summary.baseline_version) && matches(/^[a-f0-9]{40}$/, summary.source_commit) &&
    typeof summary.source_worktree_dirty === "boolean" && summary.release_ref === "v0.7-dev" &&
    summary.tag === `v${summary.version}` && summary.release_ready === false && summary.public_side_effects === false &&
    summary.installer === INSTALLER && isDeepStrictEqual(summary.gates, GATES) &&
    isDeepStrictEqual(summary.limitations, LIMITATIONS), "Invalid or overclaimed candidate summary");
  for (const field of ["source_status_sha256", "source_tracked_diff_sha256", "fixture_sha256", "baseline_receipt_sha256",
    "memory_ledger_sha256_before_cleanup_and_downgrade", "memory_ledger_sha256_after_cleanup_and_downgrade"]) {
    ensure(typeof summary[field] === "string" && HASH.test(summary[field]), "Invalid candidate digest");
  }
  ensure(summary.memory_ledger_sha256_before_cleanup_and_downgrade ===
    summary.memory_ledger_sha256_after_cleanup_and_downgrade, "Rollback changed durable memory");
  exact(summary.environment, "node pnpm python npm platform arch");
  ensure(["node", "pnpm", "python", "npm"].every((key) => matches(/^\d+\.\d+\.\d+$/, summary.environment[key])) &&
    ["linux", "darwin", "win32"].includes(summary.environment.platform) &&
    ["x64", "arm64", "arm", "ia32"].includes(summary.environment.arch), "Invalid environment summary");
  ensure(isDeepStrictEqual(summary.debug, {
    enabled_for_run: true, disabled_after_run: true, trace_deleted: true, external_store: true,
    retention_max_bytes_per_run: 1048576, retention_max_runs: 20,
  }), "Invalid debug rollback receipt");
  const packages = summary.candidate_packages;
  ensure(Array.isArray(packages) && packages.length === 2, "Incomplete candidate pair");
  for (const key of ["core", "cli"]) {
    const item = packages.find((entry) => entry.key === key);
    exact(item, "key name version sha256 integrity filename");
    ensure(item.name === PRODUCT_PACKAGES[key] && item.version === summary.version && matches(HASH, item.sha256) &&
      matches(/^sha512-[A-Za-z0-9+/]{86}==$/, item.integrity) &&
      item.filename === `${item.name.replace("@", "").replace("/", "-")}-${summary.version}.tgz`,
    "Invalid candidate package metadata");
  }
  const inventories = json("package-files.json");
  ensure(Array.isArray(inventories) && inventories.length === 2, "Incomplete package inventory");
  for (const item of inventories) {
    exact(item, "key name version files sha256");
    ensure(["core", "cli"].includes(item.key) && inventories.filter((entry) => entry.key === item.key).length === 1 &&
      item.name === PRODUCT_PACKAGES[item.key] && item.version === summary.version &&
      item.sha256 === packages.find((entry) => entry.key === item.key).sha256 &&
      Array.isArray(item.files) && item.files.length > 0 && item.files.every(archivePath) &&
      new Set(item.files).size === item.files.length, "Unsafe or mismatched package inventory");
  }
  const commands = json("command-receipts.json");
  ensure(Array.isArray(commands) && commands.length > 0 && commands.length <= 256, "Invalid command inventory");
  for (const command of commands) {
    exact(command, "id executable argv_sha256 exit_code expected_exit_code duration_ms stdout_sha256 stderr_sha256 stdout_bytes stderr_bytes process_error source");
    ensure(COMMAND_IDS.has(command.id) && (["node", "node.exe", "pnpm", "git", "tar", "npm"].includes(command.executable) ||
      matches(/^python(?:3(?:\.\d+)?)?(?:\.exe)?$/, command.executable)) &&
      SOURCES.has(command.source) && command.source !== "host_unavailable" &&
      integer(command.expected_exit_code, 0, 255) && command.exit_code === command.expected_exit_code &&
      integer(command.duration_ms, 0, 300000) && command.process_error === null &&
      integer(command.stdout_bytes, 0, 16 * 1024 * 1024) && integer(command.stderr_bytes, 0, 16 * 1024 * 1024) &&
      ["argv_sha256", "stdout_sha256", "stderr_sha256"].every((key) => typeof command[key] === "string" && HASH.test(command[key])),
    "Unsafe or unsuccessful command receipt");
  }
  const scenarios = json("scenario-ledger.json");
  ensure(Array.isArray(scenarios) && scenarios.length === SCENARIO_IDS.length &&
    new Set(scenarios.map((item) => item.id)).size === SCENARIO_IDS.length, "Incomplete or duplicate scenario registry");
  for (const scenario of scenarios) {
    exact(scenario, "id status source limitation evidence_refs");
    const unavailable = scenario.id.startsWith("live_host_");
    const observed = OBSERVED_SCENARIOS.has(scenario.id);
    ensure(SCENARIO_IDS.includes(scenario.id) && scenario.status === (unavailable ? "unknown" : "passed") &&
      scenario.source === (unavailable ? "host_unavailable" : observed ? "observed" : "synthetic") &&
      scenario.limitation === (unavailable ? "live_host_unavailable" : observed ? "local_installation_only" : "synthetic_stimulus_not_live_host_delivery") &&
      Array.isArray(scenario.evidence_refs) && scenario.evidence_refs.length === (unavailable || observed ? 1 : 2),
    "Invalid scenario outcome or source claim");
    const paths = scenario.evidence_refs.map((item) => item.path).sort();
    ensure(isDeepStrictEqual(paths, unavailable ? ["workflow-events.jsonl"] : observed ? ["command-receipts.json"] :
      ["command-receipts.json", "workflow-events.jsonl"]), "Missing scenario evidence");
    for (const reference of scenario.evidence_refs) {
      exact(reference, "path sha256");
      ensure(reference.sha256 === hash(entries.get(reference.path)), "Scenario evidence digest mismatch");
    }
  }
  return { status: "passed", files: BUNDLE_FILES.length + 1, scenarios: scenarios.length, redaction: "body_free", release_ready: false };
}

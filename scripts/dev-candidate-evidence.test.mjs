import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createHash, randomUUID } from "node:crypto";
import { afterEach, test } from "node:test";
import { BUNDLE_FILES, INSTALLER, LIMITATIONS, SCENARIO_IDS, validateBundle } from "./dev-candidate-evidence.mjs";

const temporary = [];
const sha = (value) => createHash("sha256").update(value).digest("hex");
const write = (directory, filename, value) => fs.writeFileSync(path.join(directory, filename), JSON.stringify(value) + "\n");
const read = (directory, filename) => JSON.parse(fs.readFileSync(path.join(directory, filename), "utf8"));
const observed = new Set([
  "pack_exact_candidate_pair", "install_published_baseline_pair", "initialize_published_baseline_project",
  "upgrade_candidate_pair", "update_existing_project_from_tarball", "normal_mode_silent_memory_smoke",
  "trace_cleanup_preserves_memory", "downgrade_published_baseline_pair", "downgrade_project_and_normal_smoke",
]);

afterEach(() => {
  for (const directory of temporary.splice(0)) fs.rmSync(directory, { recursive: true, force: true });
});

function inventory(directory) {
  write(directory, "bundle.json", {
    schema_version: 1, redaction: "body_free",
    files: BUNDLE_FILES.map((filename) => {
      const contents = fs.readFileSync(path.join(directory, filename));
      return { path: filename, bytes: contents.length, sha256: sha(contents) };
    }),
  });
}

function fixture() {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "dev-evidence-"));
  temporary.push(directory);
  const run = randomUUID();
  const records = ["agent", "hook", "skill", "tool", "agent", "compact"].map((component, index) => ({
    schema_version: 1, run_id: run, event_id: randomUUID(), parent_event_id: null,
    timestamp: "2026-12-28T12:00:00.000Z", sequence: index + 1, component,
    operation: index === 0 ? "agent.invoke" : "host.boundary",
    event_kind: index === 0 ? "span" : "observation", status: index === 0 ? "started" : "unknown",
    duration_ms: 0, attempt: 1,
    scope_hashes: Object.fromEntries(["project", "worktree", "task", "session"].map((name) => [name, sha(name)])),
    input_hash: null, output_hash: null, reason_code: index === 0 ? "observed" : "host_unavailable",
    source: index === 0 ? "synthetic" : "host_unavailable", artifact_refs: [], redaction: "body_free",
  }));
  const contents = records.map((record) => JSON.stringify(record) + "\n").join("");
  fs.writeFileSync(path.join(directory, "workflow-events.jsonl"), contents);
  const outcomes = records.map((record) => ({
    event_id: record.event_id, event_kind: record.event_kind, component: record.component, operation: record.operation,
    source: record.source, status: "unknown",
    reason_code: record.status === "started" ? "missing_terminal" : record.reason_code,
  }));
  write(directory, "trace-report.json", {
    schema_version: 1, run_id: run, events: records.length,
    components: { agent: 2, hook: 1, skill: 1, tool: 1, compact: 1 },
    status: "unknown", coverage: "repository_boundaries_only", host_gaps: outcomes.slice(1), outcomes,
    unknown: 6, unknown_spans: 1, unknown_observations: 5, observations: 5, sha256: sha(contents),
    limitations: ["Only repository-owned boundaries are observed; absent live host events are not successes."],
  });
  const version = "0.7.0-dev.20261228.1";
  const packages = ["core", "cli"].map((key) => {
    const name = `@huangyue12120/huangyue-trellis-plus${key === "core" ? "-core" : ""}`;
    return { key, name, version, sha256: sha(key),
      integrity: "sha512-" + createHash("sha512").update(key).digest("base64"),
      filename: `${name.replace("@", "").replace("/", "-")}-${version}.tgz` };
  });
  write(directory, "candidate-summary.json", {
    schema_version: 1, run_id: randomUUID(), trace_run_id: run, version, baseline_version: "0.1.1",
    source_commit: "a".repeat(40), source_worktree_dirty: true, source_status_sha256: sha("dirty"),
    source_tracked_diff_sha256: sha("diff"), release_ref: "v0.7-dev", tag: `v${version}`,
    environment: { node: "22.22.0", pnpm: "10.32.1", python: "3.12.0", npm: "12.2.3", platform: "linux", arch: "x64" },
    debug: { enabled_for_run: true, disabled_after_run: true, trace_deleted: true, external_store: true,
      retention_max_bytes_per_run: 1048576, retention_max_runs: 20 },
    fixture_sha256: sha("synthetic"), release_ready: false, public_side_effects: false,
    candidate_packages: packages, baseline_receipt_sha256: sha("receipt"), installer: INSTALLER,
    memory_ledger_sha256_before_cleanup_and_downgrade: sha("ledger"),
    memory_ledger_sha256_after_cleanup_and_downgrade: sha("ledger"),
    gates: {
      clean_tagged_source: "blocked_no_authorized_tag_or_clean_commit",
      full_source_public_scope: "blocked_pending_exact_path_blob_review",
      offline_source_rebuild: "not_run_without_approved_source_bundle",
      oidc_publish: "not_run_no_publication_authorization",
    }, limitations: LIMITATIONS,
  });
  write(directory, "package-files.json", packages.map(({ key, name, version: packageVersion, sha256 }) => ({
    key, name, version: packageVersion, sha256, files: ["package/package.json"],
  })));
  write(directory, "command-receipts.json", [{
    id: "pnpm_version", executable: "pnpm", argv_sha256: sha("argv"), exit_code: 0, expected_exit_code: 0,
    duration_ms: 1, stdout_sha256: sha("output"), stderr_sha256: sha(""), stdout_bytes: 6, stderr_bytes: 0,
    process_error: null, source: "observed",
  }]);
  write(directory, "scenario-ledger.json", SCENARIO_IDS.map((id) => {
    const unavailable = id.startsWith("live_host_");
    return {
      id, status: unavailable ? "unknown" : "passed",
      source: unavailable ? "host_unavailable" : observed.has(id) ? "observed" : "synthetic",
      limitation: unavailable ? "live_host_unavailable" : observed.has(id) ? "local_installation_only" :
        "synthetic_stimulus_not_live_host_delivery",
      evidence_refs: (unavailable ? ["workflow-events.jsonl"] : observed.has(id) ? ["command-receipts.json"] :
        ["workflow-events.jsonl", "command-receipts.json"])
        .map((filename) => ({ path: filename, sha256: sha(fs.readFileSync(path.join(directory, filename))) })),
    };
  }));
  inventory(directory);
  return directory;
}

function change(directory, filename, mutate) {
  const value = read(directory, filename);
  mutate(value);
  write(directory, filename, value);
  inventory(directory);
}

test("#1 accepts a complete body-free schema and retains unknown host coverage", () => {
  assert.deepEqual(validateBundle(fixture()), {
    status: "passed", files: BUNDLE_FILES.length + 1, scenarios: SCENARIO_IDS.length,
    redaction: "body_free", release_ready: false,
  });
});

test("#2 rejects raw bodies and arbitrary strings even after digests are recomputed", () => {
  for (const field of ["component", "operation", "reason_code", "status", "source", "timestamp", "run_id", "input_hash"]) {
    const directory = fixture();
    const filename = path.join(directory, "workflow-events.jsonl");
    const records = fs.readFileSync(filename, "utf8").trim().split("\n").map((line) => JSON.parse(line));
    records[0][field] = "PRIVATE_SYNTHETIC_BODY_DO_NOT_EXPORT";
    fs.writeFileSync(filename, records.map((record) => JSON.stringify(record) + "\n").join(""));
    inventory(directory);
    assert.throws(() => validateBundle(directory), /workflow/i);
  }
});

test("#3 rejects unexpected nested fields, artifact paths and hash type coercion", () => {
  for (const mutate of [
    (record) => { record.scope_hashes.body = "private"; },
    (record) => { record.artifact_refs = ["/private/store"]; },
    (record) => { record.run_id = [record.run_id]; },
    (record) => { record.input_hash = ["a".repeat(64)]; },
    (record) => { record.body = "private"; },
  ]) {
    const directory = fixture();
    const filename = path.join(directory, "workflow-events.jsonl");
    const records = fs.readFileSync(filename, "utf8").trim().split("\n").map((line) => JSON.parse(line));
    mutate(records[0]);
    fs.writeFileSync(filename, records.map((record) => JSON.stringify(record) + "\n").join(""));
    inventory(directory);
    assert.throws(() => validateBundle(directory));
  }
});

test("#4 rejects report laundering and unsupported readiness or privacy claims", () => {
  for (const [filename, mutate] of [
    ["trace-report.json", (report) => { report.outcomes[0].source = "private"; }],
    ["trace-report.json", (report) => { report.unknown = 0; }],
    ["candidate-summary.json", (summary) => { summary.release_ready = true; }],
    ["candidate-summary.json", (summary) => { summary.limitations = ["private"]; }],
    ["candidate-summary.json", (summary) => { summary.environment.node = "private"; }],
    ["candidate-summary.json", (summary) => { summary.gates.full_source_public_scope = "passed"; }],
    ["candidate-summary.json", (summary) => { summary.memory_ledger_sha256_after_cleanup_and_downgrade = sha("changed"); }],
  ]) {
    const directory = fixture();
    change(directory, filename, mutate);
    assert.throws(() => validateBundle(directory));
  }
});

test("#5 rejects unbounded commands, private arguments and fabricated live-host success", () => {
  for (const [filename, mutate] of [
    ["command-receipts.json", (commands) => { commands[0].argv = ["private"]; }],
    ["command-receipts.json", (commands) => { commands[0].id = "private"; }],
    ["command-receipts.json", (commands) => { commands[0].duration_ms = Infinity; }],
    ["command-receipts.json", (commands) => { commands[0].exit_code = 1; }],
    ["scenario-ledger.json", (scenarios) => { scenarios.find((item) => item.id === "live_host_hook").status = "passed"; }],
    ["scenario-ledger.json", (scenarios) => { scenarios.pop(); }],
    ["scenario-ledger.json", (scenarios) => { scenarios[0].evidence_refs[0].path = "../private"; }],
  ]) {
    const directory = fixture();
    change(directory, filename, mutate);
    assert.throws(() => validateBundle(directory));
  }
});

test("#6 rejects traversal and private package file inventories", () => {
  for (const filename of ["package/../secret", "package/.env", "package/.trellis/tasks/private.json", "package/research/body.json"]) {
    const directory = fixture();
    change(directory, "package-files.json", (inventories) => { inventories[0].files.push(filename); });
    assert.throws(() => validateBundle(directory), /inventory/);
  }
});

test("#7 refuses changed, unlisted, symlinked, dangling-symlink and hardlinked files", () => {
  const changed = fixture();
  fs.appendFileSync(path.join(changed, "workflow-events.jsonl"), "private");
  assert.throws(() => validateBundle(changed), /digest/);
  const unlisted = fixture();
  fs.writeFileSync(path.join(unlisted, "private.txt"), "private");
  assert.throws(() => validateBundle(unlisted), /Unlisted/);
  for (const filename of ["bundle.json", "trace-report.json"]) {
    const directory = fixture();
    const target = path.join(directory, filename);
    fs.renameSync(target, target + ".original");
    fs.symlinkSync(target + ".missing", target);
    assert.throws(() => validateBundle(directory), /Symlink/);
  }
  const linked = fixture();
  fs.linkSync(path.join(linked, "bundle.json"), path.join(linked, "other.json"));
  assert.throws(() => validateBundle(linked), /Unsafe/);
});

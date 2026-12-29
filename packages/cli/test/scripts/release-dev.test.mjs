import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { applyDevPlan, devManifest } from "../../scripts/release-dev.js";
import { DEV_BRANCH, PRODUCT_PACKAGES, assertPublishedPackage, npmObject, npmTagForVersion, npmVersionValue, planDevRelease, publishPackagePair, releaseBranch, releaseDate } from "../../scripts/release-policy.js";
import { assertSourcePublicScope, sourcePrivacyClass } from "../../../../scripts/release-source-privacy.mjs";

const version = "0.7.0-dev.20261228.1";
const now = new Date("2026-12-28T12:00:00Z");
const commit = "a".repeat(40);
const clone = (value) => JSON.parse(JSON.stringify(value));
const snapshot = () => ({
  schema_version: 1, observation_date: "2026-12-28", timezone: "Asia/Shanghai",
  checkout: { branch: DEV_BRANCH, commit, matching_local_dev_tags: [] },
  remote: { name: "origin", matching_dev_tags: [] },
  registry: { url: "https://registry.npmjs.org/", packages: Object.fromEntries(Object.values(PRODUCT_PACKAGES).map((name) => [name, {
    versions: ["0.1.1"], dist_tags: { latest: "0.1.1" },
  }])) },
  results: { read_only_queries: "passed" },
});
const packages = () => Object.entries(PRODUCT_PACKAGES).map(([key, name]) => ({ key, name, version, integrity: `sha512-${key}` }));

function registry(existing = []) {
  const metadata = new Map(existing.map((pkg) => [pkg.name, { ...pkg, dist: { integrity: pkg.integrity }, "dist-tags": { dev: version } }]));
  const latest = new Map(packages().map((pkg) => [pkg.name, "0.1.1"]));
  const calls = [];
  return {
    calls, metadata, latest,
    lookup: (pkg) => metadata.get(pkg.name) ?? null,
    readTags: (name) => ({ latest: latest.get(name), dev: metadata.get(name)?.version }),
    publish: (pkg, tag) => {
      assert.equal(tag, "dev");
      calls.push(pkg.key);
      metadata.set(pkg.name, { name: pkg.name, version, dist: { integrity: pkg.integrity }, "dist-tags": { [tag]: version } });
    },
  };
}

test("only canonical dated dev versions use dev; unsupported prereleases never use latest", () => {
  assert.equal(npmTagForVersion(version), "dev");
  assert.equal(npmTagForVersion("0.1.1"), "latest");
  assert.equal(npmTagForVersion("0.7.0-beta.2"), "beta");
  assert.equal(releaseBranch(version), DEV_BRANCH);
  assert.equal(releaseBranch("0.7.0-rc.1"), "main");
  for (const invalid of ["0.7.0-dev", "0.7.0-dev.20260230.1", "0.7.0-dev.20261228.0", "0.7.0-dev.20261228.01",
    "0.7.0-dev.20261228.9007199254740992", "0.7.0-preview.1", "0.7.0-dev.20261228.1+local"]) {
    assert.throws(() => npmTagForVersion(invalid));
  }
});

test("legacy and npm 12 single-object arrays normalize strictly without accepting ambiguous or empty output", () => {
  const metadata = { versions: ["0.1.1"], "dist-tags": { latest: "0.1.1" } };
  for (const value of [metadata, [metadata]]) assert.deepEqual(npmObject(value), metadata);
  for (const value of [null, false, "", [], [metadata, metadata], [[]], {}, [{}]]) assert.throws(() => npmObject(value));
  for (const value of [version, [version]]) assert.equal(npmVersionValue(value), version);
  for (const value of [null, "", [], [version, version], [{}], { version }]) assert.throws(() => npmVersionValue(value));
  for (const pkg of packages()) {
    const record = { name: pkg.name, version, dist: { integrity: pkg.integrity }, "dist-tags": { dev: version } };
    for (const value of [record, [record]]) assert.doesNotThrow(() => assertPublishedPackage(pkg, value, "dev"));
    assert.throws(() => assertPublishedPackage(pkg, [record, record], "dev"));
  }
});

test("planner uses Shanghai calendar and union of verified tag/package histories without reserving", () => {
  assert.equal(releaseDate(new Date("2026-12-27T17:00:00Z")), "20261228");
  const state = snapshot();
  state.checkout.matching_local_dev_tags = [`v${version}`];
  state.remote.matching_dev_tags = ["v0.7.0-dev.20261228.3"];
  const plan = planDevRelease(state, { now });
  assert.equal(plan.version, "0.7.0-dev.20261228.2");
  assert.equal(plan.tag, `v${plan.version}`);
  assert.equal(plan.local_only, true);
  assert.equal(plan.reserved, false);
  assert.equal(plan.ready_for_release, false);
  assert.throws(() => planDevRelease(state, { now, date: "20261227" }), /differs/);
  assert.throws(() => planDevRelease(state, { now: new Date("2026-12-29T12:00:00Z") }), /Stale/);
});

test("planner rejects partial dev histories and inconsistent registry/tag/ref observations", () => {
  const cases = [
    (state) => { state.registry.packages[PRODUCT_PACKAGES.core].versions.push(version); },
    (state) => { for (const pkg of Object.values(state.registry.packages)) pkg.versions.push(version); state.registry.packages[PRODUCT_PACKAGES.core].dist_tags.dev = version; },
    (state) => { state.registry.packages[PRODUCT_PACKAGES.cli].dist_tags.latest = "missing"; },
    (state) => { state.checkout.branch = "main"; },
    (state) => { state.remote.matching_dev_tags = ["not-a-tag"]; },
    (state) => { state.results.read_only_queries = "unknown"; },
    (state) => { state.registry.url = "https://example.invalid/"; },
    (state) => { state.timezone = "UTC"; },
  ];
  for (const change of cases) {
    const state = snapshot();
    change(state);
    assert.throws(() => planDevRelease(state, { now }));
  }
});

test("pair publication is core-first, exact reuse is a no-op, and verified partial pairs resume safely", () => {
  const fresh = registry();
  assert.deepEqual(publishPackagePair(packages(), fresh).results.map((entry) => entry.status), ["published", "published"]);
  assert.deepEqual(fresh.calls, ["core", "cli"]);
  fresh.calls.length = 0;
  assert.deepEqual(publishPackagePair(packages(), fresh).results.map((entry) => entry.status), ["reused", "reused"]);
  assert.deepEqual(fresh.calls, []);
  const partial = registry(packages().slice(0, 1));
  assert.deepEqual(publishPackagePair(packages(), partial).results.map((entry) => entry.status), ["reused", "published"]);
  assert.deepEqual(partial.calls, ["cli"]);
  const mismatch = registry(packages());
  mismatch.metadata.get(PRODUCT_PACKAGES.cli).dist.integrity = "sha512-wrong";
  assert.throws(() => publishPackagePair(packages(), mismatch), /integrity/);
  assert.deepEqual(mismatch.calls, []);
});

test("latest drift after core stops before CLI; a failed core publication is never retried as a partial pair", () => {
  const state = registry();
  const publish = state.publish;
  state.publish = (pkg, tag) => { publish(pkg, tag); state.latest.set(PRODUCT_PACKAGES.core, version); };
  assert.throws(() => publishPackagePair(packages(), state), /Latest protection/);
  assert.deepEqual(state.calls, ["core"]);
  state.latest.set(PRODUCT_PACKAGES.core, "0.1.1");
  state.publish = publish;
  assert.deepEqual(publishPackagePair(packages(), state).results.map((entry) => entry.status), ["reused", "published"]);
  assert.deepEqual(state.calls, ["core", "cli"]);
  const failed = registry();
  failed.publish = (pkg) => { failed.calls.push(pkg.key); throw new Error("synthetic outage"); };
  assert.throws(() => publishPackagePair(packages(), failed), /synthetic outage/);
  assert.deepEqual(failed.calls, ["core"]);
});

test("local apply synchronizes exact versions/manifest, is idempotent, and rolls back write failure", (context) => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "dev-plan-"));
  context.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  for (const [key, name] of Object.entries(PRODUCT_PACKAGES)) {
    fs.mkdirSync(path.join(directory, "packages", key), { recursive: true });
    fs.writeFileSync(path.join(directory, "packages", key, "package.json"), JSON.stringify({ name, version: "0.1.1" }) + "\n");
  }
  const plan = planDevRelease(snapshot(), { now });
  const before = fs.readFileSync(path.join(directory, "packages/core/package.json"));
  assert.throws(() => applyDevPlan(directory, plan, { branch: DEV_BRANCH, commit }));
  assert.deepEqual(fs.readFileSync(path.join(directory, "packages/core/package.json")), before);
  fs.mkdirSync(path.join(directory, "packages/cli/src/migrations/product-manifests"), { recursive: true });
  assert.equal(applyDevPlan(directory, plan, { branch: DEV_BRANCH, commit }).public_side_effects, false);
  assert.equal(applyDevPlan(directory, plan, { branch: DEV_BRANCH, commit }).applied_locally, true);
  for (const key of ["core", "cli"]) assert.equal(JSON.parse(fs.readFileSync(path.join(directory, "packages", key, "package.json"))).version, version);
  assert.deepEqual(JSON.parse(fs.readFileSync(path.join(directory, "packages/cli/src/migrations/product-manifests", `${version}.json`))), devManifest(version));
  assert.throws(() => applyDevPlan(directory, { ...plan, version: "../../escape" }, { branch: DEV_BRANCH, commit }));
  assert.throws(() => applyDevPlan(directory, plan, { branch: "main", commit }));
});

test("complete source privacy is distinct from npm files; exact reviews cannot waive stores/secrets or stale blobs", () => {
  const normal = { filename: "packages/cli/src/index.ts", object: commit };
  const sensitive = { filename: ".trellis/tasks/example/prd.md", object: commit };
  assert.equal(assertSourcePublicScope([normal]).status, "passed");
  assert.throws(() => assertSourcePublicScope([normal, sensitive]), /Source privacy gate blocked/);
  const review = { schema_version: 1, reviewed_entries: [{ path: sensitive.filename, git_blob: commit, classification: "public", review_ref: "approval-20261228" }] };
  assert.equal(assertSourcePublicScope([normal, sensitive], review).reviewed_entries, 1);
  const stale = clone(review);
  stale.reviewed_entries[0].git_blob = "b".repeat(40);
  assert.throws(() => assertSourcePublicScope([sensitive], stale));
  for (const filename of [".trellis/tasks/evidence/memory-store/events.jsonl", ".trellis/memory/index.json",
    ".trellis/runtime/cache.json", ".trellis/.runtime/state.json", "private-memory/record.json", "local-runtime/state.json",
    "workflow-traces/config.json", ".env", "private.sqlite", ".aws/credentials", "packages/cli/.npmrc"]) {
    assert.equal(sourcePrivacyClass(filename), "forbidden");
    assert.throws(() => assertSourcePublicScope([{ filename, object: commit }]), /Source privacy gate/);
  }
  for (const filename of ["../outside", "/absolute", "one/../two", "one\\two"]) assert.throws(() => sourcePrivacyClass(filename));
});

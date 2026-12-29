import { execFileSync } from "node:child_process";
import { createHash, randomUUID } from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { DEV_BRANCH, PRODUCT_PACKAGES, REGISTRY, npmObject, parseDevVersion, planDevRelease, releaseDate } from "./release-policy.js";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../..");
const git = (...args) => execFileSync("git", args, { cwd: root, encoding: "utf8", timeout: 30_000 }).trim();
const readJSON = (filename) => JSON.parse(fs.readFileSync(filename, "utf8"));

export function observeDevRelease() {
  const observed = new Date();
  const packages = {};
  for (const name of Object.values(PRODUCT_PACKAGES)) {
    const metadata = npmObject(JSON.parse(execFileSync("npm", [
      "view", name, "versions", "dist-tags", "--json", `--registry=${REGISTRY}`,
      "--fetch-retries=0", "--fetch-timeout=20000",
    ], { cwd: root, encoding: "utf8", timeout: 30_000 })));
    packages[name] = { versions: metadata.versions, dist_tags: metadata["dist-tags"] };
  }
  const remoteTags = git("ls-remote", "--tags", "origin", "v0.7.0-dev.*");
  const remoteHeads = git("ls-remote", "--heads", "origin", DEV_BRANCH, "main");
  const day = releaseDate(observed);
  return {
    schema_version: 1, observation_date: `${day.slice(0, 4)}-${day.slice(4, 6)}-${day.slice(6, 8)}`,
    timezone: "Asia/Shanghai",
    checkout: {
      branch: git("branch", "--show-current"), commit: git("rev-parse", "HEAD"),
      matching_local_dev_tags: git("tag", "--list", "v0.7.0-dev.*").split("\n").filter(Boolean),
    },
    registry: { url: REGISTRY, packages },
    remote: {
      name: "origin",
      matching_dev_tags: [...new Set(remoteTags.split("\n").filter(Boolean).map((line) => {
        if (!/^[a-f0-9]{40}\s+refs\/tags\/v0\.7\.0-dev\.\d{8}\.[1-9]\d*(?:\^\{\})?$/.test(line)) throw new Error("Ambiguous remote tag response");
        return line.split(/\s+/)[1].replace(/^refs\/tags\//, "").replace(/\^\{\}$/, "");
      }))],
      [DEV_BRANCH]: remoteHeads.split("\n").find((line) => line.endsWith(`refs/heads/${DEV_BRANCH}`))?.split(/\s+/)[0] ?? null,
    },
    results: { read_only_queries: "passed" },
  };
}

export function devManifest(version) {
  return {
    distribution: PRODUCT_PACKAGES.cli, version,
    description: "Opt-in workflow observability development candidate",
    breaking: false, recommendMigrate: false,
    changelog: "Add dated dev release gates and bounded, body-free opt-in workflow traces with explicit disable and cleanup controls.",
    migrations: [],
    notes: "Development candidate only. Existing memory authority and host coverage boundaries remain unchanged. Debug mode is off by default; no memory or task contents are included.",
  };
}

export function applyDevPlan(directory, plan, { branch, commit }) {
  parseDevVersion(plan.version);
  if (plan.tag !== `v${plan.version}` || plan.npm_tag !== "dev" || plan.schema_version !== 1 || plan.local_only !== true) throw new Error("Invalid local dev release plan");
  if (plan.branch !== DEV_BRANCH || branch !== DEV_BRANCH || plan.source_commit !== commit) throw new Error("Dev apply branch/source mismatch");
  const filenames = ["core", "cli"].map((key) => path.join(directory, "packages", key, "package.json"));
  const current = filenames.map(readJSON);
  if (current[0].version !== current[1].version) throw new Error("Pre-bump package versions differ");
  for (const [index, key] of ["core", "cli"].entries()) {
    if (current[index].name !== PRODUCT_PACKAGES[key]) throw new Error("Unexpected package identity");
  }
  const manifestPath = path.join(directory, "packages/cli/src/migrations/product-manifests", `${plan.version}.json`);
  const manifestText = JSON.stringify(devManifest(plan.version), null, 2) + "\n";
  if (fs.existsSync(manifestPath) && fs.readFileSync(manifestPath, "utf8") !== manifestText) throw new Error("Existing exact manifest differs; review required");
  const entries = filenames.map((filename, index) => ({
    filename, before: fs.readFileSync(filename), after: JSON.stringify({ ...current[index], version: plan.version }, null, 2) + "\n",
  }));
  entries.push({ filename: manifestPath, before: fs.existsSync(manifestPath) ? fs.readFileSync(manifestPath) : null, after: manifestText });
  const atomic = (filename, bytes) => {
    const temporary = `${filename}.${randomUUID()}.tmp`;
    try {
      fs.writeFileSync(temporary, bytes, { flag: "wx" });
      fs.renameSync(temporary, filename);
    } finally {
      fs.rmSync(temporary, { force: true });
    }
  };
  const completed = [];
  try {
    for (const entry of entries) {
      atomic(entry.filename, entry.after);
      completed.push(entry);
    }
  } catch (error) {
    for (const entry of completed.reverse()) {
      if (entry.before === null) fs.unlinkSync(entry.filename);
      else atomic(entry.filename, entry.before);
    }
    throw error;
  }
  return { ...plan, applied_locally: true, public_side_effects: false };
}

export function runDevRelease(argumentsList = []) {
  const option = (name) => {
    const index = argumentsList.indexOf(name);
    if (index < 0) return undefined;
    if (!argumentsList[index + 1] || argumentsList[index + 1].startsWith("--")) throw new Error(`Missing ${name} value`);
    return argumentsList[index + 1];
  };
  const snapshotFile = option("--snapshot");
  const snapshot = snapshotFile ? readJSON(path.resolve(snapshotFile)) : observeDevRelease();
  const plan = planDevRelease(snapshot, { date: option("--date") });
  if (git("branch", "--show-current") !== plan.branch || git("rev-parse", "HEAD") !== plan.source_commit) throw new Error("Observation does not match current checkout");
  plan.snapshot_sha256 = createHash("sha256").update(JSON.stringify(snapshot)).digest("hex");
  const result = argumentsList.includes("--apply")
    ? applyDevPlan(root, plan, { branch: git("branch", "--show-current"), commit: git("rev-parse", "HEAD") })
    : plan;
  process.stdout.write(JSON.stringify(result, null, 2) + "\n");
  return result;
}

if (process.argv[1] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])) runDevRelease(process.argv.slice(2));

import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import fs from "node:fs";
import path from "node:path";

export function runtimeBuildManifest(directory, metadata) {
  const scripts = {};
  function visit(relativeDirectory) {
    for (const entry of fs.readdirSync(path.join(directory, relativeDirectory), { withFileTypes: true }).sort((left, right) => left.name.localeCompare(right.name))) {
      if (entry.name === "__pycache__") continue;
      const relativePath = path.posix.join(relativeDirectory, entry.name);
      if (entry.isSymbolicLink()) throw new Error(`Runtime build rejects symlink: ${relativePath}`);
      if (entry.isDirectory()) visit(relativePath);
      else if (entry.isFile() && entry.name.endsWith(".py")) {
        scripts[relativePath] = createHash("sha256").update(fs.readFileSync(path.join(directory, relativePath))).digest("hex");
      }
    }
  }
  visit("");
  if (!Object.hasOwn(scripts, "__main__.py") || !Object.hasOwn(scripts, "runtime.py")) {
    throw new Error("Runtime build requires the complete runtime");
  }
  const identity = { schema_version: 1, ...metadata, scripts };
  return {
    ...identity,
    build_id: createHash("sha256").update(JSON.stringify(identity)).digest("hex"),
  };
}

export function checkoutMetadata(root, version, sourceCommit) {
  if (sourceCommit !== undefined) {
    if (!/^(?:[a-f0-9]{40}|[a-f0-9]{64})$/.test(sourceCommit)) {
      throw new Error("Invalid pinned source commit");
    }
    if (fs.existsSync(path.join(root, ".git"))) {
      throw new Error("Pinned source commit requires an extracted source archive");
    }
    return { version, commit: sourceCommit, dirty: false };
  }
  let commit = "unknown";
  let dirty = "unknown";
  try {
    commit = execFileSync("git", ["rev-parse", "HEAD"], { cwd: root, encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }).trim();
    dirty = execFileSync("git", ["status", "--porcelain", "--untracked-files=normal"], { cwd: root, encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }).trim().length > 0;
  } catch {
    commit = "unknown";
    dirty = "unknown";
  }
  return { version, commit, dirty };
}

export function writeRuntimeBuild(directory, metadata) {
  const manifest = runtimeBuildManifest(directory, metadata);
  const destination = path.join(directory, "build-manifest.json");
  const temporary = `${destination}.${process.pid}.tmp`;
  try {
    fs.writeFileSync(temporary, JSON.stringify(manifest, null, 2) + "\n", { flag: "wx" });
    fs.renameSync(temporary, destination);
  } finally {
    fs.rmSync(temporary, { force: true });
  }
  return manifest;
}

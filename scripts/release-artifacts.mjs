import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { npmObject, publishPackagePair } from "../packages/cli/scripts/release-policy.js";
import { checkSourcePublicScope } from "./release-source-privacy.mjs";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const upstream = "f089cb3286071199e84118dee86b6d76aab032f1";
const names = {
  core: "@huangyue12120/huangyue-trellis-plus-core",
  cli: "@huangyue12120/huangyue-trellis-plus",
};
const readJSON = (filename) => JSON.parse(fs.readFileSync(filename, "utf8"));
const run = (command, argumentsList, cwd = root) =>
  execFileSync(command, argumentsList, {
    cwd,
    encoding: "utf8",
    stdio: ["ignore", "pipe", "inherit"],
    maxBuffer: 64 * 1024 * 1024,
  }).trim();
const publicationPollAttempts = 12;
const publicationPollDelayMs = 5_000;
const digest = (filename, algorithm = "sha256", encoding = "hex") =>
  createHash(algorithm).update(fs.readFileSync(filename)).digest(encoding);
const integrity = (filename) => `sha512-${digest(filename, "sha512", "base64")}`;
const assert = (condition, message) => {
  if (!condition) throw new Error(message);
};

function packages() {
  const result = Object.fromEntries(
    Object.keys(names).map((key) => [
      key,
      readJSON(path.join(root, "packages", key, "package.json")),
    ]),
  );
  for (const key of Object.keys(names)) {
    assert(result[key].name === names[key], `Refusing unexpected ${key} package identity`);
    assert(result[key].license === "AGPL-3.0-only", `${key} must use AGPL-3.0-only`);
  }
  assert(result.cli.version === result.core.version, "Package versions must match");
  assert(
    result.cli.dependencies["@mindfoldhq/trellis-core"] === `workspace:${names.core}@*`,
    "Source CLI must alias the product core through the workspace protocol",
  );
  return result;
}

function validateTag(version) {
  assert(
    process.env.GITHUB_REF === `refs/tags/v${version}`,
    "Official artifacts require a matching GITHUB_REF version tag",
  );
  const commit = run("git", ["rev-parse", "HEAD"]);
  assert(run("git", ["rev-parse", `v${version}^{commit}`]) === commit, "Tag must point to HEAD");
  if (process.env.GITHUB_SHA) {
    assert(process.env.GITHUB_SHA === commit, "Workflow SHA must match the source commit");
  }
  return commit;
}

function gitEntries(repository, revision, submodules, prefix = "") {
  const entries = run("git", ["ls-tree", "-rz", revision], repository).split("\0").filter(Boolean);
  return entries.flatMap((entry) => {
    const separator = entry.indexOf("\t");
    const [mode, type, object] = entry.slice(0, separator).split(" ");
    const relative = entry.slice(separator + 1);
    assert(relative && !/[\r\n\\]/.test(relative), "Unsupported source path");
    if (mode === "160000" && type === "commit") {
      const location = path.join(repository, relative);
      assert(fs.existsSync(path.join(location, ".git")), `Uninitialized submodule: ${prefix}${relative}`);
      assert(run("git", ["rev-parse", "HEAD"], location) === object, `Submodule mismatch: ${prefix}${relative}`);
      submodules.push({ path: `${prefix}${relative}`, commit: object });
      return gitEntries(location, object, submodules, `${prefix}${relative}/`);
    }
    assert(type === "blob" && ["100644", "100755", "120000"].includes(mode), `Unsupported source entry: ${relative}`);
    return [{ filename: `${prefix}${relative}`, mode, object }];
  });
}

function treeFiles(directory, prefix = "") {
  return fs.readdirSync(directory).sort().flatMap((filename) => {
    const relative = `${prefix}${filename}`;
    const location = path.join(directory, filename);
    const stat = fs.lstatSync(location);
    if (stat.isDirectory()) return treeFiles(location, `${relative}/`);
    assert(stat.isFile() || stat.isSymbolicLink(), `Unsupported archive entry: ${relative}`);
    return [relative];
  });
}

function verifySourceTree(repository, revision, directory) {
  const submodules = [];
  const expected = gitEntries(repository, revision, submodules);
  assert(
    JSON.stringify(expected.map((entry) => entry.filename).sort()) === JSON.stringify(treeFiles(directory).sort()),
    "Source archive paths do not match the complete pinned Git tree",
  );
  for (const entry of expected) {
    const location = path.join(directory, entry.filename);
    const stat = fs.lstatSync(location);
    assert(stat.isSymbolicLink() === (entry.mode === "120000"), `Source entry type mismatch: ${entry.filename}`);
    const contents = stat.isSymbolicLink() ? Buffer.from(fs.readlinkSync(location)) : fs.readFileSync(location);
    if (stat.isSymbolicLink()) {
      const target = path.resolve(path.dirname(location), contents.toString());
      assert(target.startsWith(`${directory}${path.sep}`), `Source symlink escapes its archive: ${entry.filename}`);
    } else {
      assert(Boolean(stat.mode & 0o111) === (entry.mode === "100755"), `Source executable mode mismatch: ${entry.filename}`);
    }
    const object = createHash(entry.object.length === 40 ? "sha1" : "sha256")
      .update(`blob ${contents.length}\0`).update(contents).digest("hex");
    assert(object === entry.object, `Source blob differs from pinned Git object: ${entry.filename}`);
  }
  checkSourcePublicScope(directory, expected);
  return submodules;
}

function requireSubmoduleLicenses(submodules, reviews) {
  for (const { path: submodule, commit } of submodules) {
    const review = Object.hasOwn(reviews, submodule) && reviews[submodule];
    assert(
      review?.commit === commit && review.license?.trim() && review.evidence?.trim(),
      `Missing reviewed redistribution license for ${submodule}@${commit}; refusing to release`,
    );
  }
}

function extractArchive(filename, destination, folder) {
  run("python3", [path.join(root, "scripts/validate-release-archive.py"), filename, folder]);
  const entries = run("tar", ["--quoting-style=literal", "-tzf", filename]).split("\n");
  assert(entries.length > 0 && new Set(entries).size === entries.length, "Empty or duplicate archive entries");
  for (const entry of entries) {
    const normalized = entry.replace(/\/$/, "");
    assert(
      normalized && !/[\\\r\n]/.test(normalized) &&
      normalized.split("/").every((part) => part !== "" && part !== "." && part !== "..") &&
      (normalized === folder || normalized.startsWith(`${folder}/`)),
      `Unsafe archive entry: ${entry}`,
    );
  }
  fs.mkdirSync(destination, { recursive: true });
  run("tar", ["-xzf", filename, "--no-same-owner", "-C", destination]);
  return path.join(destination, folder);
}

function archiveTree(repository, revision, destination, submodules, prefix = "") {
  run("git", ["diff", "--exit-code", revision], repository);
  const generated = new Set([
    "packages/cli/LICENSE", "packages/cli/NOTICE", "packages/cli/SOURCE.md", "packages/cli/README.md",
    "packages/core/LICENSE", "packages/core/NOTICE", "packages/core/SOURCE.md",
  ]);
  const untracked = run("git", ["ls-files", "--others", "--exclude-standard", "-z"], repository)
    .split("\0").filter(Boolean);
  assert(
    untracked.every((filename) => prefix === "" && generated.has(filename)),
    `Untracked source inputs are not part of the tagged tree: ${untracked.join(", ")}`,
  );
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), "htp-tree-"));
  try {
    const archive = path.join(temporary, "tree.tar");
    run("git", ["archive", "--format=tar", `--output=${archive}`, revision], repository);
    fs.mkdirSync(destination, { recursive: true });
    run("tar", ["-xf", archive, "-C", destination]);
    const entries = run("git", ["ls-tree", "-rz", revision], repository).split("\0").filter(Boolean);
    for (const entry of entries) {
      const [metadata, relative] = entry.split("\t");
      const [mode, type, commit] = metadata.split(" ");
      if (mode !== "160000" || type !== "commit") continue;
      const location = path.join(repository, relative);
      assert(fs.existsSync(path.join(location, ".git")), `Uninitialized submodule: ${prefix}${relative}`);
      assert(run("git", ["rev-parse", "HEAD"], location) === commit, `Submodule mismatch: ${relative}`);
      submodules.push({ path: `${prefix}${relative}`, commit });
      archiveTree(location, commit, path.join(destination, relative), submodules, `${prefix}${relative}/`);
    }
    if (prefix === "") verifySourceTree(repository, revision, destination);
  } finally {
    fs.rmSync(temporary, { recursive: true, force: true });
  }
}

function packedManifest(filename) {
  return JSON.parse(run("tar", ["-xOf", filename, "package/package.json"]));
}

function verifyPackage(filename, key, version) {
  const manifest = packedManifest(filename);
  assert(manifest.name === names[key], `Wrong package identity in ${filename}`);
  assert(manifest.version === version, `Wrong version in ${filename}`);
  assert(manifest.license === "AGPL-3.0-only", `Wrong license in ${filename}`);
  if (key === "cli") {
    assert(
      manifest.dependencies?.["@mindfoldhq/trellis-core"] === `npm:${names.core}@${version}`,
      "Packed CLI must use an exact npm alias to the product core",
    );
  }
  const entries = new Set(run("tar", ["-tzf", filename]).split("\n"));
  for (const notice of ["LICENSE", "NOTICE", "SOURCE.md"]) {
    assert(entries.has(`package/${notice}`), `${key} tarball is missing ${notice}`);
    assert(
      run("tar", ["-xOf", filename, `package/${notice}`]) === fs.readFileSync(path.join(root, notice), "utf8").trim(),
      `${key} has stale ${notice}`,
    );
  }
  assert(entries.has("package/dist/index.js"), `${key} has no built entry point`);
}

function verifyPackageCorrespondence(expected, rebuilt) {
  execFileSync("python3", [
    path.join(root, "scripts/validate-release-archive.py"), "compare-packages", expected, rebuilt,
  ], { cwd: root, encoding: "utf8", stdio: "pipe" });
}

function pinnedManagerPack(output, version) {
  const entries = Array.isArray(output) ? output :
    output && typeof output === "object" ? Object.values(output) : [];
  assert(entries.length === 1, "Expected one pinned pnpm distribution");
  if (!Array.isArray(output)) {
    assert(Object.keys(output)[0] === "pnpm", "Wrong pinned pnpm output key");
  }
  const entry = entries[0];
  assert(entry?.name === "pnpm" && entry.version === version, "Wrong pinned pnpm identity or version");
  assert(entry.filename === `pnpm-${version}.tgz`, "Wrong pinned pnpm filename");
  assert(typeof entry.integrity === "string" && /^sha512-[A-Za-z0-9+/]{86}==$/.test(entry.integrity), "Invalid pinned pnpm integrity");
  return entry;
}

function prepare(directory) {
  const metadata = packages();
  const version = metadata.cli.version;
  const commit = validateTag(version);
  checkSourcePublicScope(root, gitEntries(root, commit, []));
  assert(!fs.existsSync(directory) || fs.readdirSync(directory).length === 0, "Artifact directory must be empty");
  fs.mkdirSync(directory, { recursive: true });
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), "htp-release-"));
  try {
    const source = path.join(temporary, "source");
    const submodules = [];
    archiveTree(root, commit, source, submodules);
    requireSubmoduleLicenses(submodules, readJSON(path.join(source, "scripts/release-submodule-licenses.json")));
    const inputs = path.join(temporary, "build-inputs");
    fs.mkdirSync(inputs);
    const toolVersions = {
      node: process.version,
      npm: run("npm", ["--version"]),
      pnpm: run("pnpm", ["--version"]),
      git: run("git", ["--version"]),
      tar: run("tar", ["--version"]).split("\n")[0],
      python: run("python3", ["--version"]),
      platform: process.platform,
      arch: process.arch,
    };
    assert(readJSON(path.join(root, "package.json")).packageManager === `pnpm@${toolVersions.pnpm}`, "pnpm must match packageManager");
    fs.copyFileSync(path.join(source, "pnpm-lock.yaml"), path.join(inputs, "pnpm-lock.yaml"));
    fs.copyFileSync(path.join(source, "package.json"), path.join(inputs, "package.json"));
    run("pnpm", ["fetch", "--frozen-lockfile", "--ignore-scripts", "--store-dir", path.join(inputs, "pnpm-store")], inputs);
    const managerPack = pinnedManagerPack(JSON.parse(run("npm", [
      "pack", `pnpm@${toolVersions.pnpm}`, "--ignore-scripts", "--json",
      "--pack-destination", inputs, "--registry=https://registry.npmjs.org/",
    ])), toolVersions.pnpm);
    const packageManager = {
      filename: managerPack.filename,
      integrity: integrity(path.join(inputs, managerPack.filename)),
    };
    assert(packageManager.integrity === managerPack.integrity, "Pinned pnpm distribution integrity mismatch");
    fs.writeFileSync(path.join(inputs, "toolchain.json"), JSON.stringify(toolVersions, null, 2) + "\n");
    for (const key of Object.keys(names)) {
      run("pnpm", ["pack", "--pack-destination", directory], path.join(root, "packages", key));
    }
    const npmPackages = Object.keys(names).map((key) => {
      const filename = fs.readdirSync(directory).find((candidate) =>
        candidate.endsWith(".tgz") && packedManifest(path.join(directory, candidate)).name === names[key],
      );
      assert(filename, `Missing packed ${key}`);
      verifyPackage(path.join(directory, filename), key, version);
      return { key, name: names[key], version, filename, integrity: integrity(path.join(directory, filename)) };
    });
    const sourceFilename = `huangyue-trellis-plus-${version}-source.tar.gz`;
    const inputsFilename = `huangyue-trellis-plus-${version}-build-inputs.tar.gz`;
    run("tar", ["-czf", path.join(directory, sourceFilename), "-C", temporary, "source"]);
    run("tar", ["-czf", path.join(directory, inputsFilename), "-C", temporary, "build-inputs"]);
    const files = [...npmPackages.map((pkg) => pkg.filename), sourceFilename, inputsFilename].map((filename) => ({
      filename,
      sha256: digest(path.join(directory, filename)),
      size: fs.statSync(path.join(directory, filename)).size,
    }));
    const manifest = {
      schemaVersion: 1,
      version,
      license: "AGPL-3.0-only",
      repository: metadata.cli.repository.url,
      sourceCommit: commit,
      upstreamCommit: upstream,
      submodules,
      toolVersions,
      packageManager,
      lockfileSha256: digest(path.join(root, "pnpm-lock.yaml")),
      sourceFilename,
      inputsFilename,
      packages: npmPackages,
      files,
    };
    fs.writeFileSync(path.join(directory, "release-manifest.json"), JSON.stringify(manifest, null, 2) + "\n");
    const checksums = [...files, {
      filename: "release-manifest.json",
      sha256: digest(path.join(directory, "release-manifest.json")),
    }].map((entry) => `${entry.sha256}  ${entry.filename}\n`).join("");
    fs.writeFileSync(path.join(directory, "SHA256SUMS"), checksums);
    verify(directory);
  } finally {
    fs.rmSync(temporary, { recursive: true, force: true });
  }
}

function verify(directory) {
  const metadata = packages();
  const manifest = readJSON(path.join(directory, "release-manifest.json"));
  assert(manifest.schemaVersion === 1, "Unsupported artifact schema");
  assert(manifest.version === metadata.cli.version, "Artifact version does not match checkout");
  const checkoutCommit = run("git", ["rev-parse", "HEAD"]);
  if (process.env.RELEASE_RESUME === "true") {
    const releaseTag = process.env.RELEASE_TAG;
    assert(releaseTag === `v${manifest.version}`, "Resume tag does not match artifact version");
    assert(
      run("git", ["rev-parse", "--verify", `refs/tags/${releaseTag}^{commit}`]) === manifest.sourceCommit,
      "Resume tag does not point to the artifact source commit",
    );
  } else {
    assert(manifest.sourceCommit === checkoutCommit, "Artifact source does not match checkout");
  }
  assert(manifest.upstreamCommit === upstream, "Wrong upstream baseline");
  assert(manifest.license === "AGPL-3.0-only", "Wrong release license");
  assert(
    manifest.sourceFilename === `huangyue-trellis-plus-${manifest.version}-source.tar.gz` &&
    manifest.inputsFilename === `huangyue-trellis-plus-${manifest.version}-build-inputs.tar.gz`,
    "Unexpected source or build-input archive names",
  );
  assert(manifest.files.length === 4, "Expected both npm tarballs, source, and build inputs");
  assert(new Set(manifest.files.map((entry) => entry.filename)).size === 4, "Duplicate release files");
  assert(
    manifest.files.some((entry) => entry.filename === manifest.sourceFilename) &&
    manifest.files.some((entry) => entry.filename === manifest.inputsFilename),
    "Source and build-input archives require checksum coverage",
  );
  const checksumEntries = fs.readFileSync(path.join(directory, "SHA256SUMS"), "utf8").trim().split("\n");
  const expected = [...manifest.files, { filename: "release-manifest.json" }];
  assert(checksumEntries.length === expected.length, "Unexpected checksum coverage");
  for (const entry of expected) {
    assert(path.basename(entry.filename) === entry.filename, "Unsafe artifact filename");
    const filename = path.join(directory, entry.filename);
    const sha256 = digest(filename);
    assert(checksumEntries.includes(`${sha256}  ${entry.filename}`), `Checksum mismatch: ${entry.filename}`);
    if (entry.sha256) assert(sha256 === entry.sha256, `Manifest checksum mismatch: ${entry.filename}`);
    if (entry.size) assert(fs.statSync(filename).size === entry.size, `Size mismatch: ${entry.filename}`);
  }
  assert(manifest.packages.length === 2, "Expected exactly two npm packages");
  for (const key of Object.keys(names)) {
    const pkg = manifest.packages.find((candidate) => candidate.key === key);
    assert(pkg && pkg.name === names[key] && pkg.version === manifest.version, `Wrong ${key} artifact`);
    assert(manifest.files.some((entry) => entry.filename === pkg.filename), `Missing checksum coverage for ${key}`);
    verifyPackage(path.join(directory, pkg.filename), key, manifest.version);
    assert(integrity(path.join(directory, pkg.filename)) === pkg.integrity, `npm integrity mismatch: ${key}`);
  }
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), "htp-verify-"));
  try {
    const source = extractArchive(path.join(directory, manifest.sourceFilename), temporary, "source");
    const submodules = verifySourceTree(root, manifest.sourceCommit, source);
    assert(JSON.stringify(submodules) === JSON.stringify(manifest.submodules), "Pinned submodule manifest mismatch");
    requireSubmoduleLicenses(submodules, readJSON(path.join(source, "scripts/release-submodule-licenses.json")));
    assert(digest(path.join(source, "pnpm-lock.yaml")) === manifest.lockfileSha256, "Source lockfile digest mismatch");
    assert(manifest.lockfileSha256 === digest(path.join(root, "pnpm-lock.yaml")), "Source lockfile differs from checkout");
    const inputs = extractArchive(path.join(directory, manifest.inputsFilename), temporary, "build-inputs");
    verifyBuildInputs(source, inputs, manifest);
  } finally {
    fs.rmSync(temporary, { recursive: true, force: true });
  }
  console.log(`Verified v${manifest.version}: complete source, build inputs, and both npm tarballs`);
  return manifest;
}

function verifyBuildInputs(source, inputs, manifest) {
  for (const filename of ["package.json", "pnpm-lock.yaml"]) {
    assert(
      digest(path.join(source, filename)) === digest(path.join(inputs, filename)),
      `Build-input ${filename} differs from source`,
    );
  }
  assert(
    JSON.stringify(readJSON(path.join(inputs, "toolchain.json"))) === JSON.stringify(manifest.toolVersions),
    "Build-input toolchain differs from the release manifest",
  );
  const manager = manifest.packageManager;
  assert(
    manager?.filename === `pnpm-${manifest.toolVersions.pnpm}.tgz`,
    "Build inputs require the exact pinned pnpm distribution",
  );
  const managerFile = path.join(inputs, manager.filename);
  assert(integrity(managerFile) === manager.integrity, "Pinned pnpm integrity mismatch");
  const managerMetadata = packedManifest(managerFile);
  assert(
    managerMetadata.name === "pnpm" && managerMetadata.version === manifest.toolVersions.pnpm,
    "Wrong package-manager distribution",
  );
  assert(
    readJSON(path.join(source, "package.json")).packageManager === `pnpm@${manifest.toolVersions.pnpm}`,
    "Source packageManager differs from release toolchain",
  );
  assert(treeFiles(path.join(inputs, "pnpm-store")).length > 0, "Build inputs are missing offline dependencies");
}

function rebuild(directory) {
  const manifest = verify(directory);
  assert(process.version === manifest.toolVersions.node, "Rebuild requires the recorded Node.js version");
  assert(process.platform === manifest.toolVersions.platform && process.arch === manifest.toolVersions.arch, "Rebuild requires the recorded platform and architecture");
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), "htp-offline-rebuild-"));
  try {
    const source = extractArchive(path.join(directory, manifest.sourceFilename), temporary, "source");
    const inputs = extractArchive(path.join(directory, manifest.inputsFilename), temporary, "build-inputs");
    const manager = extractArchive(path.join(inputs, manifest.packageManager.filename), path.join(temporary, "manager"), "package");
    const executable = path.join(manager, "bin/pnpm.cjs");
    const bin = path.join(temporary, "bin");
    fs.mkdirSync(bin);
    fs.symlinkSync(executable, path.join(bin, "pnpm"));
    const environment = {
      ...process.env,
      CI: "true",
      HUSKY: "0",
      PATH: `${bin}${path.delimiter}${process.env.PATH}`,
      npm_config_offline: "true",
      npm_config_registry: "http://127.0.0.1:9",
      RELEASE_SOURCE_COMMIT: manifest.sourceCommit,
    };
    const runOffline = (cwd, ...argumentsList) => execFileSync(process.execPath, [executable, ...argumentsList], {
      cwd, env: environment, stdio: "inherit", timeout: 300_000,
    });
    for (const argumentsList of [
      ["install", "--offline", "--frozen-lockfile", "--ignore-scripts", "--store-dir", path.join(inputs, "pnpm-store")],
      ["run", "build"],
    ]) {
      runOffline(source, ...argumentsList);
    }
    for (const pkg of manifest.packages) {
      const destination = path.join(temporary, `rebuilt-${pkg.key}`);
      fs.mkdirSync(destination);
      runOffline(path.join(source, "packages", pkg.key), "pack", "--pack-destination", destination);
      const filenames = fs.readdirSync(destination);
      assert(filenames.length === 1 && filenames[0] === pkg.filename, `Unexpected offline ${pkg.key} tarball`);
      verifyPackageCorrespondence(path.join(directory, pkg.filename), path.join(destination, pkg.filename));
    }
    console.log(`Offline rebuild and repack match both v${manifest.version} tarballs`);
  } finally {
    fs.rmSync(temporary, { recursive: true, force: true });
  }
}

function verifyReleaseMetadata(directory, filename) {
  return verifyReleaseRecord(directory, verify(directory), readJSON(filename));
}

function verifyReleaseRecord(directory, manifest, release) {
  assert(release.tag_name === `v${manifest.version}`, "Remote release tag mismatch");
  assert(release.draft === false && release.published_at, "Corresponding source must be publicly released before npm publication");
  const expected = [...manifest.files.map((entry) => entry.filename), "release-manifest.json", "SHA256SUMS"].sort();
  assert(
    JSON.stringify(release.assets.map((asset) => asset.name).sort()) === JSON.stringify(expected),
    "Remote release assets are incomplete or unexpected",
  );
  const repository = manifest.repository.replace(/\.git$/, "");
  assert(release.html_url === `${repository}/releases/tag/v${manifest.version}`, "Wrong public release repository");
  for (const asset of release.assets) {
    assert(asset.state === "uploaded", `Incomplete public release asset: ${asset.name}`);
    assert(
      asset.browser_download_url === `${repository}/releases/download/v${manifest.version}/${asset.name}` &&
      asset.size === fs.statSync(path.join(directory, asset.name)).size,
      `Wrong public release asset: ${asset.name}`,
    );
  }
  return manifest;
}

function registryPackage(name, version) {
  const response = execFileSync("npm", [
    "view", `${name}@${version}`, "--json", "--registry=https://registry.npmjs.org/",
  ], { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"], timeout: 30_000 });
  const metadata = JSON.parse(response);
  if (Array.isArray(metadata) && metadata.length === 0) return null;
  return npmObject(metadata);
}

function sleepSync(milliseconds) {
  Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, milliseconds);
}

function waitForRegistryPackage(pkg, tag, validate) {
  let lastError;
  for (let attempt = 1; attempt <= publicationPollAttempts; attempt += 1) {
    let metadata = null;
    try {
      metadata = registryPackage(pkg.name, pkg.version);
    } catch (error) {
      if (!error.stderr?.toString().includes("E404")) throw error;
      lastError = error;
    }
    if (metadata) {
      try {
        validate(metadata);
        return metadata;
      } catch (error) {
        lastError = error;
      }
    }
    if (attempt < publicationPollAttempts) {
      console.log(
        `[npm] waiting for ${pkg.name}@${pkg.version} metadata after ${tag} publication ` +
        `(${attempt}/${publicationPollAttempts - 1})`,
      );
      sleepSync(publicationPollDelayMs);
    }
  }
  throw lastError ?? new Error(`Timed out waiting for ${pkg.name}@${pkg.version} metadata`);
}

function publish(directory) {
  const manifest = verify(directory);
  if (process.env.RELEASE_RESUME !== "true") validateTag(manifest.version);
  assert(process.env.GITHUB_ACTIONS === "true" && process.env.ACTIONS_ID_TOKEN_REQUEST_URL, "Publication requires GitHub Actions OIDC");
  const npmVersion = run("npm", ["--version"]).split(".").map(Number);
  assert(npmVersion[0] > 11 || (npmVersion[0] === 11 && (npmVersion[1] > 5 || (npmVersion[1] === 5 && npmVersion[2] >= 1))), "npm >=11.5.1 is required");
  return publishPackagePair(manifest.packages, {
    lookup: (pkg) => {
      try {
        return registryPackage(pkg.name, pkg.version);
      } catch (error) {
        assert(error.stderr?.toString().includes("E404"), `npm lookup failed for ${pkg.name}; refusing to assume absence`);
        return null;
      }
    },
    waitForPublished: (pkg, tag, validate) => waitForRegistryPackage(pkg, tag, validate),
    readTags: (name) => npmObject(JSON.parse(execFileSync("npm", [
      "view", name, "dist-tags", "--json", "--registry=https://registry.npmjs.org/",
    ], { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"], timeout: 30_000 }))),
    publish: (pkg, tag) => run("npm", [
      "publish", path.join(directory, pkg.filename), "--access", "public",
      "--ignore-scripts", "--provenance", "--tag", tag, "--registry=https://registry.npmjs.org/",
    ]),
  });
}

export { archiveTree, extractArchive, pinnedManagerPack, rebuild, requireSubmoduleLicenses, verify, verifyBuildInputs, verifyPackage, verifyPackageCorrespondence, verifyReleaseMetadata, verifyReleaseRecord, verifySourceTree };

if (process.argv[1] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])) {
  const [command, requestedDirectory, metadataFile] = process.argv.slice(2);
  const directory = path.resolve(requestedDirectory ?? path.join(os.tmpdir(), "huangyue-trellis-plus-release"));
  if (command === "prepare") prepare(directory);
  else if (command === "verify") verify(directory);
  else if (command === "rebuild") rebuild(directory);
  else if (command === "verify-release") verifyReleaseMetadata(directory, path.resolve(metadataFile));
  else if (command === "publish") publish(directory);
  else if (command === "refuse-directory-publish") {
    throw new Error("Publish the verified release tarball from GitHub Actions; directory publication would rebuild an unverified artifact.");
  } else {
    throw new Error("Usage: node scripts/release-artifacts.mjs prepare|verify|rebuild|publish <artifact-directory> | verify-release <artifact-directory> <release-json>");
  }
}

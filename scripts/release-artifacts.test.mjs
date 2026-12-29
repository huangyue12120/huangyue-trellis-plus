import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import {
  archiveTree,
  extractArchive,
  pinnedManagerPack,
  requireSubmoduleLicenses,
  verifyBuildInputs,
  verifyPackage,
  verifyPackageCorrespondence,
  verifyReleaseRecord,
  verifySourceTree,
} from "./release-artifacts.mjs";
import { isProductVersion } from "../packages/cli/scripts/product-release-line.js";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const coreName = "@huangyue12120/huangyue-trellis-plus-core";
const cliName = "@huangyue12120/huangyue-trellis-plus";

test("pinned pnpm accepts legacy arrays and npm 12 keyed objects", () => {
  const entry = {
    name: "pnpm", version: "10.32.1", filename: "pnpm-10.32.1.tgz",
    integrity: `sha512-${createHash("sha512").update("fixture").digest("base64")}`,
  };
  for (const output of [[entry], { pnpm: entry }]) {
    assert.deepEqual(pinnedManagerPack(output, entry.version), entry);
  }
  for (const output of [null, false, "pnpm", [], {}, [entry, entry], { pnpm: entry, other: entry }]) {
    assert.throws(() => pinnedManagerPack(output, entry.version), /Expected one pinned pnpm distribution/);
  }
  assert.throws(() => pinnedManagerPack({ other: entry }, entry.version), /output key/);
  for (const changes of [
    { name: "other" }, { version: "10.32.0" }, { filename: "../pnpm-10.32.1.tgz" },
    { filename: "/tmp/pnpm-10.32.1.tgz" }, { integrity: "sha512-invalid" }, { integrity: null },
  ]) {
    for (const output of [[{ ...entry, ...changes }], { pnpm: { ...entry, ...changes } }]) {
      assert.throws(() => pinnedManagerPack(output, entry.version), /pinned pnpm/);
    }
  }
  for (const output of [[null], { pnpm: null }]) {
    assert.throws(() => pinnedManagerPack(output, entry.version), /identity or version/);
  }
});

function tarball(context, changes = {}, omitted = []) {
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), "htp-package-test-"));
  context.after(() => fs.rmSync(temporary, { recursive: true, force: true }));
  const packaged = path.join(temporary, "package");
  fs.mkdirSync(path.join(packaged, "dist"), { recursive: true });
  fs.writeFileSync(path.join(packaged, "dist/index.js"), "export {};\n");
  for (const filename of ["LICENSE", "NOTICE", "SOURCE.md"]) {
    if (!omitted.includes(filename)) fs.copyFileSync(path.join(root, filename), path.join(packaged, filename));
  }
  fs.writeFileSync(path.join(packaged, "package.json"), JSON.stringify({
    name: cliName,
    version: "0.2.0",
    license: "AGPL-3.0-only",
    dependencies: { "@mindfoldhq/trellis-core": `npm:${coreName}@0.2.0` },
    ...changes,
  }));
  const filename = path.join(temporary, "fixture.tgz");
  execFileSync("tar", ["-czf", filename, "-C", temporary, "package"]);
  return filename;
}

test("packed CLI accepts only the exact product core alias", (context) => {
  assert.doesNotThrow(() => verifyPackage(tarball(context), "cli", "0.2.0"));
  assert.throws(() => verifyPackage(tarball(context, {
    dependencies: { "@mindfoldhq/trellis-core": "0.2.0" },
  }), "cli", "0.2.0"), /exact npm alias/);
  assert.throws(() => verifyPackage(tarball(context, {
    dependencies: { "@mindfoldhq/trellis-core": `npm:${coreName}@^0.2.0` },
  }), "cli", "0.2.0"), /exact npm alias/);
});

test("packed artifacts reject upstream identities and wrong release versions", (context) => {
  assert.throws(() => verifyPackage(tarball(context, {
    name: "@mindfoldhq/trellis",
  }), "cli", "0.2.0"), /Wrong package identity/);
  assert.throws(() => verifyPackage(tarball(context, {
    version: "0.1.0",
  }), "cli", "0.2.0"), /Wrong version/);
});

test("packed artifacts require the chosen license and source notices", (context) => {
  assert.throws(() => verifyPackage(tarball(context, {
    license: "MIT",
  }), "cli", "0.2.0"), /Wrong license/);
  for (const filename of ["LICENSE", "NOTICE", "SOURCE.md"]) {
    assert.throws(() => verifyPackage(tarball(context, {}, [filename]), "cli", "0.2.0"), /is missing/);
  }
});

test("offline package comparison checks paths, bytes, modes, and symlink targets", (context) => {
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), "htp-repack-test-"));
  context.after(() => fs.rmSync(temporary, { recursive: true, force: true }));
  const archive = (label, {
    entry = "export {};\n", executable = 0o755, target = "dist/index.js", extra = false, missing = false,
  } = {}) => {
    const directory = path.join(temporary, label);
    const packaged = path.join(directory, "package");
    fs.mkdirSync(path.join(packaged, "dist"), { recursive: true });
    fs.writeFileSync(path.join(packaged, "dist/index.js"), entry);
    if (!missing) {
      const bin = path.join(packaged, "trellis");
      fs.writeFileSync(bin, "#!/usr/bin/env node\n");
      fs.chmodSync(bin, executable);
    }
    if (extra) fs.writeFileSync(path.join(packaged, "unexpected.txt"), "extra\n");
    fs.symlinkSync(target, path.join(packaged, "link"));
    const filename = path.join(temporary, `${label}.tgz`);
    const mtime = label === "original" ? "@0" : "@1";
    execFileSync("tar", [`--mtime=${mtime}`, "-czf", filename, "-C", directory, "package"]);
    return filename;
  };
  const original = archive("original");
  const equivalent = archive("equivalent");
  assert.notDeepEqual(fs.readFileSync(original), fs.readFileSync(equivalent));
  assert.doesNotThrow(() => verifyPackageCorrespondence(original, equivalent));
  for (const [label, options, message] of [
    ["missing", { missing: true }, /Packed paths differ.*package\/trellis/],
    ["extra", { extra: true }, /Packed paths differ.*package\/unexpected.txt/],
    ["bytes", { entry: "export { changed };\n" }, /Packed contents differ for package\/dist\/index\.js/],
    ["mode", { executable: 0o644 }, /Packed mode differ for package\/trellis/],
    ["link", { target: "trellis" }, /Packed contents differ for package\/link/],
  ]) {
    assert.throws(() => verifyPackageCorrespondence(original, archive(label, options)), message);
  }
});

test("every recursively bundled submodule needs redistribution evidence for its exact pin", () => {
  const docs = { path: "docs-site", commit: "docs-pin" };
  const evidence = { "docs-site": { commit: docs.commit, license: "MIT", evidence: "docs-site/LICENSE" } };
  assert.doesNotThrow(() => requireSubmoduleLicenses([docs], evidence));
  assert.throws(() => requireSubmoduleLicenses([{ ...docs, commit: "new-pin" }], evidence), /docs-site@new-pin/);
  assert.throws(() => requireSubmoduleLicenses([
    docs, { path: "docs-site/nested", commit: "other-pin" },
  ], evidence), /docs-site\/nested@other-pin/);
  assert.throws(() => requireSubmoduleLicenses([docs], {
    "docs-site": { ...evidence[docs.path], evidence: "" },
  }), /Missing reviewed redistribution license/);
});

test("product source declares and reviews only the retained docs submodule", () => {
  const declared = execFileSync("git", [
    "config", "--file", path.join(root, ".gitmodules"), "--get-regexp", "^submodule\\..*\\.path$",
  ], { cwd: root, encoding: "utf8" }).trim().split("\n").map((entry) => entry.split(" ")[1]);
  const submodules = execFileSync("git", ["ls-files", "--stage", "-z"], {
    cwd: root, encoding: "utf8",
  }).split("\0").filter((entry) => entry.startsWith("160000 ")).map((entry) => {
    const [metadata, filename] = entry.split("\t");
    return { path: filename, commit: metadata.split(" ")[1] };
  });
  const reviews = JSON.parse(fs.readFileSync(path.join(root, "scripts/release-submodule-licenses.json"), "utf8"));
  assert.deepEqual(declared, ["docs-site"]);
  assert.deepEqual(submodules.map((entry) => entry.path), declared);
  assert.deepEqual(Object.keys(reviews), declared);
  assert.doesNotThrow(() => requireSubmoduleLicenses(submodules, reviews));
  assert.equal(fs.existsSync(path.join(root, "marketplace")), false);
  assert.throws(() => requireSubmoduleLicenses([
    ...submodules, { path: "marketplace", commit: "unreviewed-pin" },
  ], reviews), /marketplace@unreviewed-pin/);
});

test("version gate fails closed on upstream identities, bad aliases, and bad tags", (context) => {
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), "htp-preflight-test-"));
  context.after(() => fs.rmSync(temporary, { recursive: true, force: true }));
  const script = path.join(temporary, "packages/cli/scripts/release-preflight.js");
  fs.mkdirSync(path.dirname(script), { recursive: true });
  fs.mkdirSync(path.join(temporary, "packages/core"), { recursive: true });
  fs.writeFileSync(path.join(temporary, "package.json"), '{"type":"module"}');
  fs.copyFileSync(path.join(root, "packages/cli/scripts/release-preflight.js"), script);
  fs.copyFileSync(path.join(root, "packages/cli/scripts/release-policy.js"), path.join(path.dirname(script), "release-policy.js"));
  const core = { name: coreName, version: "0.2.0" };
  const cli = {
    name: cliName,
    version: "0.2.0",
    dependencies: { "@mindfoldhq/trellis-core": `workspace:${coreName}@*` },
  };
  const invoke = (coreChanges = {}, cliChanges = {}, tag = "v0.2.0") => {
    fs.writeFileSync(path.join(temporary, "packages/core/package.json"), JSON.stringify({ ...core, ...coreChanges }));
    fs.writeFileSync(path.join(temporary, "packages/cli/package.json"), JSON.stringify({ ...cli, ...cliChanges }));
    return spawnSync(process.execPath, [script, "check-versions", "--require-tag"], {
      encoding: "utf8",
      env: { ...process.env, GITHUB_REF: `refs/tags/${tag}`, GITHUB_REF_NAME: tag },
    });
  };
  assert.equal(invoke().status, 0);
  assert.match(invoke({ name: "@mindfoldhq/trellis-core" }).stderr, /Unexpected package identity/);
  assert.match(invoke({}, { dependencies: { "@mindfoldhq/trellis-core": "workspace:*" } }).stderr, /must alias/);
  assert.match(invoke({ version: "0.2.1" }).stderr, /Version mismatch/);
  assert.match(invoke({}, {}, "v0.2.1").stderr, /does not match package version/);
});

test("source bundling rejects dirty, untracked, and uninitialized submodule inputs", (context) => {
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), "htp-source-test-"));
  context.after(() => fs.rmSync(temporary, { recursive: true, force: true }));
  const repository = path.join(temporary, "repository");
  fs.mkdirSync(repository);
  const git = (...argumentsList) => execFileSync("git", argumentsList, { cwd: repository, encoding: "utf8" }).trim();
  git("init", "-q");
  fs.writeFileSync(path.join(repository, "source.txt"), "recorded source\n");
  git("add", "source.txt");
  const tree = git("write-tree");
  const destination = path.join(temporary, "source");
  assert.doesNotThrow(() => archiveTree(repository, tree, destination, []));
  assert.equal(fs.readFileSync(path.join(destination, "source.txt"), "utf8"), "recorded source\n");
  fs.writeFileSync(path.join(repository, "source.txt"), "unrecorded source\n");
  assert.throws(() => archiveTree(repository, tree, destination, []));
  fs.writeFileSync(path.join(repository, "source.txt"), "recorded source\n");
  fs.writeFileSync(path.join(repository, "untracked.txt"), "missing from tree\n");
  assert.throws(() => archiveTree(repository, tree, destination, []), /Untracked source inputs/);
  fs.unlinkSync(path.join(repository, "untracked.txt"));
  git("update-index", "--add", "--cacheinfo", "160000,0123456789012345678901234567890123456789,deps/module");
  const submoduleTree = git("write-tree");
  fs.mkdirSync(path.join(repository, "deps/module"), { recursive: true });
  assert.throws(() => archiveTree(repository, submoduleTree, destination, []), /Uninitialized submodule/);
});

test("complete source verification detects missing files, altered blobs, and executable modes", (context) => {
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), "htp-tree-test-"));
  context.after(() => fs.rmSync(temporary, { recursive: true, force: true }));
  const repository = path.join(temporary, "repository");
  const source = path.join(temporary, "source");
  fs.mkdirSync(repository);
  const git = (...argumentsList) => execFileSync("git", argumentsList, { cwd: repository, encoding: "utf8" }).trim();
  git("init", "-q");
  fs.writeFileSync(path.join(repository, "source.txt"), "exact source\n");
  fs.writeFileSync(path.join(repository, "executable"), "executable source\n", { mode: 0o755 });
  fs.symlinkSync("source.txt", path.join(repository, "link"));
  git("add", ".");
  const tree = git("write-tree");
  archiveTree(repository, tree, source, []);
  assert.deepEqual(verifySourceTree(repository, tree, source), []);
  fs.chmodSync(path.join(source, "executable"), 0o644);
  assert.throws(() => verifySourceTree(repository, tree, source), /executable mode mismatch/);
  fs.chmodSync(path.join(source, "executable"), 0o755);
  fs.writeFileSync(path.join(source, "source.txt"), "changed source\n");
  assert.throws(() => verifySourceTree(repository, tree, source), /differs from pinned Git object/);
  fs.unlinkSync(path.join(source, "source.txt"));
  assert.throws(() => verifySourceTree(repository, tree, source), /paths do not match/);
});

test("complete source archive fails closed on tracked private candidates and requires exact reviewed blobs", (context) => {
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), "htp-source-privacy-test-"));
  context.after(() => fs.rmSync(temporary, { recursive: true, force: true }));
  const repository = path.join(temporary, "repository");
  fs.mkdirSync(path.join(repository, ".trellis/tasks/example"), { recursive: true });
  const filename = ".trellis/tasks/example/prd.md";
  fs.writeFileSync(path.join(repository, filename), "synthetic public-scope fixture\n");
  const git = (...argumentsList) => execFileSync("git", argumentsList, { cwd: repository, encoding: "utf8" }).trim();
  git("init", "-q");
  git("add", ".");
  let tree = git("write-tree");
  assert.throws(() => archiveTree(repository, tree, path.join(temporary, "blocked"), []), /Source privacy gate blocked 1/);
  const review = {
    schema_version: 1,
    reviewed_entries: [{ path: filename, git_blob: git("hash-object", filename), classification: "public", review_ref: "synthetic-fixture-review" }],
  };
  fs.mkdirSync(path.join(repository, "scripts"));
  fs.writeFileSync(path.join(repository, "scripts/release-source-public-scope.json"), JSON.stringify(review));
  git("add", ".");
  tree = git("write-tree");
  assert.doesNotThrow(() => archiveTree(repository, tree, path.join(temporary, "approved"), []));
  fs.writeFileSync(path.join(repository, filename), "modified synthetic fixture\n");
  git("add", ".");
  tree = git("write-tree");
  assert.throws(() => archiveTree(repository, tree, path.join(temporary, "stale"), []), /Stale source public-scope approval/);
  fs.writeFileSync(path.join(repository, filename), "synthetic public-scope fixture\n");
  fs.writeFileSync(path.join(repository, ".env"), "SYNTHETIC_PRIVATE_SENTINEL\n");
  git("add", ".");
  tree = git("write-tree");
  assert.throws(() => archiveTree(repository, tree, path.join(temporary, "forbidden"), []), /Source privacy gate blocked/);
});

test("archive extraction rejects traversal, escaping links, and entries beneath links", (context) => {
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), "htp-archive-test-"));
  context.after(() => fs.rmSync(temporary, { recursive: true, force: true }));
  const fixture = (entries, index) => {
    const filename = path.join(temporary, `${index}.tar.gz`);
    execFileSync("python3", ["-c", `
import io, json, sys, tarfile
with tarfile.open(sys.argv[1], "w:gz") as archive:
    for entry in json.loads(sys.argv[2]):
        member = tarfile.TarInfo(entry["name"])
        if "link" in entry:
            member.type = tarfile.SYMTYPE
            member.linkname = entry["link"]
            archive.addfile(member)
        else:
            member.size = 1
            archive.addfile(member, io.BytesIO(b"x"))
`, filename, JSON.stringify(entries)]);
    return filename;
  };
  const cases = [
    [{ name: "source/../escaped" }],
    [{ name: "source/link", link: "../../escaped" }],
    [{ name: "source/link", link: "safe" }, { name: "source/link/payload" }],
    [{ name: "source/file" }, { name: "source/file" }],
  ];
  for (const [index, entries] of cases.entries()) {
    const destination = path.join(temporary, `destination-${index}`);
    assert.throws(() => extractArchive(fixture(entries, index), destination, "source"), /Command failed/);
    assert.equal(fs.existsSync(destination), false);
  }
  assert.equal(fs.existsSync(path.join(temporary, "escaped")), false);
  const valid = fixture([{ name: "source/file" }, { name: "source/link", link: "file" }], "valid");
  const extracted = extractArchive(valid, path.join(temporary, "valid"), "source");
  assert.equal(fs.readFileSync(path.join(extracted, "link"), "utf8"), "x");
});

test("build inputs require matching lockfile, pinned pnpm integrity, and offline dependencies", (context) => {
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), "htp-input-test-"));
  context.after(() => fs.rmSync(temporary, { recursive: true, force: true }));
  const source = path.join(temporary, "source");
  const inputs = path.join(temporary, "inputs");
  for (const directory of [source, inputs]) {
    fs.mkdirSync(directory);
    fs.writeFileSync(path.join(directory, "package.json"), '{"packageManager":"pnpm@10.32.1"}');
    fs.writeFileSync(path.join(directory, "pnpm-lock.yaml"), "lockfileVersion: '9.0'\n");
  }
  const toolVersions = { pnpm: "10.32.1", node: process.version };
  fs.writeFileSync(path.join(inputs, "toolchain.json"), JSON.stringify(toolVersions));
  const filename = "pnpm-10.32.1.tgz";
  fs.copyFileSync(tarball(context, { name: "pnpm", version: "10.32.1" }), path.join(inputs, filename));
  const integrity = "sha512-" + createHash("sha512").update(fs.readFileSync(path.join(inputs, filename))).digest("base64");
  const manifest = { toolVersions, packageManager: { filename, integrity } };
  fs.mkdirSync(path.join(inputs, "pnpm-store"));
  assert.throws(() => verifyBuildInputs(source, inputs, manifest), /missing offline dependencies/);
  fs.writeFileSync(path.join(inputs, "pnpm-store/dependency"), "cached input");
  assert.doesNotThrow(() => verifyBuildInputs(source, inputs, manifest));
  fs.writeFileSync(path.join(inputs, "pnpm-lock.yaml"), "different lockfile");
  assert.throws(() => verifyBuildInputs(source, inputs, manifest), /differs from source/);
  fs.copyFileSync(path.join(source, "pnpm-lock.yaml"), path.join(inputs, "pnpm-lock.yaml"));
  fs.appendFileSync(path.join(inputs, filename), "tampering");
  assert.throws(() => verifyBuildInputs(source, inputs, manifest), /pnpm integrity mismatch/);
});

test("release reuse requires a public matching tag, repository, assets, and sizes", (context) => {
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), "htp-remote-test-"));
  context.after(() => fs.rmSync(temporary, { recursive: true, force: true }));
  const repository = "https://github.com/example/product";
  const filenames = ["core.tgz", "cli.tgz", "source.tar.gz", "inputs.tar.gz"];
  for (const filename of [...filenames, "release-manifest.json", "SHA256SUMS"]) {
    fs.writeFileSync(path.join(temporary, filename), "asset");
  }
  const manifest = { version: "0.2.0", repository: `${repository}.git`, files: filenames.map((filename) => ({ filename })) };
  const release = {
    tag_name: "v0.2.0",
    draft: false,
    published_at: "2026-12-12T00:00:00Z",
    html_url: `${repository}/releases/tag/v0.2.0`,
    assets: [...filenames, "release-manifest.json", "SHA256SUMS"].map((name) => ({
      name, size: 5, state: "uploaded", browser_download_url: `${repository}/releases/download/v0.2.0/${name}`,
    })),
  };
  assert.equal(verifyReleaseRecord(temporary, manifest, release), manifest);
  assert.throws(() => verifyReleaseRecord(temporary, manifest, { ...release, tag_name: "v0.1.0" }), /tag mismatch/);
  assert.throws(() => verifyReleaseRecord(temporary, manifest, { ...release, draft: true }), /publicly released/);
  assert.throws(() => verifyReleaseRecord(temporary, manifest, { ...release, html_url: "https://github.com/other/product" }), /repository/);
  assert.throws(() => verifyReleaseRecord(temporary, manifest, { ...release, assets: release.assets.slice(1) }), /incomplete/);
  assert.throws(() => verifyReleaseRecord(temporary, manifest, {
    ...release, assets: release.assets.map((asset) => ({ ...asset, size: 6 })),
  }), /Wrong public release asset/);
});

test("product migration history starts at stable 0.1.1 and excludes prototypes", () => {
  for (const version of ["0.0.0-stage", "0.1.0", "0.1.1-rc.0"]) assert.equal(isProductVersion(version), false);
  for (const version of ["0.1.1", "0.1.1+build", "0.1.2-beta.0", "0.1.99", "0.2.0", "1.0.0"]) assert.equal(isProductVersion(version), true);
  for (const version of ["invalid", "../0.2.0", "0.2.0-01", null]) assert.throws(() => isProductVersion(version), /Invalid npm version/);
});

test("continuity excludes prototype history and cannot substitute upstream manifests", (context) => {
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), "htp-continuity-test-"));
  context.after(() => fs.rmSync(temporary, { recursive: true, force: true }));
  const cli = path.join(temporary, "packages/cli");
  const scripts = path.join(cli, "scripts");
  const productManifests = path.join(cli, "src/migrations/product-manifests");
  const upstreamManifests = path.join(cli, "src/migrations/manifests");
  const bin = path.join(temporary, "bin");
  for (const directory of [scripts, productManifests, upstreamManifests, bin]) {
    fs.mkdirSync(directory, { recursive: true });
  }
  fs.writeFileSync(path.join(temporary, "package.json"), '{"type":"module"}');
  fs.writeFileSync(path.join(cli, "package.json"), '{"version":"0.1.1"}');
  for (const filename of ["check-manifest-continuity.js", "product-release-line.js"]) {
    fs.copyFileSync(path.join(root, "packages/cli/scripts", filename), path.join(scripts, filename));
  }
  fs.writeFileSync(path.join(bin, "npm"), "#!/usr/bin/env node\nprocess.stdout.write(process.env.HUANGYUE_TEST_NPM_VERSIONS);\n", { mode: 0o755 });
  const baseline = { distribution: cliName, version: "0.1.1", migrations: [] };
  fs.writeFileSync(path.join(productManifests, "0.1.1.json"), JSON.stringify(baseline));
  fs.writeFileSync(path.join(upstreamManifests, "0.1.2.json"), '{"version":"0.1.2","migrations":[]}');
  const invoke = (versions) => spawnSync(process.execPath, [path.join(scripts, "check-manifest-continuity.js")], {
    encoding: "utf8",
    env: {
      ...process.env,
      PATH: `${bin}${path.delimiter}${process.env.PATH}`,
      HUANGYUE_TEST_NPM_VERSIONS: JSON.stringify(versions),
    },
  });
  const prototypes = invoke(["0.0.0-stage", "0.1.0"]);
  assert.equal(prototypes.status, 0, prototypes.stderr);
  assert.match(prototypes.stdout, /0 published product versions; 2 pre-0\.1\.1 prototype versions excluded/);
  const publishedBaseline = invoke(["0.1.0", "0.1.1"]);
  assert.equal(publishedBaseline.status, 0, publishedBaseline.stderr);
  assert.match(publishedBaseline.stdout, /1 published product versions/);
  const missingProduct = invoke(["0.1.0", "0.1.1", "0.1.2"]);
  assert.notEqual(missingProduct.status, 0);
  assert.match(missingProduct.stderr, /product-manifests\/0\.1\.2\.json/);
  fs.writeFileSync(path.join(productManifests, "0.1.1.json"), JSON.stringify({ ...baseline, distribution: "@mindfoldhq/trellis" }));
  assert.match(invoke([]).stderr, /Invalid product migration manifest/);
});

test("manifest creation accepts the baseline and rejects earlier or published versions", (context) => {
  const temporary = fs.mkdtempSync(path.join(os.tmpdir(), "htp-create-manifest-"));
  context.after(() => fs.rmSync(temporary, { recursive: true, force: true }));
  const scripts = path.join(temporary, "scripts");
  const manifests = path.join(temporary, "src/migrations/product-manifests");
  const bin = path.join(temporary, "bin");
  for (const directory of [scripts, manifests, bin]) fs.mkdirSync(directory, { recursive: true });
  fs.writeFileSync(path.join(temporary, "package.json"), '{"type":"module","version":"0.1.1"}');
  for (const filename of ["create-manifest.js", "product-release-line.js"]) {
    fs.copyFileSync(path.join(root, "packages/cli/scripts", filename), path.join(scripts, filename));
  }
  fs.writeFileSync(path.join(bin, "npm"), "#!/usr/bin/env node\nprocess.stdout.write(process.env.HUANGYUE_TEST_NPM_VERSION);\n", { mode: 0o755 });
  const invoke = (version, publishedVersion = "") => spawnSync(process.execPath, [path.join(scripts, "create-manifest.js"), "--stdin"], {
    input: JSON.stringify({ version, description: "Test release", changelog: "Test release", force: true }),
    encoding: "utf8",
    env: {
      ...process.env,
      PATH: `${bin}${path.delimiter}${process.env.PATH}`,
      HUANGYUE_TEST_NPM_VERSION: publishedVersion,
    },
  });
  const prototype = invoke("0.1.0");
  assert.equal(prototype.status, 1, prototype.stderr);
  assert.match(prototype.stderr, /product migration chain starts at 0\.1\.1/);
  assert.equal(fs.existsSync(path.join(manifests, "0.1.0.json")), false);
  const baseline = invoke("0.1.1");
  assert.equal(baseline.status, 0, baseline.stderr);
  assert.equal(JSON.parse(fs.readFileSync(path.join(manifests, "0.1.1.json"), "utf8")).distribution, cliName);
  const published = invoke("0.1.1", "0.1.1");
  assert.equal(published.status, 1, published.stderr);
  assert.match(published.stderr, /Version 0\.1\.1 is already published/);
});

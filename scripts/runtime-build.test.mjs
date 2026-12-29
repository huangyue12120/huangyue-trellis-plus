import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { checkoutMetadata, runtimeBuildManifest, writeRuntimeBuild } from "./runtime-build.mjs";

test("runtime identity follows script bytes and ignores Python caches", (context) => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "runtime-build-"));
  context.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  fs.writeFileSync(path.join(directory, "__main__.py"), "print('entry')\n");
  fs.writeFileSync(path.join(directory, "runtime.py"), "VERSION = 1\n");
  const metadata = { version: "0.2.0-dev.20261218", commit: "synthetic", dirty: true };
  const original = writeRuntimeBuild(directory, metadata);
  assert.deepEqual(original, runtimeBuildManifest(directory, metadata));
  fs.mkdirSync(path.join(directory, "__pycache__"));
  fs.writeFileSync(path.join(directory, "__pycache__", "runtime.py"), "cache");
  assert.deepEqual(original, runtimeBuildManifest(directory, metadata));
  fs.writeFileSync(path.join(directory, "runtime.py"), "VERSION = 2\n");
  const changed = runtimeBuildManifest(directory, metadata);
  assert.notEqual(changed.build_id, original.build_id);
  assert.notEqual(changed.scripts["runtime.py"], original.scripts["runtime.py"]);
  assert.equal(changed.scripts["__main__.py"], original.scripts["__main__.py"]);
  assert.notEqual(runtimeBuildManifest(directory, { ...metadata, version: "0.2.0-dev.2" }).build_id, changed.build_id);
});

test("unknown checkout metadata stays unknown and linked scripts are rejected", (context) => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "runtime-unknown-"));
  context.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  assert.deepEqual(checkoutMetadata(directory, "0.2.0-dev.1"), {
    version: "0.2.0-dev.1", commit: "unknown", dirty: "unknown",
  });
  fs.writeFileSync(path.join(directory, "__main__.py"), "pass\n");
  fs.symlinkSync("__main__.py", path.join(directory, "runtime.py"));
  assert.throws(() => runtimeBuildManifest(directory, { version: "test" }), /rejects symlink/);
});

test("verified extracted source rebuild retains its pinned clean commit", (context) => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "runtime-pinned-"));
  context.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  const commit = "a".repeat(40);
  assert.deepEqual(checkoutMetadata(directory, "0.7.0-dev.20261229.1", commit), {
    version: "0.7.0-dev.20261229.1", commit, dirty: false,
  });
  assert.throws(() => checkoutMetadata(directory, "0.7.0-dev.20261229.1", "unknown"), /Invalid pinned source commit/);
  fs.mkdirSync(path.join(directory, ".git"));
  assert.throws(() => checkoutMetadata(directory, "0.7.0-dev.20261229.1", commit), /requires an extracted source archive/);
});

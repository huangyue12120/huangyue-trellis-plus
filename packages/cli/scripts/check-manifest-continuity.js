#!/usr/bin/env node
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { isProductVersion, PACKAGE_NAME, PRODUCT_BASELINE_VERSION } from "./product-release-line.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const MANIFESTS_DIR = path.join(__dirname, "../src/migrations/product-manifests");

function readLocalManifestVersions() {
  const versions = new Set();
  for (const filename of fs.readdirSync(MANIFESTS_DIR)) {
    if (!filename.endsWith(".json")) continue;
    const manifest = JSON.parse(fs.readFileSync(path.join(MANIFESTS_DIR, filename), "utf8"));
    if (
      filename !== `${manifest.version}.json` ||
      !isProductVersion(manifest.version) ||
      manifest.distribution !== PACKAGE_NAME ||
      !Array.isArray(manifest.migrations)
    ) {
      throw new Error(`Invalid product migration manifest: ${filename}`);
    }
    versions.add(manifest.version);
  }
  return versions;
}

function fetchNpmVersions() {
  try {
    const output = execFileSync("npm", [
      "view", PACKAGE_NAME, "versions", "--json", "--registry=https://registry.npmjs.org/",
    ], { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"], timeout: 30_000 });
    const parsed = JSON.parse(output);
    const versions = Array.isArray(parsed) ? parsed : [parsed];
    versions.forEach(isProductVersion);
    return versions;
  } catch (err) {
    const stderr = err.stderr?.toString() ?? "";
    if (stderr.includes("E404")) {
      return [];
    }
    throw err;
  }
}

function main() {
  const localVersions = readLocalManifestVersions();
  const npmVersions = fetchNpmVersions();
  const productVersions = npmVersions.filter(isProductVersion);
  const missing = productVersions.filter((version) => !localVersions.has(version));
  if (missing.length > 0) {
    throw new Error(
      "Published product migration manifests are missing:\n" +
      missing.map((version) => `  - src/migrations/product-manifests/${version}.json`).join("\n") +
      "\nRestore the exact published product manifests or issue a new version. " +
      `Use the product migration history beginning at ${PRODUCT_BASELINE_VERSION}.`,
    );
  }
  const currentVersion = JSON.parse(fs.readFileSync(path.join(__dirname, "../package.json"), "utf8")).version;
  if (!localVersions.has(currentVersion)) {
    throw new Error(`Create a product migration manifest for the current release: ${currentVersion}`);
  }
  console.log(
    `Manifest continuity OK: ${localVersions.size} product manifests, ` +
    `${productVersions.length} published product versions; ` +
    `${npmVersions.length - productVersions.length} pre-${PRODUCT_BASELINE_VERSION} prototype versions excluded.`,
  );
}

if (process.argv[1] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])) {
  main();
}

export { readLocalManifestVersions };

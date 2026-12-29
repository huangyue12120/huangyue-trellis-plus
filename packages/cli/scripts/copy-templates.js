#!/usr/bin/env node

/**
 * Cross-platform script to copy template files to dist/
 *
 * This script copies src/templates/ to dist/templates/ (excluding .ts files).
 *
 * The templates are GENERIC templates for user projects:
 * - src/templates/trellis/ - Workflow scripts and config
 * - src/templates/claude/ - Claude Code commands, agents, hooks
 * - src/templates/cursor/ - Cursor commands
 * - src/templates/iflow/ - iFlow CLI commands, agents, hooks
 * - src/templates/opencode/ - OpenCode commands, agents, hooks
 * - src/templates/codex/ - Codex agents, hooks, config
 * - src/templates/kilo/ - Kilo CLI commands
 * - src/templates/antigravity/ - Antigravity workflows
 * - src/templates/kiro/ - Kiro Code skills
 * - src/templates/gemini/ - Gemini CLI commands (TOML)
 * - src/templates/markdown/ - Markdown templates (spec, guides)
 *
 * Note: We NO LONGER copy from the project's own .trellis/, .cursor/, .claude/
 * because those may be customized for the Trellis project itself.
 */

import { cpSync, readdirSync, statSync, mkdirSync, readFileSync } from "node:fs";
import { join, extname, resolve } from "node:path";
import { checkoutMetadata, writeRuntimeBuild } from "../../../scripts/runtime-build.mjs";

const EXCLUDED_TEMPLATE_ENTRIES = new Set(["__pycache__", ".DS_Store"]);
const EXCLUDED_TEMPLATE_EXTENSIONS = new Set([".pyc", ".pyo", ".ts"]);

function shouldSkipTemplateEntry(entry) {
  return (
    EXCLUDED_TEMPLATE_ENTRIES.has(entry) ||
    EXCLUDED_TEMPLATE_EXTENSIONS.has(extname(entry))
  );
}

/**
 * Recursively copy directory, excluding source and runtime cache artifacts.
 * Python hooks are executed during local tests, so ignored `__pycache__`
 * directories can exist in src/templates; they must not be copied into the npm
 * tarball.
 *
 * @param {string} src - Source directory
 * @param {string} dest - Destination directory
 */
function copyDir(src, dest) {
  mkdirSync(dest, { recursive: true });

  for (const entry of readdirSync(src)) {
    if (shouldSkipTemplateEntry(entry)) {
      continue;
    }

    const srcPath = join(src, entry);
    const destPath = join(dest, entry);
    const stat = statSync(srcPath);

    if (stat.isDirectory()) {
      copyDir(srcPath, destPath);
    } else {
      cpSync(srcPath, destPath);
    }
  }
}

// Copy src/templates to dist/templates
copyDir("src/templates", "dist/templates");
writeRuntimeBuild(
  "dist/templates/trellis/scripts/agent_memory",
  checkoutMetadata(resolve("../.."), JSON.parse(readFileSync("package.json", "utf8")).version, process.env.RELEASE_SOURCE_COMMIT),
);
console.log("Copied src/templates/ to dist/templates/");

// Copy src/migrations/manifests to dist/migrations/manifests
copyDir("src/migrations/manifests", "dist/migrations/manifests");
console.log("Copied src/migrations/manifests/ to dist/migrations/manifests/");
copyDir("src/migrations/product-manifests", "dist/migrations/product-manifests");
console.log("Copied src/migrations/product-manifests/ to dist/migrations/product-manifests/");

console.log("Template copy complete.");

import fs from "node:fs";
import path from "node:path";
import { createHash } from "node:crypto";

export const SOURCE_REVIEW = "scripts/release-source-public-scope.json";

export function sourcePrivacyClass(filename) {
  const parts = filename.split("/");
  if (parts.some((part) => !part || part === ".." || part === ".") || path.posix.isAbsolute(filename) || /[\\\0\r\n]/.test(filename)) throw new Error("Unsafe source privacy path");
  if (/^\.trellis\/(?:memory|runtime|\.runtime)(?:\/|$)/.test(filename) ||
      parts.some((part) => /^(?:workflow-traces|memory-store|agent-memory-store|private[-_]memory|local[-_]memory|local[-_]runtime|\.runtime|\.aws|\.ssh|\.workspace-migration)$/.test(part)) ||
      parts.some((part) => /^(?:\.env(?:\..*)?|\.npmrc|.*\.(?:sqlite3?|db|pem|key))$/i.test(part))) {
    return "forbidden";
  }
  if (/^\.trellis\/(?:tasks|workspace|research|backups?|\.developer|\.current-task)(?:\/|$)/.test(filename) ||
      parts.some((part) => /^(?:research|evidence|backups?|\.backup[^/]*|\.local-artifacts)$/.test(part)) ||
      /\.(?:stdout|stderr|log)$/.test(filename)) return "review_required";
  return "public_candidate";
}

export function assertSourcePublicScope(entries, review = null) {
  const approvals = new Map();
  if (review !== null) {
    if (review?.schema_version !== 1 || !Array.isArray(review.reviewed_entries)) throw new Error("Unsupported source public-scope review");
    for (const entry of review.reviewed_entries) {
      if (typeof entry?.path !== "string" || sourcePrivacyClass(entry.path) !== "review_required" ||
          !/^(?:[a-f0-9]{40}|[a-f0-9]{64})$/.test(entry.git_blob) ||
          entry.classification !== "public" ||
          typeof entry.review_ref !== "string" || !/^[A-Za-z0-9][A-Za-z0-9._/-]{0,159}$/.test(entry.review_ref) ||
          approvals.has(entry.path)) throw new Error("Invalid exact source public-scope approval");
      approvals.set(entry.path, entry.git_blob);
    }
  }
  const blocked = [];
  for (const entry of entries) {
    const classification = sourcePrivacyClass(entry.filename);
    if (classification === "forbidden" || (classification === "review_required" && approvals.get(entry.filename) !== entry.object)) {
      blocked.push({ path: entry.filename, git_blob: entry.object, classification });
    }
  }
  for (const [filename, object] of approvals) {
    if (!entries.some((entry) => entry.filename === filename && entry.object === object)) throw new Error("Stale source public-scope approval");
  }
  if (blocked.length) {
    const inventory = createHash("sha256").update(JSON.stringify(blocked)).digest("hex");
    throw new Error(`Source privacy gate blocked ${blocked.length} unreviewed/forbidden entries (inventory sha256 ${inventory}); complete source must not be published`);
  }
  return { entries: entries.length, reviewed_entries: approvals.size, status: "passed" };
}

export function checkSourcePublicScope(directory, entries) {
  const filename = path.join(directory, SOURCE_REVIEW);
  let review = null;
  if (fs.existsSync(filename)) {
    if (!fs.lstatSync(filename).isFile() || fs.statSync(filename).size > 2 * 1024 * 1024) throw new Error("Invalid source public-scope review file");
    review = JSON.parse(fs.readFileSync(filename, "utf8"));
  }
  return assertSourcePublicScope(entries, review);
}

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const packageKey = process.argv[2];
if (!["core", "cli"].includes(packageKey)) {
  throw new Error("Usage: node scripts/package-notices.mjs core|cli");
}
const destination = path.join(root, "packages", packageKey);
for (const filename of ["LICENSE", "NOTICE", "SOURCE.md"]) {
  fs.copyFileSync(path.join(root, filename), path.join(destination, filename));
}
if (packageKey === "cli") {
  fs.copyFileSync(path.join(root, "README.md"), path.join(destination, "README.md"));
}

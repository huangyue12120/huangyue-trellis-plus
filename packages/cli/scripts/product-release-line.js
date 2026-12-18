export const PACKAGE_NAME = "@huangyue12120/huangyue-trellis-plus";
export const PRODUCT_BASELINE_VERSION = "0.1.1";

const [baselineMajor, baselineMinor, baselinePatch] = PRODUCT_BASELINE_VERSION.split(".").map(Number);

export function isProductVersion(version) {
  const match = typeof version === "string" && /^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$/.exec(version);
  if (!match || match[4]?.split(".").some((part) => /^\d+$/.test(part) && part.length > 1 && part.startsWith("0"))) {
    throw new Error(`Invalid npm version: ${String(version)}`);
  }
  const [major, minor, patch] = match.slice(1, 4).map(Number);
  const difference = major - baselineMajor || minor - baselineMinor || patch - baselinePatch;
  return difference > 0 || (difference === 0 && match[4] === undefined);
}

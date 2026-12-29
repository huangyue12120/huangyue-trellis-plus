export const PRODUCT_PACKAGES = {
  core: "@huangyue12120/huangyue-trellis-plus-core",
  cli: "@huangyue12120/huangyue-trellis-plus",
};
export const DEV_BRANCH = "v0.7-dev";
export const REGISTRY = "https://registry.npmjs.org/";

function requireState(condition, message) {
  if (!condition) throw new Error(message);
}

export function npmObject(value) {
  const selected = Array.isArray(value) && value.length === 1 ? value[0] : value;
  requireState(selected !== null && typeof selected === "object" && !Array.isArray(selected) && Object.keys(selected).length > 0,
    "Expected one npm metadata object");
  return selected;
}

export function npmVersionValue(value) {
  const selected = Array.isArray(value) && value.length === 1 ? value[0] : value;
  requireState(typeof selected === "string" && selected.length > 0, "Expected one npm version string");
  return selected;
}

export function validateReleaseDate(value) {
  requireState(typeof value === "string" && /^\d{8}$/.test(value), "Expected YYYYMMDD release date");
  const timestamp = new Date(`${value.slice(0, 4)}-${value.slice(4, 6)}-${value.slice(6, 8)}T00:00:00.000Z`);
  requireState(
    Number.isFinite(timestamp.getTime()) && timestamp.toISOString().slice(0, 10).replaceAll("-", "") === value,
    "Invalid calendar release date",
  );
  return value;
}

export function releaseDate(now = new Date()) {
  const parts = new Intl.DateTimeFormat("en", {
    timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit",
  }).formatToParts(now);
  return validateReleaseDate(["year", "month", "day"].map((key) => parts.find((part) => part.type === key).value).join(""));
}

export function parseDevVersion(version) {
  const match = /^0\.7\.0-dev\.(\d{8})\.([1-9]\d*)$/.exec(version);
  requireState(match && Number.isSafeInteger(Number(match[2])), "Expected 0.7.0-dev.YYYYMMDD.N with a positive safe sequence");
  return { date: validateReleaseDate(match[1]), sequence: Number(match[2]) };
}

export function npmTagForVersion(version) {
  requireState(typeof version === "string", "Version must be a string");
  if (version.includes("-dev")) {
    parseDevVersion(version);
    return "dev";
  }
  if (/^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$/.test(version)) return "latest";
  const match = /^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)-(alpha|beta|rc)\.(0|[1-9]\d*)$/.exec(version);
  requireState(match, "Unsupported release version; refusing to fall through to latest");
  return match[4];
}

export function releaseBranch(version) {
  return npmTagForVersion(version) === "dev" ? DEV_BRANCH : "main";
}

export function planDevRelease(snapshot, { date, now = new Date() } = {}) {
  const selectedDate = releaseDate(now);
  requireState(!date || validateReleaseDate(date) === selectedDate, "Requested release date differs from Asia/Shanghai date");
  requireState(snapshot?.schema_version === 1 && snapshot.results?.read_only_queries === "passed", "Unverified observation");
  requireState(snapshot.timezone === "Asia/Shanghai", "Observation timezone mismatch");
  requireState(snapshot.observation_date?.replaceAll("-", "") === selectedDate, "Stale observation date");
  requireState(snapshot.checkout?.branch === DEV_BRANCH, `Dev planning requires ${DEV_BRANCH}`);
  requireState(/^[a-f0-9]{40}$/.test(snapshot.checkout?.commit), "Missing observed source commit");
  requireState(snapshot.remote?.name === "origin", "Missing verified origin observation");
  requireState(snapshot.registry?.url?.replace(/\/$/, "") === REGISTRY.replace(/\/$/, ""), "Registry mismatch");
  const localTags = snapshot.checkout.matching_local_dev_tags;
  const remoteTags = snapshot.remote.matching_dev_tags;
  requireState(Array.isArray(localTags) && Array.isArray(remoteTags), "Missing verified local/remote tags");
  const used = new Set();
  const consume = (version) => {
    requireState(typeof version === "string", "Ambiguous version observation");
    if (version.startsWith("0.7.0-dev")) {
      const parsed = parseDevVersion(version);
      if (parsed.date === selectedDate) used.add(parsed.sequence);
    }
  };
  for (const tag of [...localTags, ...remoteTags]) {
    requireState(typeof tag === "string" && tag.startsWith("v0.7.0-dev."), "Ambiguous tag observation");
    consume(tag.slice(1));
  }
  const latest = {};
  const devHistories = [];
  const devTags = [];
  for (const name of Object.values(PRODUCT_PACKAGES)) {
    const observed = snapshot.registry.packages?.[name];
    requireState(Array.isArray(observed?.versions) && observed.versions.length > 0, `Missing version history for ${name}`);
    requireState(typeof observed.dist_tags?.latest === "string", `Missing latest observation for ${name}`);
    requireState(observed.versions.includes(observed.dist_tags.latest), `Inconsistent latest for ${name}`);
    for (const version of observed.versions) consume(version);
    devHistories.push([...new Set(observed.versions.filter((version) => version.startsWith("0.7.0-dev")))].sort());
    devTags.push(observed.dist_tags.dev ?? null);
    if (observed.dist_tags.dev) {
      parseDevVersion(observed.dist_tags.dev);
      requireState(observed.versions.includes(observed.dist_tags.dev), `Inconsistent dev observation for ${name}`);
    }
    latest[name] = observed.dist_tags.latest;
  }
  requireState(JSON.stringify(devHistories[0]) === JSON.stringify(devHistories[1]), "Partial dev version history; manual inspection required");
  requireState(devTags[0] === devTags[1], "Inconsistent dev dist-tags; manual inspection required");
  let sequence = 1;
  while (used.has(sequence)) sequence += 1;
  const version = `0.7.0-dev.${selectedDate}.${sequence}`;
  return {
    schema_version: 1, version, tag: `v${version}`, npm_tag: "dev",
    branch: DEV_BRANCH, source_commit: snapshot.checkout.commit,
    date: selectedDate, timezone: "Asia/Shanghai", latest_before: latest,
    local_only: true, reserved: false, ready_for_release: false,
    remote_branch_present: typeof snapshot.remote[DEV_BRANCH] === "string",
  };
}

export function assertPublishedPackage(expected, actual, tag) {
  actual = npmObject(actual);
  requireState(actual?.name === expected.name && actual?.version === expected.version, "Registry package identity/version mismatch");
  requireState(actual.dist?.integrity === expected.integrity, `${expected.name} integrity differs`);
  requireState(actual["dist-tags"]?.[tag] === expected.version, `${expected.name} has an inconsistent ${tag} tag`);
}

export function publishPackagePair(packages, { lookup, readTags, publish, waitForPublished }) {
  requireState(packages.length === 2 && new Set(packages.map((pkg) => pkg.name)).size === 2, "Expected exact product package pair");
  for (const [key, name] of Object.entries(PRODUCT_PACKAGES)) {
    requireState(packages.some((pkg) => pkg.key === key && pkg.name === name), "Unexpected product package identity");
  }
  requireState(packages[0].version === packages[1].version, "Package versions must match");
  const tag = npmTagForVersion(packages[0].version);
  const latest = tag === "dev" ? packages.map((pkg) => {
    const tags = readTags(pkg.name);
    requireState(typeof tags?.latest === "string", "Missing latest baseline");
    return tags.latest;
  }) : null;
  const checkLatest = () => {
    if (latest) packages.forEach((pkg, index) => {
      requireState(readTags(pkg.name)?.latest === latest[index], `${pkg.name} latest changed; publication must stop`);
    });
  };
  let failure;
  const results = [];
  const verifyPublished = (pkg) => {
    const actual = waitForPublished
      ? waitForPublished(pkg, tag, (value) => assertPublishedPackage(pkg, value, tag))
      : lookup(pkg);
    assertPublishedPackage(pkg, actual, tag);
  };
  try {
    const existing = packages.map((pkg) => lookup(pkg));
    existing.forEach((actual, index) => {
      if (actual) assertPublishedPackage(packages[index], actual, tag);
    });
    for (const key of ["core", "cli"]) {
      checkLatest();
      const index = packages.findIndex((pkg) => pkg.key === key);
      const pkg = packages[index];
      if (!existing[index]) {
        publish(pkg, tag);
        checkLatest();
        verifyPublished(pkg);
      }
      results.push({ key, status: existing[index] ? "reused" : "published" });
    }
  } catch (error) {
    failure = error;
  } finally {
    if (latest) {
      try {
        checkLatest();
      } catch (error) {
        failure = new AggregateError([...(failure ? [failure] : []), error], "Latest protection failed; manual inspection required");
      }
    }
  }
  if (failure) throw failure;
  return { tag, results, latest_unchanged: latest ? true : null };
}

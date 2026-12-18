# Release process

This fork distributes the CLI and core under its own npm identities:

| Package | Role |
| --- | --- |
| `@huangyue12120/huangyue-trellis-plus` | CLI, retaining `trellis` and `tl` commands |
| `@huangyue12120/huangyue-trellis-plus-core` | Core APIs |

Both use `AGPL-3.0-only`, the same version, and the same npm dist-tag. Never
publish either upstream `@mindfoldhq/*` package from this fork.

The CLI retains its internal `@mindfoldhq/trellis-core` import name through a
workspace alias. The source dependency must be
`workspace:@huangyue12120/huangyue-trellis-plus-core@*`; the packed dependency
must be `npm:@huangyue12120/huangyue-trellis-plus-core@<exact-version>`.
This is a local compatibility key, not an upstream registry dependency.

## Preconditions

Official publication runs only through `.github/workflows/publish.yml`, on
`v<version>` tag pushes in the product repository. A GitHub Release event
does not trigger publication. The tag must match both package versions and
point to a commit on `main`.

Configure an `npm` GitHub environment and npm Trusted Publishers for both
package identities, referencing this repository, `publish.yml`, and the `npm`
environment. The publish job uses GitHub OIDC and npm >=11.5.1; it has no
long-lived npm token. A new package needs a first-publication bootstrap before
its Trusted Publisher can be configured. Plan that owner action before pushing
a publication tag: make verified corresponding source and build inputs public
first, publish the exact verified tarballs as the package owner (core before
CLI), and then configure both Trusted Publishers.

Do not publish from a source directory; the first-publication bootstrap is
the only exception to publication through CI. Never move an already published
version tag or overwrite its verified assets. Correct release defects with a
new version unless the failed version has never been published.

## Required checks

CI uses `ubuntu-24.04` for its minimum-version Python 3.9 compile check.
Before changing the runner image, check that `actions/setup-python` supplies
Python 3.9 for that image. Run `actionlint` on `ci.yml` and `publish.yml` when
editing either workflow.

The artifact job sets `RELEASE_DIRECTORY` to `$RUNNER_TEMP/release-artifacts`
via `$GITHUB_ENV` before preparing or reusing assets. Subsequent shell steps
read `$RELEASE_DIRECTORY`, and artifact upload reads `env.RELEASE_DIRECTORY`.
The job-level `env` key cannot resolve `runner.temp`.

```sh
pnpm install --frozen-lockfile
pnpm build
pnpm typecheck
pnpm lint
pnpm test
node packages/cli/scripts/release-preflight.js check-versions
node packages/cli/scripts/release-preflight.js verify-packed-cli
```

The normal CLI build copies `LICENSE`, `NOTICE`, and `SOURCE.md` into each
package and `README.md` into the CLI. Both tarballs must include the license
text and source access instructions.

For bundled assets, inspect the packed tarball and run `trellis init` in a
fresh temporary git repository using the built CLI. Confirm the installed
files, template hashes, and `trellis update --dry-run` behavior. An asset in
the source tree alone is not evidence of npm installation.

## Source and build-input delivery

The product excludes the upstream `marketplace` gitlink and its checkout.
Retain only the reviewed, pinned `docs-site` submodule. Archive the actual
tagged Git tree; do not introduce a special archive filter that hides a
retained dependency. All recursive gitlinks still require exact-pin evidence
in `scripts/release-submodule-licenses.json`; unknown pins must fail closed.
CI watches `.gitmodules` and `docs-site` for source-input changes.

Third-party spec/workflow templates require explicit CLI sources or an
existing saved spec registry. There is no implicit upstream Marketplace
fallback. User-selected external templates are not bundled build inputs;
new bundled third-party content requires a redistribution review.

`SOURCE.md` describes the public correspondence contract. Every official
release must attach:

1. The exact CLI and core `.tgz` files that will be published.
2. A complete source archive from the exact tagged commit, recursively
   including all initialized submodules at their pinned commits.
3. A build-input archive with the lockfile, all fetched development and
   production dependencies in an offline pnpm store, the pinned pnpm
   distribution, and toolchain metadata.
4. A release manifest and SHA-256 checksums for every asset.

`node scripts/release-artifacts.mjs prepare <directory>` requires a clean
tagged source checkout and fails on changed or missing source inputs.
The manifest records the exact source commit, upstream baseline, recursive
submodule commits, tool versions, lockfile digest, package identities,
archive digests, and npm SHA-512 integrity values.

### Pinned package-manager JSON compatibility

- **Scope / trigger:** `prepare` downloads the pinned pnpm distribution with
  `npm pack --ignore-scripts --json`; npm 12 changes the output shape.
- **Signature:** `pinnedManagerPack(output, version)` returns the single
  validated pack entry, without downloading or reading files itself.
- **Contract:** accept the legacy one-entry array or an object whose sole
  key is `pnpm`. Require `name: "pnpm"`, the exact recorded version,
  `filename: "pnpm-<version>.tgz"`, and a SHA-512 base64 integrity string.
- **Errors:** reject empty/multiple entries, wrong object keys, identities,
  versions, paths, or malformed integrity; `prepare` separately compares
  the declared integrity with the downloaded bytes.
- **Cases:** `[entry]` and `{ pnpm: entry }` are valid for the same entry;
  `{ other: entry }`, `[entry, entry]`, and traversal filenames are invalid.
- **Tests:** the release regression suite exercises both output shapes,
  malformed entries, and identity/version/path/integrity rejection.
- **Wrong vs correct:** do not assume `output[0]` exists or bypass checks
  when npm changes shape; normalize and validate before accessing the file.

The workflow builds and validates once, packs once, and publishes the source
and build-input assets on GitHub before npm publication. It then downloads
the publicly served assets and verifies them again. A separate job in the
`npm` environment receives the immutable Actions artifact, verifies all
digests and package identities, and publishes the same tarballs without
rebuilding or repacking.

A rerun reuses an existing complete GitHub Release and fails if its assets
are missing, corrupt, or point to another commit. An already published npm
version is skipped only if its integrity and dist-tag match the verified
artifact. A registry failure other than absence must stop publication.
The repository must be public, and the reused Release must be published
with the exact asset set and public download locations. Every source blob
and executable mode is checked against the recursive pinned Git tree.
An offline rebuild from the archived pnpm distribution and store must pass
before a new Release is created, and must pass again when reusing a Release.
Repack both packages from the offline build and compare the archived entry
paths, types, file bytes, modes, and link targets with the actual release
tarballs. A successful build or the presence of `dist/index.js` is not enough.

This establishes matching source and integrity, not a claim of bit-for-bit
reproducible builds. Supply the recorded Node.js version and architecture
when rebuilding with the offline store.

## Fork version history

The initial `0.1.1` fork baseline passed its release gates on 2026-12-18.
Both registry integrities match the formal release manifest and both packages
have Trusted Publishers for the product repository, `publish.yml`, and `npm`.
Core used the permitted owner bootstrap without provenance for that version;
CLI has OIDC provenance. The successful workflow rerun does not add provenance
to the already published core version. Completion evidence is retained locally
under `.trellis/tasks/12-14-v01-m1-exit/research/completion-2026-12-18.md`.
The existing npm `0.1.0` prototype remains untouched and is not a Trellis
installation that can be updated through upstream migration manifests.
Old upstream migration manifests remain in the source for inherited
compatibility; they do not establish that those versions were published by
this fork.
Product manifests live in `src/migrations/product-manifests/` and carry the
product CLI identity in `distribution`. The continuity gate requires a
product manifest for each published version from stable `0.1.1` onward.

Before a later release, maintain both package versions together and create
the fork's migration manifest deliberately. Check npm history against this
product identity. Keep all previously published fork manifests available.

Retained upstream release helpers can commit, tag, and push; invoking them
requires explicit authorization for those actions. They do not replace the
checks or source delivery requirements above.

## Submodules and staging

All pinned submodule commits must be reachable from their public remotes
before tagging. Record reviewed redistribution evidence for each recursive
pin in `scripts/release-submodule-licenses.json`. If a pin has no documented
permission, stop the release; do not skip its content in the source archive.
Push a changed submodule before updating its parent pointer.
Never blanket-stage `.trellis/` or unrelated workspace state during a release.
Keep development tasks, personal journals, runtime databases, and secrets out
of the product source and npm artifacts.

Upstream authorship, existing notices, and dependency licenses must remain
available. Adding an external skill or source file requires a separate
license and attribution review; listing a repository as a design reference
does not authorize copying it.

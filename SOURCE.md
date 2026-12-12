# Corresponding source and build inputs

The derivative distribution is released under `AGPL-3.0-only`; see `LICENSE`
and `NOTICE`. Its public source repository is
`https://github.com/huangyue12120/huangyue-trellis-plus`.

Every official `v<VERSION>` release must provide these assets on the matching
GitHub Release before either npm package is published:

- The CLI and core npm tarballs that are actually submitted to npm.
- `huangyue-trellis-plus-VERSION-source.tar.gz`, containing the complete
  tagged source tree, including each recursively pinned submodule, lockfile,
  templates, migration manifests, scripts, and workflow definitions.
- `huangyue-trellis-plus-VERSION-build-inputs.tar.gz`, containing a populated
  pnpm offline store for production and development dependencies and a copy
  of the exact pnpm distribution used by the build.
- `release-manifest.json`, recording the source commit, upstream baseline,
  submodule commits, package identities, tool versions, npm integrity values,
  and SHA-256 digests for each archive and tarball.
- `SHA256SUMS`, covering the manifest and the files it describes.

Find these assets under the repository's Releases page for the exact package
version; a moving branch or the automatic GitHub source zip is not the source
delivery mechanism. Source availability is part of the release gate.

Each recursively pinned submodule needs documented redistribution permission
for that exact revision in `scripts/release-submodule-licenses.json`. A public
upstream URL or the parent repository's license is not sufficient. If any pin
is unreviewed or its permission is unresolved, the release stops rather than
silently omitting source.

The upstream Marketplace submodule is excluded from this distribution.
Only the reviewed, pinned `docs-site` submodule is retained. No Marketplace
files are copied into a replacement directory. External templates are
user-selected inputs, accessed only through an explicitly supplied source
(or a previously saved spec registry); they are not bundled release inputs.
Any future bundled third-party content needs its own redistribution review.

To rebuild, extract the source and build-input archives, install the recorded
Node.js version and supplied pnpm distribution, and run from the source root:

```sh
pnpm install --offline --frozen-lockfile --ignore-scripts --store-dir ../build-inputs/pnpm-store
pnpm build
pnpm typecheck
pnpm test
```

Use the recorded Linux architecture for the supplied offline store. Other
platforms may require their own optional dependencies. The standard system
tools are Node.js, npm, Git, GNU tar, and Python 3.9+; exact build versions are recorded in the
manifest. Node.js and OS binaries are not duplicated in the build-input archive.
The archive includes the package-manager distribution and lockfile-resolved
dependency inputs used for this build.

`pnpm release:artifacts` runs only against a clean tagged source checkout.
`node scripts/release-artifacts.mjs verify <artifact-directory>` validates
archive digests, package identities, and the CLI's exact alias dependency.
It also verifies every source blob and executable mode against the exact Git
tree, including recursively pinned submodules, and checks the supplied
lockfile, package-manager integrity, and build-input metadata.
`node scripts/release-artifacts.mjs rebuild <artifact-directory>` verifies
the artifacts and performs a fresh offline install and build using the
supplied pnpm distribution and dependency store. It repacks both npm packages
and compares their entry paths, types, file bytes, modes, and link targets
with the tarballs intended for publication. It requires the recorded Node.js
version, platform, and architecture. Official publication runs this check
before making a new Release public, and repeats it when reusing one. The
publish job downloads and verifies these archives; it never rebuilds or
repacks them. After publishing it verifies npm's recorded `dist.integrity`
against the preverified tarballs.

This process establishes source correspondence and artifact integrity. It does
not claim bit-for-bit reproducible builds. Keep the release assets available
for as long as the matching binaries are offered. If an artifact or source
bundle is missing or inconsistent, stop publication and restore the verified
release assets before proceeding.

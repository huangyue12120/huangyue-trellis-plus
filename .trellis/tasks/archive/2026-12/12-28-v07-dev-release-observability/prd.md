# v0.7 dev Debug Release and Workflow Observability

## Goal

Prepare a personal-use npm development release for the `v0.7-dev` line.
The release must make the relevant AgentMemory workflow diagnosable from a
bounded, redacted trace, provide a deliberate switch back to normal logging,
and preserve enough local evidence to decide whether the candidate is safe to
publish. Archive, commit, push, tag, and npm publication remain separate
actions that require later explicit authorization.

## User Value

The user can update one local installation from npm instead of repeatedly
redeploying from the checkout, reproduce the full workflow with detailed
diagnostics when needed, and return to ordinary low-noise behavior after the
debugging session without shipping private memory or task data.

## Background and Confirmed Facts

- The sole development checkout is on `v0.7-dev`. Private journals, memory
  stores, research, backups, runtime databases, and local diagnostic artifacts
  stay local.
- The two fork package identities already define the supported distribution
  boundary:
  - `@huangyue12120/huangyue-trellis-plus-core`
  - `@huangyue12120/huangyue-trellis-plus`
- Both packages must continue to publish together with one exact shared
  version. The checkout currently contains `0.1.1`; the intended candidate
  version is a dated `0.7.0` prerelease and must be produced by the release
  workflow rather than assumed from the branch name.
- Existing release preflight and artifact tooling only assign dedicated npm
  dist-tags to `alpha`, `beta`, and `rc`; an unrecognized prerelease currently
  falls through to `latest`.
- The existing publish workflow requires the tag commit to be reachable from
  `origin/main`, which is not the correct gate for a `v0.7-dev` development
  tag.
- Release artifact checks already require synchronized package identities,
  source/archive correspondence, offline rebuild, tarball integrity, and
  OIDC-based npm publication. Those gates remain in force.
- Product migration manifest continuity currently requires the exact package
  version to be represented under
  `packages/cli/src/migrations/product-manifests/`; a dev candidate must add
  an exact reviewed manifest rather than bypassing this check.
- `.trellis/scripts/agent_memory/diagnostics.py` and `runtime.py` already
  provide bounded JSONL hook diagnostics, invocation IDs, hashed identities,
  phase timings, pending/failure streams, redaction-oriented metadata, and
  retention limits.
- The OpenCode template `debugLog` helper writes unconditionally to
  `/tmp/trellis-plugin-debug.log` and has high upstream fan-out. It is a
  shared compatibility surface; the fix must add a safe common boundary rather
  than blindly replacing call sites.
- GitNexus was rebuilt for this checkout. Pre-edit impact review identified
  low local impact for `publishPlan` and high fan-out for `debugLog`; an
  `UNKNOWN` result must be confirmed textually before edits.

## Requirements

### R1. Dev package release path

- Reuse the two existing fork package identities; do not create a third npm
  package.
- Use one canonical SemVer prerelease for both packages:
  `0.7.0-dev.YYYYMMDD.N`, where `YYYYMMDD` is the explicit release date and
  `N` is the positive sequence for that date.
- Create the matching Git tag `v0.7.0-dev.YYYYMMDD.N` and publish only under
  npm dist-tag `dev`; the candidate must never move `latest`.
- Permit the dev release only from the configured `v0.7-dev` release ref and
  require the tag, source commit, package versions, manifests, and artifacts
  to agree exactly.
- Make planning and publication idempotent per package. An existing version
  may be reused only when the registry metadata and artifact digests match;
  any mismatch, ambiguous registry result, or partial pair must fail closed.
- Keep dev installation explicitly opt-in by exact version or `@dev`; no
  normal update path may resolve it implicitly.

### R2. Workflow-wide debug observability

- Add a structured debug mode with an explicit enable/disable boundary and a
  correlation ID propagated through the candidate run.
- Record bounded, redacted events for task lifecycle, hooks, skills, tool and
  agent calls, context compaction, memory capture, indexing/semantic
  organization, checkpoint/resume, recovery, and release/evidence commands.
- Each event must identify scope by safe hashes, ordering, start/end status,
  duration or timeout, attempt/retry, reason code, and evidence references.
- Distinguish `passed`, `failed`, `skipped`, `not_triggered`, `not_delivered`,
  and `unknown`. Host events that cannot be observed must remain explicit
  gaps, not inferred successes.
- Keep normal mode quiet and preserve existing error visibility. Debug mode
  must not log prompts, tokens, credentials, raw memory bodies, or private
  task contents.

### R3. Debug-to-normal rollback

- Provide a documented, deterministic switch to enable detailed diagnostics
  and a separate switch to disable them.
- A package upgrade or downgrade must not silently enable verbose logging,
  change the selected store, or inherit stale pending diagnostics.
- Define retention, redaction, deletion, and storage-location rules for local
  traces; no trace or memory database may enter an npm tarball or public
  release asset.
- Verify both upgrade and downgrade paths, including a normal-mode regression
  after debug data is removed or retained under policy.

### R4. Full workflow evidence

- Run the candidate in an isolated temporary project using a reproducible
  workflow modeled on the recent M3-C validation style.
- Preserve locally: package versions, source commit, tag/ref, environment
  summary, commands, debug-mode state, fixtures, hook and skill inputs,
  tool/agent events, compaction and memory events, failures, interventions,
  cleanup, and final outcome.
- Register each scenario as `passed`, `failed`, or `unknown`, with a
  manifest entry, evidence path/digest, and limitation statement.
- Verify that the packed packages contain the intended runtime/templates and
  that install, update, disable, downgrade, and rollback behavior matches the
  design.

### R5. Final release gate

- Before archive, commit, push, tag, or publication, review candidate
  evidence, unresolved risks, package contents, manifest continuity, registry
  state, and the rollback path.
- Publication must use the existing verified artifact and OIDC gates; local
  tests, npm login, or a successful pack are not publication evidence.
- Archive, commit, push, tag, and npm publish each require a later explicit
  approval after implementation and validation.

## Out of Scope

- Claiming complete M3-C, P1, P2, H1, or all-host automatic memory support.
- Enabling live host hooks or adding host support solely to make the candidate
  appear complete.
- Publishing a stable `latest` release or changing the product roadmap.
- Moving private memory, journals, research, backups, secrets, or old Git
  history into public source, npm tarballs, release notes, or GitHub assets.
- Broad logging refactors unrelated to the registered workflow and release
  path.

## Key Decisions

- **Package identity:** reuse the existing fork CLI/core pair and keep their
  exact version synchronized.
- **Version:** `0.7.0-dev.YYYYMMDD.N`; the dot prerelease form is intentional
  because npm can otherwise treat a literal `+date` build suffix as the same
  public version and because the channel must not fall through to `latest`.
- **Tag and channel:** Git tag `v0.7.0-dev.YYYYMMDD.N`, npm dist-tag `dev`.
- **Release ref:** the configured `v0.7-dev` line, with an explicit dev
  workflow rule instead of the stable `origin/main` ancestry rule.
- **Evidence boundary:** local, hashed, redacted, scenario-based traces are
  authoritative for this candidate; unavailable host events remain unknown.
- **Authorization boundary:** planning approval permits implementation only;
  release side effects require a separate later approval.

## Risks and Deferred Items

- npm Trusted Publishing permissions and the exact registry state must be
  checked during release validation, but no publication is performed by this
  planning phase.
- Existing host adapters and OpenCode hooks may have events outside the
  observable boundary. The trace must expose those gaps instead of masking
  them.
- A dated dev version requires an exact product migration manifest and a
  clean package bump. If either cannot be produced without weakening the
  continuity or privacy gates, the candidate is rejected rather than
  published.

## Acceptance Criteria

- [x] `design.md` states the two-package identity, exact dev version/tag/
      dist-tag convention, allowed ref, manifest rule, idempotence behavior,
      and rollback path.
- [x] Both packages build and pass release preflight at one exact dev version;
      registry/tag checks demonstrate that `latest` is unchanged.
- [x] Debug mode has explicit enable/disable controls, correlation and
      event schemas, redaction and retention rules, and a normal-mode
      regression path.
- [x] The isolated candidate run records every registered workflow scenario,
      including observed gaps, with no unsupported host claim.
- [x] Candidate tarballs, source archives, release manifests, and checksums
      contain no private task, journal, memory-store, secret, or unrelated
      workspace data.
- [x] `implement.md` documents focused tests, full validation, evidence
      capture, rollback checks, and the final graph-change review.
- [x] No archive, commit, push, tag, or npm publication occurs before a later
      explicit authorization.

## Open Questions

None block planning. Implementation may reject the candidate if repository,
registry, OIDC, manifest, or host-observability evidence fails a fail-closed
gate.

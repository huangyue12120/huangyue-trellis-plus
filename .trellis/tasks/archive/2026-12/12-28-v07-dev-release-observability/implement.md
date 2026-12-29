# Implementation Plan

## Phase 0: Re-establish the task safely

1. Run `task.py start` only after the latest planning summary is explicitly
   approved.
2. Bind the current session to this task and record the existing dirty
   workspace without cleaning unrelated files.
3. Read the CLI/core release, logging, filesystem-safety, memory-contract,
   hook-runtime, and unit-test specs before touching product code.
4. Re-run GitNexus impact for each touched symbol and record HIGH/CRITICAL or
   `UNKNOWN` findings in the task evidence.

## Phase 1: Implement the dev release path

1. Add a tested dev version parser/planner with the exact
   `0.7.0-dev.YYYYMMDD.N` grammar, explicit date handling, sequence lookup,
   and fail-closed ambiguity checks.
2. Extend `release-preflight.js` and `release-artifacts.mjs` so `-dev.` maps
   only to npm dist-tag `dev`, while stable/alpha/beta/rc behavior is
   unchanged.
3. Extend the release orchestrator with a dev-only ref rule and synchronized
   package bump; keep archive, tag, push, and publish as separate commands or
   explicit gates.
4. Update the publish workflow to accept only the dev tag/ref contract,
   preserve source/artifact and OIDC checks, and avoid the `origin/main`
   ancestry requirement for this channel only.
5. Add or generate the exact reviewed product migration manifest required by
   the continuity checker. Do not add a wildcard or silent bypass.
6. Add focused tests for version/tag/dist-tag/ref mismatches, partial registry
   publication, `latest` protection, exact two-package correspondence, and
   idempotent reuse.

## Phase 2: Implement workflow-wide traceability

1. Define the shared redacted JSONL event schema, run/correlation propagation,
   stable status vocabulary, reason codes, retention limits, and local store
   path.
2. Extend AgentMemory diagnostics/runtime to reference a run ID and emit the
   full hook/checkpoint/recovery phase sequence without duplicating raw event
   bodies.
3. Put the opt-in boundary around the OpenCode `debugLog` helper and
   synchronize `.opencode` with
   `packages/cli/src/templates/opencode`; preserve all existing call sites and
   error visibility.
4. Add workflow boundary events for task/skill/tool/agent/compaction/memory/
   organization/checkpoint/resume/recovery operations where the repository
   owns the boundary. Emit explicit unknown/not-delivered records for host
   boundaries that remain unavailable.
5. Add deterministic enable, disable, cleanup, retention, redaction, upgrade,
   downgrade, and normal-mode fallback behavior.
6. Add unit and integration tests that prove redaction, correlation ordering,
   missing-terminal unknowns, retention, disabled-mode silence, template
   parity, and upgrade/downgrade compatibility.

## Phase 3: Build the isolated candidate harness

1. Create a temporary project and install packed CLI/core tarballs without
   touching the checkout's private store or task files.
2. Run the registered workflow scenarios in a fixed order, including success,
   failure, timeout, skipped/not-triggered, compaction, memory, resume, and
   rollback paths.
3. Capture the local run manifest, event references/digests, scenario status,
   package file lists, source/archive checksums, environment summary, and
   limitations.
4. Assert that synthetic fixtures, observed local behavior, unavailable host
   events, and unknown gaps are labeled separately.
5. Run the candidate install/update/disable/downgrade smoke path and verify
   that normal mode does not inherit verbose logging.

## Phase 4: Release validation (no publication)

Run the narrow checks first, then the full gates:

```bash
node --test packages/cli/test/scripts/release-preflight*.test.mjs
node --test scripts/release-artifacts.test.mjs
pnpm build
pnpm typecheck
pnpm lint
pnpm test
node packages/cli/scripts/check-manifest-continuity.js
node scripts/release-artifacts.mjs prepare <isolated-artifact-dir>
node scripts/release-artifacts.mjs rebuild <isolated-artifact-dir>
node scripts/release-artifacts.mjs verify <isolated-artifact-dir>
node .gitnexus/run.cjs detect-changes --scope all --repo .
```

The exact targeted test paths may be adjusted to the repository's final test
files. Any failed, skipped, unavailable, or truncated check must be recorded
in the candidate evidence rather than converted to a pass.

## Phase 5: Final review and authorization boundary

1. Review `git diff --name-only`, candidate evidence, package tarball file
   lists, source/archive manifests, registry observations, and rollback
   receipts.
2. Confirm no `.trellis` private data, journals, memory stores, secrets, or
   unrelated workspace artifacts are in the release outputs.
3. Re-run GitNexus change detection and inspect all risk findings before any
   commit.
4. Present the implementation and validation result to the user.
5. Ask separately for authorization to archive tasks, commit, push, create the
   dev tag, and publish to npm. Do not perform any of those actions without
   that later explicit approval.

## Expected touched files

- `packages/cli/scripts/release-preflight.js`
- `packages/cli/scripts/release.js`
- `packages/cli/scripts/check-manifest-continuity.js`
- `scripts/release-artifacts.mjs`
- `.github/workflows/publish.yml`
- `packages/cli/src/migrations/product-manifests/<exact-dev-version>.json`
- `.trellis/scripts/agent_memory/diagnostics.py`
- `.trellis/scripts/agent_memory/runtime.py`
- a shared workflow-trace helper and its focused tests
- `.opencode/lib/trellis-context.js`
- `packages/cli/src/templates/opencode/lib/trellis-context.js`
- matching release, diagnostics, template, and candidate-harness tests

No unrelated dirty files are to be reformatted, deleted, or staged.

## Rollback points

- Before version bump: discard only the isolated release-plan changes.
- After package bump/manifest creation: restore the exact prior manifests and
  rerun continuity checks; do not mutate a published manifest.
- After artifact creation: delete only the isolated temporary artifact
  directory; retain its digest in local evidence if the run is useful.
- After local candidate install: uninstall/reinstall the prior exact package
  pair and run normal-mode smoke tests.
- After any remote side effect: stop and request explicit review; never
  unpublish or rewrite `latest` automatically.

## Validation record (2026-12-29, Asia/Shanghai)

- Release scripts: 32 focused tests passed. `pnpm build`, `pnpm typecheck`,
  package-specific lint, and product manifest continuity passed. The core
  suite passed 399 tests and skipped one. The proposed-scope CLI regression
  passed 98 files/2,190 tests; the full CLI suite retains one failing,
  untracked v0.9 frozen-candidate test, which is not part of this delivery.
- Isolated evidence:
  `/tmp/agentmemory-dev-candidate-run-20261229-final-2/evidence` passed the
  independent bundle validator (7 files, 38 scenarios, 33 passed, 5 unknown
  live-host boundaries, `body_free`). Synthetic stimuli do not prove host
  event delivery, actual compaction, trust, or real agent dispatch. Debug
  disable and trace deletion preserved the durable memory ledger; the
  published `0.1.1` pair was reinstalled and normal mode exercised.
- The two candidate tarballs contain 232 core files and 897 CLI files; the
  exact product manifest and bundled trace helpers are present, but private
  tasks, journals, `.npmrc`, memory stores, and traces are absent. SHA-256:
  core `2850a09674d0fb623f761c34ed177f3304955be1c5f558a678845006cbbed907`,
  CLI `92bea43613e6707755e937a309aa6425e3a64005b763c5452f3112b0c9e13fd1`.
- A first offline consumer run lacked `chalk` in its temporary pnpm cache;
  prewarming only that consumer online and repeating the trial in a fresh
  isolated directory passed offline. The published `0.1.1` tarball integrity
  matched registry metadata. No checkout dependency or lockfile was changed.
- An outside-sandbox GitNexus full change scan before final staging found
  24 files, 33 symbols, 15 affected flows, HIGH risk; the final staged scan
  found 41 paths, 356 symbols, 20 affected flows, and **CRITICAL** risk. The
  warning remains disclosed rather than waived. The clean tagged source,
  complete source/build-input archives, offline rebuild, GitHub prerelease,
  and OIDC recovery publication were subsequently verified. Workflow
  `52443810970` published the exact pair `0.7.0-dev.20261229.1`; both `latest`
  tags stayed at `0.1.1`, and registry SHA-512 integrities matched the
  verified artifacts. No local `npm publish` was used. Five live-host
  scenarios remain `unknown`, and the unrelated untracked v0.9 full-suite
  failure is not represented as green.

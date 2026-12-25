# v0.3 Acceptance Completion Implementation Plan

## Entry Gate

- [x] Finish the static coverage inventory and converge `prd.md`, `design.md`, and this plan.
- [x] Curate real spec/research entries in `implement.jsonl` and `check.jsonl`; validate their paths (nine entries each, no missing files, December 25, 2026).
- [x] Present the final planning summary and obtain subsequent explicit implementation approval.
- [x] Only then run `python3 .trellis/scripts/task.py start .trellis/tasks/12-25-v03-acceptance-completion`.

The task is active and in progress. On December 25, 2026, the user additionally authorized the safety repairs and complete controlled-process/evidence retry described in `research/security-repair-2026-12-25/`. Earlier failed runs remain unchanged under `research/ac56-retry-2026-12-25/`. The subsequent independent review reproduced IND-01–IND-04 and reopened acceptance; retained passing scenarios do not waive these current blockers. Current local L1/L2 results, exact assertion IDs and limitations are recorded in `research/acceptance-2026-12-25.md`. Historical ordering gates are not retroactively checked solely because registered tests pass. The parent remains in progress and M3-C remains paused.

## Reopened Independent Blockers · December 25, 2026

- [x] Reproduce IND-01–IND-04 unchanged against both runtimes and retain their pre-fix events, receipts, recovery gaps and exits in a new evidence directory.
- [x] Run exact-symbol impact before repairs; reject ordinary observation dependency chains and invalid/stale/failed review references without successful appends.
- [x] Check durable resume receipts before first-execution state prerequisites, preserving conflicting-retry rejection; add an actual fresh-process identical-retry regression.
- [x] Synchronize runtime twins, register all four regressions, and rerun focused and full quality checks.
- [x] Rerun real controlled-process interruption/restart and seal fresh raw E1/E2/handoff evidence without replacing older failed observations.
- [x] Obtain renewed independent specification and requirement review before restoring affected acceptance checkmarks.

## 1. Freeze the Baseline

- [ ] Preserve the pre-existing dirty working tree, including untracked executor/test files. Save status, targeted diffs, and pre-child file identities in a local evidence directory without staging or committing.
- [ ] Read the coverage inventory and applicable spec files from both manifests. Do not duplicate already direct assertions merely to increase test counts.
- [ ] Recheck graph freshness, then run impact on the exact functions to be modified. The existing LOW class-level result is not a substitute for per-function checks; UNKNOWN needs confirming inspection, HIGH/CRITICAL needs a warning before edits.
- [ ] Run current engineering, v0.2, CLI, and twin-synchronization checks to establish this worktree's baseline. Record actual exits and pre-existing failures separately.

## 2. Reproduce Safety Gaps

- [ ] Extend the engineering fixture with independently failing regressions for any confirmed state-recording bypass, unbound approval, unmet dependency, unfinished verification, changed authoritative input, or legitimate takeover recovery failure.
- [ ] Build the synchronized independent-process claim test before selecting a locking repair. Establish a real race or mark the hypothesis unconfirmed.
- [ ] Assert rejected requests do not append success or alter the authoritative task, and duplicate requests preserve receipts/counts.
- [ ] For each failure, retain the pre-fix command, observed result, expected invariant, and evidence reference. If behavior is already correct, keep only the necessary missing assertion.

## 3. Apply Minimal Runtime Repairs

- [ ] Repair reproduced failures in `executor.py` first. Preserve provenance and current Trellis authority rather than reconstructing approval from continuation.
- [ ] Add task-scoped engineering reconstruction or atomic conditional persistence only if the reproducer requires it; do not relax v0.2 exact-scope behavior.
- [ ] Before touching `contracts.py`, `adapters.py`, `__main__.py`, or `store.py`, repeat impact and explain why the executor boundary is insufficient. Significant protocol or storage expansion returns to planning.
- [ ] Patch each changed Python module and its template twin together. Do not edit generated `dist/` files or historical backups.
- [ ] Rerun the reproducer and neighboring v0.2 tests after each repair; preserve failing runs.

## 4. Deliver E1/E2 Evidence

- [x] Add `packages/cli/test/scripts/agent-memory-e2e.py` with deterministic disposable-repository fixtures and optional `--evidence-dir`.
- [x] Exercise real initial expense-CLI persistence/add/list behavior, task dependencies/parallelism, source-labelled synthetic approvals, interrupted verification, and a new-session `继续` takeover.
- [x] Add all three E1 recovery variants and the ambiguous-current-task control. Independently check the first permitted action and absence of foreign or unauthorized state.
- [x] Run E2 in the same project using existing conventions and tests. Check the requested output, lightweight artifacts, synthetic turn count, and no product interview or complex decomposition.
- [x] Export inspectable evidence before deleting temporary workspaces. Include both specification review and requirement acceptance, local delivery, remaining work, and the controlled-execution limitations.

## 5. Deliver Handoff/Fault Evidence

- [x] Add `packages/cli/test/scripts/agent-memory-handoff.py`, reusing existing fixture patterns instead of a production worker framework.
- [x] Use real Git worktrees and independent workers with barriers, bounded waits, explicit delivery schedules, and process-tree cleanup.
- [x] Cover interleaving, reversed takeover order, simultaneous claims, out-of-order prerequisites, duplicate approval/complete/delivery, interrupted verification, and restart consumption.
- [x] Repeat deterministic contention schedules, compare durable receipts and effective states, and independently assert isolation and exactly one valid claimant.
- [x] Register the existing engineering fixture, faults `validated-snapshot` mode, and both new fixtures in `agent-memory.integration.test.ts` against source and template runtimes. Assert subprocess exits and meaningful diagnostics rather than source strings.

## 6. Validate and Review

Run focused checks first, then broader checks. Commands below are for this Linux/POSIX checkout; do not infer other-platform support. The `agent-memory-e2e.py`, `agent-memory-handoff.py` and `agent-memory-security.py` entry points are now implemented and registered against both runtimes.

### Current focused checks

```sh
PYTHONPATH=.trellis/scripts python3 packages/cli/test/scripts/agent-memory-engineering.py
PYTHONPATH=.trellis/scripts python3 packages/cli/test/scripts/agent-memory-recovery-matrix.py
PYTHONPATH=.trellis/scripts python3 packages/cli/test/scripts/agent-memory-faults.py durability
PYTHONPATH=.trellis/scripts python3 packages/cli/test/scripts/agent-memory-faults.py ambiguity
PYTHONPATH=.trellis/scripts python3 packages/cli/test/scripts/agent-memory-faults.py validated-snapshot
pnpm --dir packages/cli exec vitest run test/scripts/agent-memory.integration.test.ts test/commands/agent-memory.integration.test.ts
pnpm --dir packages/cli exec vitest run test/regression.test.ts -t 'regression: .trellis/scripts stays byte-identical'
diff -rq .trellis/scripts/agent_memory packages/cli/src/templates/trellis/scripts/agent_memory -x __pycache__
```

The existing regression recursively compares every Python file and already covers `agent_memory/`. Reuse it rather than duplicating parity coverage; the targeted directory diff helps attribute any failure without treating an incomplete seven-module list as the sole synchronization check.

### New fixture checks after implementation

```sh
PYTHONPATH=.trellis/scripts python3 packages/cli/test/scripts/agent-memory-e2e.py
PYTHONPATH=.trellis/scripts python3 packages/cli/test/scripts/agent-memory-handoff.py
PYTHONPATH=packages/cli/src/templates/trellis/scripts python3 packages/cli/test/scripts/agent-memory-engineering.py
PYTHONPATH=packages/cli/src/templates/trellis/scripts python3 packages/cli/test/scripts/agent-memory-e2e.py
PYTHONPATH=packages/cli/src/templates/trellis/scripts python3 packages/cli/test/scripts/agent-memory-handoff.py
```

Rerun the new harnesses with a unique `--evidence-dir` per runtime/run for the retained local bundle. Do not overwrite a previous failed bundle.

### Quality and compatibility checks

```sh
python3 -m compileall -q .trellis/scripts/agent_memory packages/cli/src/templates/trellis/scripts/agent_memory
pnpm --dir packages/cli exec basedpyright ../../.trellis/scripts/agent_memory/contracts.py ../../.trellis/scripts/agent_memory/executor.py src/templates/trellis/scripts/agent_memory/contracts.py src/templates/trellis/scripts/agent_memory/executor.py
pnpm lint
pnpm typecheck
pnpm test
pnpm --filter ./packages/cli format:check
pnpm --filter ./packages/cli lint:py
pnpm build
```

Include any other repaired Python modules in the type-check scope. Run existing diagnostic/session-end/semantic-oracle fixtures through the focused integration entry point. Verify the `engineering-*` CLI through actual subprocesses, including invalid authorization, cross-scope input, interruption/restart, and duplicate delivery; a Python API-only test does not cover its parser/exit behavior. `pnpm build` cleans and rebuilds generated CLI `dist/`; preserve any pre-existing generated changes first and never treat this local build as publication authorization.

Do not expand into installation, network registry checks, publishing, real host probes, or global trust changes. Missing dependencies or sandbox restrictions are `blocked`, not successful tests. Record unrelated baseline failures; an unresolved relevant failure still blocks the affected parent AC.

- [x] Review engineering/spec compliance separately from parent requirement coverage, with evidence anchors for both.
- [x] Run GitNexus change analysis for the final local review and record its limitations. No commit is authorized; any later commit additionally requires a complete, non-truncated change analysis.
- [x] Confirm no foreign work was reverted, private artifacts were staged, or unsupported capability was claimed.

## 7. Close Out Only What Passed

- [x] Write `research/acceptance-2026-12-25.md` if execution occurs that day; otherwise use the actual local execution date.
- [x] Map every row below to exact assertion IDs, commands, exits, evidence locations, current result, and limitations. Separate `passed`, `failed`, `blocked`, and `unknown`.
- [x] Update parent acceptance and root roadmap only when justified; do not replace the first-slice historical record or close the project goal.
- [x] Keep the task open if a mandatory safety/acceptance check is unresolved. Report remaining work without promoting local fixtures to host support.
- [x] Stop before commit/push/archive actions requiring separate user authorization.

| Child criterion | Parent criteria | Required evidence |
| --- | --- | --- |
| AC1 | AC1–AC2 | Six categories, actual next action, all progression/authorization/dependency/changed-input negatives, and unchanged-success-count assertions. |
| AC2 | AC3–AC4 | E1 main delivery, all three variants, new session/run, source references, real workspace/test evidence, and no false approval or cross-task recovery. |
| AC3 | AC5 | Same-project E2 CLI output, targeted verification, lightweight artifacts, turn count, separate review/acceptance, and local delivery. |
| AC4 | AC6 | Two tasks/worktrees/executors, reversed takeover, synchronized contention, replay/duplicates, interruption/restart, and isolation. |
| AC5 | AC7 | Both runtimes, v0.2 regression, real CLI paths, Python twins/compilation/types, lint/typecheck, and clearly classified broad-suite outcomes. |
| AC6 | AC8 | Complete assertion-to-requirement matrix, raw evidence references, separate reviews, risks/limits, and justified acceptance decision. |

## Rollback and Return-to-Planning Gates

Use targeted reverse hunks or the captured pre-child content only for edits made by this child. Never `git reset`, `git clean`, restore whole pre-existing files, rewrite event history, or remove foreign artifacts.

Return to planning if the repair requires a new backend/protocol, broad storage refactor, real host capability, release changes, or any wider product scope. Re-present materially changed artifacts for approval before continuing.

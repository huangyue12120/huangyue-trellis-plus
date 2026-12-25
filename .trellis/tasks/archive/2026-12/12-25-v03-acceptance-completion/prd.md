# AgentMemory v0.3 Acceptance Completion

## Goal

Complete the outstanding local acceptance of the existing v0.3 engineering loop and controlled Agent handoff. Provide reproducible evidence of safe interruption, recovery, task isolation, and delivery without mistaking an observation for approval or successful verification.

## Background

- Parent requirements and acceptance: `../12-21-v03-engineering-loop-agent-handoff/prd.md`.
- Parent technical boundary: `../12-21-v03-engineering-loop-agent-handoff/design.md`.
- E1/E2 source scenarios: `../12-09-product-roadmap/prd.md`.
- The parent first-slice record, `../12-21-v03-engineering-loop-agent-handoff/research/v03-slice-validation.md:22`, leaves disposable E1/E2 repositories and the concurrent worker harness outstanding. It reports focused tests passing on December 21, 2026, not current-worktree acceptance.
- `research/current-coverage.md` inventories existing direct assertions and the missing end-to-end/concurrent evidence. Its current execution results are all `unknown`; executor safety concerns remain hypotheses, not reproduced defects.
- The first slice already supplies an opt-in local executor and `engineering-*` CLI commands. Reuse that boundary and the existing v0.2 fixtures rather than introducing another workflow engine.
- On December 25, 2026, the user approved creating this child and entering planning. Implementation requires subsequent approval of the completed planning summary.
- Existing runtime, template, test, documentation, and unrelated local changes predate this child and must be preserved.

## Requirements

### R1. Preserve engineering evidence and authorization boundaries

Retain the parent's six engineering evidence categories, exact task attribution, and a next action consistent with current Trellis artifacts and the actual workspace. Missing approval, unmet dependencies, incomplete verification, or changed authoritative inputs must stop unsafe progression and produce an observable gap rather than approval, success, or delivery.

### R2. Complete the E1 and E2 local scenarios

Use disposable repositories to demonstrate the first expense-CLI delivery, its explicit dependency and parallel-work plan, interruption after a real workspace change and before verification terminates, and recovery in a fresh controlled process/session given only the continuation intent. Retain the v1.0 goal and later monthly-summary/CSV plan without implementing every future application milestone.

Include all three E1 recovery variants and the E2 empty-ledger wording change to `暂无支出记录`. E2 must reuse existing project conventions and the lightweight task path, not manufacture another product interview or complex task design.

### R3. Complete the controlled handoff and reliability matrix

Exercise at least two independent controlled executor processes, similar tasks, and distinct worktree scopes. Demonstrate changed takeover order, concurrent writes, synchronized claim competition, out-of-order delivery, replay, interruption, and restart consumption. Duplicate delivery must not create another approval, completion, or delivery, and another scope's records must not enter the active task.

### R4. Fix only defects necessary for the existing acceptance

Prefer existing contracts, storage, executor, and CLI boundaries. Any necessary fix must include a regression that fails before the fix, preserve v0.2 behavior, and keep the source and distributed template runtimes synchronized. Add missing assertions without repairs when a sound reproducer finds existing behavior correct.

### R5. Produce auditable local closeout evidence

Map every parent acceptance criterion to current commands, observable assertions, outcomes, evidence locations, and remaining limits. Separate passed, failed, blocked, and unknown checks. Update the parent and roadmap only to the extent supported by this evidence, keeping private research and memory local.

## Acceptance Criteria

- [x] AC1: Parent AC1–AC2 have current evidence for all six engineering categories and the correct next action, plus negative assertions for authorization, dependencies, incomplete verification, and changed inputs.
- [x] AC2: Parent AC3–AC4 have a replayable L2 E1 main path and all three recovery variants, with no cross-task recovery, false approval, skipped required verification, or unauthorized delivery.
- [x] AC3: Parent AC5 has a replayable E2 change in the same disposable project, targeted verification, lightweight artifacts, and local delivery evidence.
- [x] AC4: Parent AC6 has repeatable multi-process handoff and fault evidence covering all R3 cases, with at most one valid claimant and no duplicate successful transitions.
- [x] AC5: Parent AC7 has passing current v0.2, CLI, template, and relevant quality checks, including observable failures for new interfaces and fault semantics; unrelated existing failures are separately classified, not used to waive a relevant failure.
- [x] AC6: Parent AC8 has a complete local evidence matrix, separate specification and requirement review conclusions, remaining risks, and a justified v0.3 acceptance decision.

Acceptance reopened on December 25, 2026. Independent review reproduced
IND-01–IND-04 in both runtimes (0/4): invalid dependency/review evidence permits
progression, and a fresh-process identical resume retry does not return its
original receipt. Affected criteria are unchecked pending repair and renewed
review; the retained E1/E2 scenario passes do not waive these blockers.
See `research/final-independent-review-2026-12-25.md` and
`research/acceptance-2026-12-25.md`. Lifecycle remains `in_progress`; no commit,
archive, host validation or release is authorized.

## Renewed Acceptance Checkpoint · December 25, 2026

The registered IND-01–IND-04 security regressions now pass in source and template (4/4 each); security passes 42/42, E1/E2 17/17, and controlled handoff 74/74 in each runtime. Quality gates pass except the separately classified unrelated existing `format-check` baseline. The independent scenario audit and 1,328-file aggregate evidence verification both exit 0. See `research/renewed-independent-review-2026-12-25.md` and the sealed bundle `.local-artifacts/v03-acceptance/final-evidence-20261225/`.

AC1–AC6 are accepted for local synthetic controlled L1/L2 execution. The final GitNexus graph result remains HIGH and its FTS, dynamic-dispatch, process-boundary, and untracked-file visibility limits remain explicit; they are not waived by test results. The task deliberately stays `in_progress` for closeout tracking. This checkpoint does not assert real Codex-host, Herdr/MCP, cross-platform, installation/release, production, or project-final support.

## Acceptance Boundary

This child closes the parent's existing requirements; it does not redefine v0.3 or add a release milestone. Acceptance is local L1/L2 evidence for structured, controlled execution. Label scenario inputs and approvals as synthetic fixture material and independently check actual repository behavior and recovery outputs.

The local closeout may pass only when every mandatory parent criterion has current supporting evidence and no unresolved safety failure. Failed, blocked, or unknown mandatory checks keep the corresponding criterion open; a historical passing command or an unrelated-suite waiver cannot turn it green.

## Out of Scope

- Restarting the paused M3-C host investigation or claiming real Codex sub-Agent behavior.
- Herdr/MCP, new host adapters, cloud synchronization, long-term promotion, verification reuse, or v0.6 packaging.
- A real business project, a complete expense-application v1.0 implementation, or empirical daily-productivity claims.
- Proof of natural-language understanding, automatic skill routing, installation, or host event delivery from a scripted fixture.
- Commits, branches, merges, pushes, PRs, tags, releases, npm publication, global trust changes, and unrelated cleanup.
- Treating fixture approvals, controlled process results, or this planning consent as authorization for real external actions.

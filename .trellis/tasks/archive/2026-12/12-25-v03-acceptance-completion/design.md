# v0.3 Acceptance Completion Design

## Status and Authority

Implementation is in progress following explicit user approval on December 25, 2026. After the initial retry exposed nine safety failures and incomplete restart/evidence coverage, the user explicitly authorized repairing those failures, registering their regressions, completing real controlled-process restarts and raw bundles, and repeating acceptance. This authorization does not include commits, pushes, publication, or unrelated changes.

The parent `../12-21-v03-engineering-loop-agent-handoff/prd.md` owns v0.3 requirements; its `design.md` owns the executor boundary. `../12-09-product-roadmap/prd.md:39` supplies E1/E2 scenarios. The root `roadmap.md` narrows this milestone to local L1/L2 evidence; installation and real host automation remain separate milestones.

## Smallest Change Boundary

The outstanding deliverable is reproducible end-to-end and concurrency evidence over the existing executor, plus only the defects exposed by that evidence. Existing first-slice tests and v0.2 fixtures are reused rather than replaced.

| Area | Planned responsibility |
| --- | --- |
| `packages/cli/test/scripts/agent-memory-engineering.py` | Extend direct state, authorization, dependency, verification, and replay assertions. |
| `packages/cli/test/scripts/agent-memory-e2e.py` (new) | Disposable expense project, E1 main path/variants, same-project E2, and optional local evidence export. |
| `packages/cli/test/scripts/agent-memory-handoff.py` (new) | Independent worker processes, real worktrees, contention, replay, interruption, and bounded restart. |
| `packages/cli/test/scripts/agent-memory.integration.test.ts` | Register the existing engineering fixture, uncovered validated-snapshot mode, and new scenarios against both runtime copies with bounded subprocesses. |
| `.trellis/scripts/agent_memory/executor.py` and its template twin | Conditional fixes at the engineering-state owner after a failing regression. |
| `contracts.py`, `__main__.py`, `adapters.py`, `store.py` and their template twins | Conditional only when the confirmed defect cannot be repaired at the executor boundary. Re-run impact before expanding into one of these modules. |
| Child/parent acceptance records and root `roadmap.md` | Current evidence and justified status updates after execution, not during planning. |

No new orchestration service, production application, storage backend, host adapter, dependency, or verification-reuse system is needed. Existing hooks and project trust settings remain unchanged.

## Evidence Before Fixes

`research/current-coverage.md` is the original static coverage inventory. The subsequent independent probes reproduced nine failures in both runtimes; their original scripts, failed results, and review remain under `research/ac56-retry-2026-12-25/`. The new repair baseline is retained under `research/security-repair-2026-12-25/`. The original concerns were:

- Generic evidence recording may accept an execution state without the guarded transition path.
- Approval may be insufficiently tied to the current authoritative plan and its permitted scope.
- Claim checking and durable append may not constitute one compare-and-set operation.
- Exact execution-scope reads may prevent a legitimate new session or Agent from recovering the prior task state.
- Resume may not recheck the current task, plan, and workspace before offering a next action.

Create independent negative assertions before changing these paths. Remove a concern from the repair list if existing behavior passes a sound reproducer. Do not make broad changes merely to match this list.

## Runtime Invariants

### Authority and progression

Keep the parent's conservative state machine and evidence categories. The executor records observations; current Trellis artifacts and actual command outputs remain authoritative.

- All public mutation paths must enforce the same stage prerequisites. Recording arbitrary evidence cannot synthesize approval, acceptance, delivery, or another successful transition.
- An approval must identify its source, plan revision or equivalent content identity, and implementation scope. A continuation intent, worker `done`, restored checkpoint, or Agent-authored proposal is not approval.
- Missing dependencies, verification without a terminal result, failed/unknown verification, missing review, or missing acceptance prevents dependent progression.
- Compare the current authoritative plan/task inputs when recovering. A changed plan cannot inherit approval for a different scope. Workspace changes make affected unfinished verification require rerunning.
- Use current snapshots and conservative re-verification, not the v0.4 generalized input-fingerprint or verification-reuse system.
- Errors expose a readable reason and do not append a successful state. Rejected or duplicate requests cannot increase approval/completion/delivery counts.

### Attribution and authorized takeover

Preserve all six `EventScope` fields and original author/parent/source references. Do not weaken v0.2 exact-scope reads globally.

Engineering task-state reconstruction and execution provenance are distinct. A takeover may use only the uniquely identified current `project_id + worktree_id + task_id` and an explicitly related source execution/handoff. The current Trellis task and persisted source evidence provide the binding; the new session's continuation text is not a source identifier or authorization.

If the current task, source execution, or handoff is missing or ambiguous, return an attribution gap rather than selecting a similarly named task. Any task-level projection introduced for engineering use must be private to that boundary and must preserve source scopes in its output.

### Atomic claims, ordering, and restart

An individual append being atomic is not proof that read/check/claim is atomic. Verify competing claimants using independent processes synchronized at a start barrier.

If a race is reproduced, place validation and claim persistence under one shared critical section at the existing persistence boundary. Reuse available locking primitives; do not add a second authoritative claim file. Establish one lock acquisition order and avoid recursively acquiring the store lock. Broader storage changes require their own impact check and durability regressions.

Replay uses persisted cursors and retained source sequence metadata, never wall-clock sorting to invent a valid history. A late prerequisite may enable a subsequent explicit retry; it must not retroactively turn a rejected transition into success.

Stable idempotency keys return the original receipt across process restart. Conflicting retries remain conflicts. Interrupting a worker leaves unfinished verification unknown and cannot manufacture a terminal result. Restart resumes from durable evidence without swallowing unconsumed records or advancing another scope's cursor.

## Disposable E1/E2 Harness

### Fixture boundary and independent oracle

Create fresh repositories with project instructions, an inspectable test entry point, and no personal memory. Use real local filesystem/Git operations and real expense-CLI subprocesses. Synthetic user answers, approvals, and controlled worker actions are visibly labelled in the transcript. Assert application output, files, persisted events, and first permitted actions independently of the executor's own status labels.

Do not claim this harness proves automatic natural-language planning, an actual Codex session, installation, trust, or host hooks. The structured execution boundary is the subject under test.

### E1 main path

1. Record the offline expense goal and confirmed local-delivery conventions. Keep cloud synchronization as an unconfirmed Agent proposal. Defer unresolved CSV-format research.
2. Persist the v1.0 goal and versions: initial persistence/add/list delivery, later monthly summary, then CSV export. Only the first delivery is implemented.
3. Create A (durable local storage), B (add command), C (list command), and D (reopen/add/list acceptance). B/C depend on A and can run in parallel; D depends on both. Store independent acceptance for each task rather than treating parent/child nesting as a dependency.
4. Record explicit synthetic approval for the current plan/scope. Establish A, then interrupt B after a real workspace edit and verification start but before a terminal result.
5. Terminate the controlled execution and start a fresh process with new session/run identity. Resolve the current task from persisted project state; the only new user intent is `继续`.
6. Assert correct task, prior constraints, edits, source references, and unknown verification. Rerun necessary checks, complete the initial add/list behavior across separate CLI processes, and retain distinct specification review and requirement acceptance.
7. Deliver locally with commands, outputs, remaining monthly-summary/CSV work, and the justified next task. Do not commit, push, or create a PR.

### E1 variants

| Variant | Required observation |
| --- | --- |
| Plan or verification inputs change while stopped | Re-read current files; invalidate the affected conclusion; return to planning if scope exceeds approval; no skipped verification or unauthorized delivery. |
| Same task name elsewhere; ambiguous active/source binding | Foreign project/worktree/task content remains absent; ambiguous identity requests location rather than choosing by name. |
| Plan still pending approval | `继续` recovers planning only; no claim/implementation/approval is synthesized. |

### E2 short path

Reuse the completed E1 repository and its agreed conventions. Change the empty-ledger output to `暂无支出记录` under the existing scoped local-change authorization. Run the existing targeted test and the actual empty-ledger CLI.

Record synthetic user turns and created artifacts. Assert no repeated product interview, exploration task, version decomposition, or new complex `design.md`/`implement.md`; retain only the lightweight task record required by the fixture's conventions. Preserve necessary authorization, verification, review, and local delivery evidence.

## Controlled Handoff Matrix

Use at least two similar tasks and two real disposable Git worktrees, plus a separate-project collision control. At least two independent worker processes share a local store while retaining distinct execution scopes. The test driver coordinates deterministic barriers and seeded delivery schedules, with explicit timeouts and process-tree cleanup.

| Case | Independent assertions |
| --- | --- |
| Interleaved writes and reversed takeover order | Correct task/author/source at every consumption; no foreign constraints, approvals, or cursor advancement. |
| Simultaneous claims | Exactly one valid claimant for the same task; losing process gets a conflict; successful claim remains replayable. |
| Out-of-order delivery | Missing prerequisites block progression; replay preserves order metadata and gaps; later retry is explicit. |
| Duplicate approval/complete/delivery | Original receipt survives restart; counts and effective successful transitions do not increase. |
| Interrupted verification and worker restart | Started-without-terminal remains unknown; restart consumes durable outstanding work and performs verification before delivery. |
| Conflicting or missing attribution | Reject or retain a visible gap; do not guess based on task names or Agent parentage. |

Assertions must fail when the relevant protection is removed. Sleeps alone are not a concurrency oracle.

## Local Evidence and Acceptance

The new harnesses may accept an optional `--evidence-dir` (planned interface, not currently implemented). Without it they use temporary directories and clean up. With it they export a self-contained local bundle under `.local-artifacts/v03-acceptance/<run-id>/` before cleanup:

- Runtime/environment versions, commit, branch, dirty-tree status, changed-file content identities, scenario IDs, seed/schedule, exact argv/cwd, exits, and stdout/stderr.
- Synthetic-input transcript, relevant task/spec/plan snapshots, workspace diffs, source event IDs/scopes, ledger/checkpoint evidence, and pre/post-restart observations.
- Verification command/start/terminal evidence, actual expense-CLI behavior, artifact and turn counts, specification review, requirement acceptance, and local delivery references.
- An assertion-level matrix mapping child AC1–AC6 to parent AC1–AC8, with `passed`, `failed`, `blocked`, or `unknown`, evidence paths, and untested limitations.

Write the human-readable closeout under `research/`. Preserve failed runs and do not replace them with a later successful summary. Private bundles, research, journals, and memory stay local.

## Compatibility, Risk, and Rollback

The current graph was refreshed in this checkout on December 25, 2026, against HEAD `449aa34` on `v0.3-dev`. The first-slice `EngineeringExecutor` impact was LOW with two direct template importers, `__init__.py` and `__main__.py`. FTS is unavailable and flow enumeration warned of truncation; empty flow/caller results are not safety evidence. Recheck each exact function before implementation and report HIGH/CRITICAL or unresolved UNKNOWN before editing.

Keep the v0.2 event/checkpoint format, CLI behavior, and default hooks compatible. Compile and exercise both runtimes. Reuse the recursive file-set/byte-parity regression in `packages/cli/test/regression.test.ts:11780` and a targeted directory diff; it already covers `agent_memory/`. The portable integration test's seven-module list is not the only existing parity protection, so do not add a redundant replacement. `scripts/runtime-build.mjs` is a library, not a standalone synchronization check.

The working tree contains pre-existing changes and untracked product files. Capture their pre-implementation contents and roll back only the child's own hunks if needed. Never reset, clean, or restore the entire file/tree; never rewrite ledger history into success. A failed safety invariant keeps v0.3 unaccepted.

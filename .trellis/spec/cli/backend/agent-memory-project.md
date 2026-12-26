# Project Memory and Governance

## Scope

`agent_memory/` provides explicit local APIs and CLI commands for reviewed
project memory, intent calibration, correction evidence and managed retention.
The event ledger is authoritative; these views are rebuildable evidence, not
new PRD/design authority or an execution-permission database. Apply this
contract to both runtime trees. Python 3.9 and the standard library remain the
minimum supported implementation environment.

Do not infer host support from these interfaces or fixtures. No operation
changes Trellis task status, AGENTS, global configuration, Git commits,
publication, or real-host hooks. No disclosure operation sends network data.

## Interfaces

### Project Memory

`ProjectMemory(adapter, *, worktree_root=None, disclosure_policy=None)` binds
the existing `CodexTrellisAdapter` and its six-field scope. Mutators return JSON
objects and take an explicit keyword-only `idempotency_key`.

| Method | Required input | Result |
| --- | --- | --- |
| `create_candidate(data, *, idempotency_key)` | `candidate_id`, `topic`, `applicability`, `source_event_ids`, `document_refs`, `dsh` | Current candidate identity, generated revision, digest and event reference |
| `review(data, *, idempotency_key)` | Exact identity, `action`, `human_event_id`; exact `replacement` for supersession | Durable review event and source references |
| `set_note_status(data, *, idempotency_key)` | Exact identity and note `status` | Independent lifecycle evidence |
| `mark_conflict(data, *, idempotency_key)` | At least two exact `candidates`, `reason` | Sourced unresolved conflict |
| `resolve_conflict(data, *, idempotency_key)` | Exact `candidates`, exact `selected`, `human_event_id` | Adjudication, not automatic promotion |
| `get(candidate_id)` | Current candidate ID | Current candidate, independent states, sources and gaps |
| `retrieve(*, topic=None, conditions=None)` | Optional topic and literal applicable conditions | `approved`, origin-task `suggestions`, `excluded`, `gaps` |
| `render_candidate(candidate_id)` | Current candidate ID | DSH-shaped Markdown |

An exact identity contains `candidate_id`, positive integer `revision`, and
canonical SHA-256 `digest`. Reusing a candidate ID creates a new revision,
never an in-place rewrite. A retry with the same key and identical request
returns its original result; a conflicting key reuse fails without mutation.

`document_refs` contains worktree-relative `path` and exact lowercase SHA-256
`digest`. Missing roots, changed documents and unsafe/missing paths are gaps,
not approval. Applicability includes project, optional worktree/task
restrictions, literal conditions and exceptions.

The DSH payload contains:

- `title` beginning with `Agent Note:`, `problem` and `decision`.
- Real `alternatives` with `option` and `rejection_reason`, or an explicit
  `no_alternatives_reason`; do not invent choices to fill the format.
- `benefits`, `costs`, `verification`, `implementation_evidence` and `gaps`.
- External source and supersession/conflict links on the candidate.

The format is an original adaptation of write-notes-like-deepseek, not copied
upstream code or a claim of completed redistribution-license review.

### Deliberation

`DeliberationLedger(adapter, worktree_root=None)` records source-grounded
R7/R9 evidence in the existing ledger:

```python
record(operation, data, idempotency_key) -> MemoryEvent
intent_view(*, scope=None, max_items=None, include_source=True) -> dict
correction_view(*, scope=None, max_items=None, include_source=True) -> dict
render_intent(view=None, *, max_chars=6000) -> str
render_correction(view=None, *, max_chars=6000) -> str
```

The selected view must match the adapter's exact six-field scope. A view
includes source references, a cursor, explicit gaps, and independent states.
Rendering obeys the requested budget while preserving identity, authority
limits and current unknowns; it is not full-history injection.

The opt-in CLI uses the existing `--store` and exact six-field `--scope` JSON
options. `deliberation-record --operation OP --input FILE --key KEY` records
one operation; `intent-view` and `correction-view` provide the current scoped
projections with optional `--max-items` and `--omit-source`; `intent-render`
and `correction-render` return budgeted text with optional `--max-chars`.
These commands do not alter existing capture, recovery or engineering flows.

Intent requests distinguish user wording, agent interpretation, exact proposal
revision/digest, current formal documents, confirmation, withdrawal and
replacement. Short assent resolves only one current, unique, scope-specific
request. Agent-supplied object selection cannot resolve an ambiguous answer.
Ancestor/fork evidence can establish provenance, never inherited approval.

Corrections retain independent original instances, error class, counterexample,
impact, applicability, improvement layer/cost, exceptions and recurrence.
Repeated summaries or new caller-chosen IDs for one original are not new
instances. Review, independently authorized implementation task, counterexample
and normal-example verification, and project promotion are separate axes.
Prefer structural/type/check/test improvements before prose-only rules, but
do not silently implement any proposed improvement.

### Disclosure and Retention

`disclosure_preview(data, *, idempotency_key)` binds exact bounded fragments,
purpose, destination and source scope to a preview digest. Fragment selectors
contain `event_id`, a JSON `pointer`, and codepoint `start`/`end` offsets.
Each fragment is nonempty and at most 8,192 characters; the combined preview
is at most 32,768 characters.

`authorize_disclosure(data, *, idempotency_key)` requires the exact current
preview and attributable human evidence. A separately supplied enabled policy,
allowed purpose/destination and unexpired authorization are all necessary.
`disclosure_audit()` rechecks those conditions and records no implicit send.
Default configuration is disabled/local-only. A preview is never permission.

Existing governance preview/execution/restore APIs retain their exact reviewed
token protocol. New events declare `source_event_ids` and/or
`depends_on_event_ids` at their payload boundary so transitive dependent closure
can include candidates, intent, corrections, previews and disclosure audits.

Retention reports raw events, summaries, checkpoints, indexes, recovery tails,
diagnostics and managed backups. A stale purge preview fails closed. Managed
physical cleanup must invalidate derived views and retain content-free audit
and tombstones. Managed restore reapplies tombstones and cannot revive purged
raw content or derived copies. Logical hiding is not physical erasure;
unmanaged exports, source documents, external backups and filesystem snapshots
remain explicit limits.

## Authority and Independent States

Project approval/rejection/change requests/revocation/supersession bind the
current exact candidate and the original attributable human evidence.
An actor/reviewer string alone cannot establish human authority. Original
Codex review evidence must carry confirmed scope binding, native event
provenance, original coverage and `UserPromptSubmit` user text. The original
review document binds the action, identity, originating candidate scope and
reviewer under `project_memory_review`; disclosure uses `disclosure_review`.

Note lifecycle (`proposed`, `implemented`, `rejected`, `archived`), promotion
review, engineering/verification state and Trellis task state are independent.
`implemented` requires implementation evidence. An edit invalidates prior
approval and exact-version conflict adjudication. Conflict resolution does not
approve the selected candidate; unresolved competitors remain visible.

Only approved, current, applicable records enter default cross-task retrieval.
Ordinary continuation, assistant suggestions, permission allows, task archive,
worker completion and Herdr completion never approve memory. Source loss,
document drift, ambiguous assent and partial source resolution cannot become
confirmation or permission.

## Validation and Error Matrix

| Condition | Required behavior |
| --- | --- |
| Missing/malformed identity, DSH fields, source selectors or operation | Explicit error; no ledger mutation |
| Same key with different request | Explicit conflict; no duplicate or rewrite |
| Candidate or review revision/digest changed | Reject old review; require fresh exact review |
| User actor string, agent/worker observation, ordinary continuation | No approval or confirmation |
| Wrong-task/ancestor approval, missing fork source, ambiguous assent | Unconfirmed with readable reason |
| Deleted/incomplete source or changed formal document | Exclude approval/applicability and expose gaps |
| Unresolved conflict or edited adjudicated object | Require current explicit adjudication |
| Disabled policy, changed fragment, wrong purpose/destination, expiry | Disclosure authorization invalid; no send |
| Stale purge plan or unsafe managed inventory | Reject destructive operation |
| Backup predates completed purge | Restore without reviving purged content |
| Organizer failure, offline backlog or interrupted replay | Preserve durable capture and visible lag |

## Good / Base / Bad Cases

- **Good:** one exact candidate is reviewed with current original human
  evidence, remains a proposed/unimplemented decision, and is retrieved in a
  second allowed task with the applicable conditions.
- **Base:** an offline candidate remains an origin-task suggestion; replay
  reconstructs the same sourced view without advancing engineering/task state.
- **Bad:** an assistant marks a note implemented, cites a past “continue”,
  reuses an old approval after an edit, or restores a purged source to make
  project memory visible. Each must fail or remain explicitly unconfirmed.

## Required Tests

`test/scripts/agent-memory-project.py` and its Vitest wrapper exercise both
runtime copies through disposable projects and real CLI subprocesses:

- DSH alternatives/explicit-none examples and independent lifecycle axes.
- Exact review, negative authority cases, edits, conflicts, revoke/replace and
  approved-only cross-task retrieval.
- Offline capture, failed organization, replay, reopen and visible gaps.
- Disabled/authorized disclosure, changed selectors/purpose/destination and
  network-denial guards.
- Referenced-source deletion, managed dependent copies and backup restore.
- Unique versus ambiguous assent, changed goals, stale documents, missing fork
  provenance and distorted summaries.
- Correction recurrence, exact review, independent implementation permission,
  and counterexample plus normal-example verification.
- Cleanup-safe retained raw outputs, command records and content manifests.

Run the focused fixture under the actual Python 3.9 interpreter as well as the
test wrapper. Existing v0.2-v0.4 regressions, whole-tree byte parity, Python
lint, CLI lint/typecheck/build and the complete suite remain required.

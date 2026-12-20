# v0.2 runtime implementation status

As of December 20, 2026, the task-memory and recovery implementation has passed
the recorded local L1/L2 acceptance checks. This is a development milestone;
the package versions remain unchanged and this work does not publish an npm
release.

## Delivered behavior

- Durable capture receipts distinguish newly persisted and duplicate evidence.
  Hook deadlines may defer derived work, with explicit lag rather than a false
  completion claim.
- Task binding requires an exact session identity. Bind-only operation does
  not activate implementation, and explicitly unbound activation keeps the
  memory assignment gap visible.
- Semantic replay and recovery distinguish the selected source from the
  destination and keep persisted and semantic progress separate. Recovery
  retains evidence references, unknown verification and authority limits.
- Budgeted recovery reserves sourced summaries for critical categories before
  optional detail. Crowded history cannot silently displace every recent
  blocker or next step; shortened or omitted evidence remains incomplete.
- Diagnostics, collection governance and runtime build identity expose local
  operation without treating fixture results as host capability verification.
- Partial task archival records an explicit incomplete-delivery outcome and
  preserves the parent task's status.

## Verification

The recorded local checks cover semantic expectations, fault injection,
recovery and compaction fixtures, deadline behavior, diagnostics, task binding,
CLI lifecycle behavior, source/template parity, Python type checking, CLI
lint/type checking and build. The final recovery follow-up passed 21 Vitest
tests and both source/template semantic oracles.

The local performance matrix passed its retained final runs. A previous
highest-concurrency repeat exceeded the p95 target; the later passing runs
have limited margin and do not establish a universal performance guarantee.

## Deferred host acceptance

M3-C/AC11 is deferred and has no passing acceptance verdict. It is archived
with an explicit incomplete-delivery exception. The overall product task
remains in progress.

Remaining host evidence includes controlled disable/re-enable, timeout/reopen,
repeated compaction, concurrency, useful semantic continuation and deferred
maintenance catch-up. Bounded diagnostic retention prevents retrospective
attribution of some older missing invocations. Identical envelopes without a
stable native occurrence ID can produce duplicate receipts; this limitation
does not establish the cause of an invocation whose evidence has expired.

The previously installed diagnostic candidate predates the final recovery
budget repair. It has not been replaced or host-retested by this closeout.

# Planning Output And Decomposition

This reference adapts Matt Pocock's `to-spec`, `to-tickets`, `research`, `prototype`, and `wayfinder` methods to Trellis. Trellis task artifacts and approval gates remain authoritative.

## Choose The Smallest Useful Output

- Use a **specification draft** when the outcome, scope, constraints, and acceptance can be stated without more evidence. Put requirements in `prd.md`, technical boundaries in `design.md`, and ordered work plus validation in `implement.md`.
- Use a **task split** when the approved work has independent vertical slices or explicit blocking dependencies. Propose Trellis child tasks and dependency evidence; do not create remote Issues or tracker labels automatically.
- Use **research** when a factual or compatibility gap can be answered from authoritative sources. Persist the evidence under the task's `research/` directory and link the conclusion to the decision it unblocks.
- Use a **prototype** only when running a small, disposable experiment can distinguish design options. Preserve the question, setup, result, and limitations; do not treat prototype code as production implementation.
- Use a **wayfinder-style decision map** only when several unresolved decisions span sessions or tasks. Keep each decision connected to its evidence and return to the ordinary Trellis specification route once the map is no longer needed.

## From Clarification To Evidence

When reframing or sharpening is useful, preserve the original request,
proposed interpretation, source, exact user decision, and remaining gaps in
the normal task artifacts. A reframed scope is a proposal until the user
decides; material changes to an approved plan return to final review.

For each affected acceptance criterion, plan the user path, existing harness
check, observable artifact, and relevant cleanup/final rerun. Mark generated
checks as drafts until executed. Keep missing coverage, stale inputs,
interruption, absent artifacts, and failed controls visible. Do not invent a
new verification ledger or make optional costly experiments a universal gate.

## Boundaries

- Do not split a simple, well-scoped change merely to imitate a ticketing workflow.
- A proposed specification or child task is not implementation approval.
- An external tracker is an optional projection that requires separate authorization; it is never the source of Trellis task truth.
- If a dependency, capability, or authorization is missing, record the gap and stop at the earliest safe boundary.

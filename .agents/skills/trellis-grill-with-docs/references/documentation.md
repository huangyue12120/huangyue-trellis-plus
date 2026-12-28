# Documentation And Domain Modeling

This reference adapts Matt Pocock's `domain-modeling` method. It does not create a second documentation system.

## When To Model

Create a glossary entry or ADR candidate only when at least one of these is true:

- two terms are being used inconsistently;
- the boundary between two concepts changes the acceptance result;
- a choice is costly to reverse or will affect several tasks;
- an alternative must remain visible for future review.

For consequential technical design choices, also name the module boundary and the public seam that callers or tests should depend on. Compare at least two plausible boundary choices when the decision affects several tasks or is expensive to reverse; keep the chosen contract small and put the rationale in `design.md` rather than creating a parallel design note.

For ordinary clarification, keep the answer in the task's short-term memory and the appropriate Trellis planning artifact.

## Where It Goes

- Requirements, scope, acceptance, and user constraints go to `prd.md`.
- Technical boundaries, data flow, compatibility, and tradeoffs go to `design.md`.
- Ordered execution, validation, rollback, and review gates go to `implement.md`.
- Terminology and durable architectural choices go to an existing project glossary or ADR location, or remain as a candidate until the project convention is confirmed.

Do not create a parallel wiki, scratch authority, or external tracker entry. Link the decision to its source question, answer, evidence, and approval state.

## Status Language

Use explicit status words such as `proposed`, `confirmed`, `implemented`, `rejected`, or `unresolved`. A proposed decision is not an implemented fact. A user's confirmation of scope does not prove that the implementation or its verification is complete.

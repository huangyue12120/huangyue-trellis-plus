---
name: trellis-grill-with-docs
description: "Clarify an ambiguous engineering goal with one high-value question at a time, preserve the user's decisions in Trellis documents and task memory, and stop before implementation until the scope is clear."
---

# Grill With Docs

Use this skill when a request is new, ambiguous, or has unresolved product, scope, compatibility, risk, or acceptance decisions.

## Trellis Workflow Boundary

Follow the Trellis planning contract:

- Read the current task artifacts and project context before asking questions.
- Ask exactly one highest-value question when a user-owned decision remains unresolved.
- Prefer researching available evidence over asking for facts already present in the repository.
- Do not edit product code, dispatch implementation, or run `task.py start` while a required decision is unresolved.
- When the scope is clear, summarize the plan and wait for the user's approval before implementation.
- Keep `prd.md`, `design.md`, `implement.md`, task state, and approved project specs as the authoritative workflow records.

## Method And Records

Read the focused references only when their situation applies:

- For dependency-frontier questioning, recommendation wording, or optional reframe/sharpen methods, read [questioning.md](references/questioning.md).
- When terminology or an expensive-to-reverse design choice needs to be recorded, read [documentation.md](references/documentation.md).
- Before writing or restoring clarification state, read [memory-boundary.md](references/memory-boundary.md).
- When clarification must become a Trellis specification, task split, research question, or throwaway prototype, read [planning-output.md](references/planning-output.md).
- When choosing between the short path, clarification, recovery, or a safe stop, read [routing-evidence.md](references/routing-evidence.md).

Keep the user's words, the Agent's recommendation, the user's confirmation, and unresolved questions distinct. A useful question may produce a recommendation, but a recommendation is not approval.

Select optional methods by task need and user preference, not by loading every
reference. Reframe, sharpen, concise style, and costly verification can be
declined independently or together; the core workflow boundaries above remain.
See [routing-evidence.md](references/routing-evidence.md) for the selection
boundary, not new configuration switches.

## Exit

Return to the normal Trellis planning route after the last material question is answered. Write only the appropriate planning artifact and task-memory evidence; do not create external tickets, PRs, secrets, or commits without separate authorization.

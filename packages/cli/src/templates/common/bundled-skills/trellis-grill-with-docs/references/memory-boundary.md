# Task Memory Boundary

This reference connects clarification to the existing local Agent Memory contract. It defines what may be recorded; it does not introduce a new storage format.

## Record Separately

Keep these record types distinct:

| Type | Meaning | May become a decision? |
| --- | --- | --- |
| `question` | A clarification the task still needs | No |
| `answer` | The user's response or repository evidence | Only with an explicit user confirmation when a decision is required |
| `recommendation` | An Agent-proposed option and rationale | No |
| `confirmation` | The user's explicit acceptance of scope or a choice | Yes, within the stated scope |
| `unresolved` | A deferred, unknown, or conflicting point | No |
| `artifact` | A reference to PRD/design/ADR text written from the discussion | No; the artifact's status controls |

Each record keeps the existing project/worktree/task/session/Agent scope and a source reference. Preserve the original wording where it matters for review.

## Bounded Existing Views

Use only an already configured store and a verified current six-field binding.
If assistance is disabled, configuration is absent, a read fails, or binding
does not match, report bounded fallback to the current user request and task
documents. Do not create a store, search another scope, or invent a source.

Reuse the existing `agent_memory` CLI and schema. Global `--store` and `--scope`
precede the subcommand. `intent-view` and `correction-view` support `--max-items`
and `--omit-source`; `intent-render` and `correction-render` support
`--max-chars`. Use a task-appropriate budget and the current worktree for
document checks, not unrestricted history injection. Missing or omitted source
text remains a gap when authority depends on it.

An intent view distinguishes original wording, Agent interpretation, the
proposal's exact revision/digest, current documents, confirmation, withdrawal,
replacement, and stale or unresolved evidence. A new summary, ancestor/fork
provenance, or confirmation of another target does not supply approval here.

Correction views preserve independent original instances and counterexamples.
Several summaries or new caller-chosen IDs for one original are not new
recurrences. Propose the exact target and owner, inspect overlapping rules,
and prefer structural or executable prevention where it addresses the cause.
Candidate review, permission to implement, verification, and project promotion
remain independent; use the project's Trellis `update-spec` workflow for the
reviewed edit path.
These are views of the existing ledger, not a new record format or rule engine.

## Promotion Rules

- Do not treat raw task text, tool output, an Agent recommendation, or an old memory entry as a confirmed decision.
- Do not turn a recommendation into confirmation because the user said “continue”.
- Do not promote a clarification record to project long-term memory automatically. Long-term promotion remains a reviewed candidate with an approval reference.
- Keep unresolved items visible in the recovery view until answered, explicitly deferred, or superseded with a traceable replacement.

## Recovery

On resume, show the current task scope, unanswered questions, latest confirmations, recommendations awaiting review, and document/verification gaps. Recovery restores context; it does not grant new implementation, external-write, commit, or publication authorization.

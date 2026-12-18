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

## Promotion Rules

- Do not treat raw task text, tool output, an Agent recommendation, or an old memory entry as a confirmed decision.
- Do not turn a recommendation into confirmation because the user said “continue”.
- Do not promote a clarification record to project long-term memory automatically. Long-term promotion remains a reviewed candidate with an approval reference.
- Keep unresolved items visible in the recovery view until answered, explicitly deferred, or superseded with a traceable replacement.

## Recovery

On resume, show the current task scope, unanswered questions, latest confirmations, recommendations awaiting review, and document/verification gaps. Recovery restores context; it does not grant new implementation, external-write, commit, or publication authorization.

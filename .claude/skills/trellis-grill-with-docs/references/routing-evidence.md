# Route Evidence

Use this reference to choose the smallest Trellis route and to leave an auditable reason for the choice. The route is a planning decision; it does not grant implementation or external-write authorization.

## Four Reviewable Fixtures

| Fixture | Trigger | Required route | Evidence to leave | Stop condition |
| --- | --- | --- | --- | --- |
| Simple task | One small, well-scoped change; acceptance and affected seam are already clear | Use the ordinary Trellis short path; do not create an artificial spec, child task, or dependency graph | Current task scope, affected files/seam, and focused validation in the task artifacts | Stop if scope expands, a user decision becomes unresolved, or a dependency is discovered |
| Complex clarification | Product, scope, compatibility, risk, terminology, or acceptance choice remains unresolved | `trellis-brainstorm` → `trellis-grill-with-docs`; ask one dependency-frontier question per turn | Question, user answer, Agent recommendation, confirmation, and unresolved items kept distinct; confirmed scope goes to `prd.md`/`design.md` | Do not edit product code or start implementation while a material choice is unresolved |
| Resume/recovery | Work continues after a session gap, task switch, interruption, or partial implementation | Restore the active Trellis task and show the recovery view before continuing | Current scope, latest confirmations, recommendations awaiting review, unanswered questions, partial work, and verification gaps | Resume restores context only; it does not create approval for implementation, commit, PR, push, or publication |
| Missing authorization/dependency | The requested action lacks explicit approval, a required dependency, a capability, or a recovery contract | Record the missing item in the task/research artifact and stop at the earliest safe boundary | Missing item, evidence checked, blocked slice, and the smallest next decision or prerequisite | Never infer approval from “continue”, a recommendation, parent/child position, old memory, or a passing test |

## Route Selection Notes

- Keep the route proportional to risk and independently verifiable deliverables.
- A dependency graph is useful only when dependencies are explicit and acyclic; parent/child task structure does not imply execution order.
- A route record is not a second workflow state. Trellis task status, planning artifacts, approvals, and verification remain authoritative.
- When a route changes, record why and preserve the earlier unresolved or blocked evidence instead of silently rewriting it.

## Optional Method Selection

Select methods on demand from the task's actual gaps and the user's stated
preferences. Record a relevant choice in the normal task artifacts when it
affects the plan; this is not a new configuration API or a second workflow.

| Optional method | Use when | When declined |
| --- | --- | --- |
| Reframe | Solution anchoring hides the actual user outcome | Keep the user's framing and clarify only essential unresolved intent |
| Sharpen | An understood goal still lacks observable acceptance | Use the user's existing acceptance wording; ask only for a blocking ambiguity |
| Concise style | The user prefers a shorter presentation | Use the requested level of detail; style never changes authority |
| Costly verification or ablation | Task risk and budget justify extra experiments | Keep minimum relevant verification and disclose the skipped work |

The user may decline each method independently or all optional methods
together. Do not load every reference, install external dependencies, or
force a particular tool to compensate. Essential clarification, explicit
implementation approval, privacy boundaries, and minimum relevant verification
remain even when all optional methods are off.

Concise style must preserve material risks, unknowns, evidence state, required
decisions, and approval limits. A short answer may link to the owning artifact;
it must not hide a blocker or imply unverified success. Static routing fixtures
show available paths, not that a host or assistant obeyed a preference.

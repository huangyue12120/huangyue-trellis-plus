---
name: trellis-improve-codebase-architecture
description: "Perform a read-only architecture health check when explicitly requested, then turn evidence-backed improvement candidates into ordinary Trellis planning work."
---

# Improve Codebase Architecture

Use this skill only when the user explicitly asks for an architecture review, codebase improvement, boundary assessment, or design-health check. It is a discovery and planning aid, not an authorization to refactor.

## Trellis Boundary

- Read the active task artifacts and applicable specs first.
- Keep the current Trellis task and its approval gates authoritative.
- Do not modify product code, create a task, or dispatch implementation from this skill.
- Preserve the distinction between evidence, inference, recommendation, risk, and user decision.

## Review Method

Inspect the smallest useful surface using available repository tools and direct source reads. Assess module boundaries, dependency direction, coupling, duplication, change hotspots, public seams, and whether a deeper module or narrower interface would reduce complexity. Prefer concrete call paths and tests over broad aesthetic judgments.

Write a concise report under the active task's `research/` directory. Include:

1. scope and evidence sources;
2. observed architecture facts;
3. hypotheses and confidence;
4. candidate improvements with alternatives, costs, and risks;
5. explicit non-goals and unanswered questions.

For each accepted candidate, return to `trellis-grill-with-docs` for unresolved decisions, then record the approved scope in `prd.md`, `design.md`, and `implement.md`. Implement only through the normal Trellis workflow and finish with `trellis-check`.

## Safety

Do not silently widen a feature task into an architecture rewrite. Do not infer authorization from a detected smell, a passing test, or a parent task relationship. If evidence or ownership is missing, record the gap and stop.

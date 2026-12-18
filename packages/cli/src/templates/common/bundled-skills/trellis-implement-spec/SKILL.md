---
name: trellis-implement-spec
description: "Turn an approved Trellis implementation specification into an explicit, recoverable dependency plan without creating a second task state machine."
---

# Implement Spec

Use this skill after the scope is approved and the implementation artifacts need a dependency-aware execution plan. It adapts Matt's `implement-spec` method to Trellis; `prd.md`, `design.md`, `implement.md`, task state, and approvals remain authoritative.

## Required Contract

Record dependencies explicitly in `implement.md` (or a linked research file). Do not infer execution order from parent/child task position. For every task or slice, identify:

- deliverable and acceptance evidence;
- prerequisites and blocking dependencies;
- allowed files, tools, and side effects;
- validation command or observable check;
- recovery state for partial completion or failure.

Use a DAG only when dependencies are explicit and acyclic. Default to deterministic serial execution. A missing dependency, unclear authorization, unavailable capability, or undefined recovery path is a stop condition, not an invitation to guess.

## Execution Boundary

This skill plans and validates the contract; it does not by itself create commits, branches, worktrees, pull requests, remote tickets, merges, or pushes. Each approved slice enters the normal Trellis implementation role, then `trellis-check`. A failed slice remains visibly incomplete and records the evidence needed for resume; retries must be idempotent.

Parallel worktrees, background dispatch, and graph-level orchestration require a separate user-approved implementation and validation task. They are never enabled merely because a dependency graph exists.

For a small, independent change, skip graph planning and use the ordinary Trellis path. Keep the plan proportional to risk and number of independently verifiable deliverables.

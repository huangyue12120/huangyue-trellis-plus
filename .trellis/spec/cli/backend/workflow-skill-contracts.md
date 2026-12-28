# Workflow Skill Contracts

Applies to shared commands/skills, bundled references, workflow instructions and reviewed local counterparts. This is an orchestration contract, not a new memory API, rule engine or host adapter.

## Authority And Ownership

| Concern | Owner | Derived surface |
| --- | --- | --- |
| Phase, task state and implementation approval | `.trellis/workflow.md` and the existing task lifecycle | Short reminders in independent skill entry points |
| Requirements, design and execution order | Current task `prd.md`, `design.md`, `implement.md` | Context manifests and recovery summaries |
| Method detail | The relevant skill/reference | Routing links in other entry points |
| Project conventions | Actual scoped spec and project navigation policy | Reviewed generic distribution rules only |
| Shared distribution content | `packages/cli/src/templates/common/` and existing workflow/guide sources | Platform-specific rendered commands/skills |
| Memory provenance and independent state axes | Existing memory kernel and `agent-memory-project.md` | Budgeted, correctly scoped views |

An assistant interpretation, stored summary, previous approval for another target, successful command, completed worker or session end cannot authorize implementation, publication, commit, archive exceptions or memory promotion. Review each action under its actual authority. Keep short safety reminders at independently callable entry points; consolidate lengthy method text at its owner.

For changed rules, record `scope / source / reason / owner / enforcement / counterpart / status` in the task's local review evidence. Deterministic checks cover explicit paths, identifiers, managed boundaries and rendering relationships. Semantic duplication/conflicts require review; a structural checker must not claim to settle them.

## Existing Memory Bridges

- Start/continue may consult existing bounded intent views only with an already configured store and verified current six-field binding.
- Reuse the existing `agent_memory` CLI and schema. Global `--store` and `--scope` precede the subcommand; do not invent payloads, flags or replacement ledgers.
- Missing configuration, disabled assistance, failed reads or mismatched binding mean visible bounded fallback to the current user request and task documents. Do not initialize a store, search other scopes or turn a projection into approval.
- Preserve original source, assistant interpretation, exact user confirmation, withdrawal, replacement, stale evidence and unresolved gaps as distinct states. Rendering budgets or omitted source text cannot supply missing authority.
- Correction analysis proposes a source-linked candidate. Candidate review, permission to implement, verification and long-term rule promotion remain separate. Prefer structural or executable fixes where they address the cause; summaries of the same source are not independent recurrences.

The detailed API and retention contracts remain in [Project Memory and Governance](./agent-memory-project.md). This task does not add hooks or claim automatic host recovery.

## Verification And Finish

For each affected acceptance criterion, identify the user path, check, observable artifact and relevant cleanup/final rerun. Prefer the existing test harness. A generated check is not an executed check, and exit zero alone does not establish behavior.

Keep missing coverage, stale inputs/artifacts, failed or constant-success controls, interrupted runs and missing post-cleanup validation visible. Review requirements and engineering quality separately. Verification evidence does not itself complete the task or grant external-action authority.

Finish instructions distinguish completed, partial, paused and blocked work. Reuse existing archive/descendant gates rather than bypassing them. Incomplete work retains a checkpoint unless an explicitly reviewed archive exception applies. Session recording, archiving and committing are separate operations; report the actual configuration and result, including `session_auto_commit: false`.

## Optional Methods

Reframe, sharpen, concise style and costly verification/ablation are selected by task need and user preference, individually or all off. There are no new configuration switches. Turning them off does not disable essential clarification, explicit implementation approval, privacy boundaries or minimum relevant verification.

Do not load every method reference by default, run a fixed questionnaire or add synonymous skills. Technical unknowns use repository evidence or an authorized experiment; unresolved product preferences require one focused user question and a stop. A reframing that changes scope, compatibility or accepted risk needs a new decision.

## Safe Distribution And Local Synchronization

- Fix generic source first, then compare rendered semantics through the existing configurator. Legitimate platform frontmatter/placeholders are not drift.
- Inspect local ownership and exact before-content. Preserve custom blocks and unrelated files; apply only the reviewed diff. Existing protected directories still require environment permission.
- Keep exact local before/after content and hashes privately. A rollback is conditional on the expected post-image; later user edits are conflicts, not permission to overwrite.
- Never automatically copy a project-private spec, memory source, journal or research into public templates. Public scope and source licensing require their own review.
- Navigate the actual package/layer layout, with legacy single-layer compatibility. Follow the project's existing graph policy; public templates must not require installing a particular graph tool. UNKNOWN graph results need confirmation, not a low-risk label.
- If runtime Python is changed in a separate authorized fix, maintain its dogfood/template twin contract. Do not rewrite correct runtime gates to fix inaccurate prose.

## Validation And Evidence

Use the existing regression/configurator/init/update/lifecycle and memory CLI harnesses. Exercise actual source/rendered content and include negative controls for deterministic checks; a test that only verifies a constant it created is not evidence.

Check affected rules independently of whole-file rendering parity. Verify user-content preservation, scope isolation, optional-off boundaries and conflict-safe rollback with actual applicable fixtures. Static instruction checks do not prove assistant compliance.

Report evidence separately:

- Static: rule text, links, mappings and rendered structure.
- Synthetic execution: real CLI/configurator/lifecycle paths under isolated fixtures.
- Host: actual versioned host startup/recovery/calls; configuration alone is insufficient.
- Benefit: budgeted task comparisons under the existing roadmap, not inferred from static or synthetic checks.

See [Workflow-State Contract](./workflow-state-contract.md), [Filesystem Safety](./filesystem-safety.md), [Configurator Shared Helpers](./configurator-shared.md) and the test conventions before changing the corresponding behavior.

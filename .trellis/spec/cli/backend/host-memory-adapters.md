# Experimental Host Memory Adapters

## 1. Scope / Trigger

Applies to `.trellis/scripts/agent_memory/claude*.py`, `copilot*.py`,
`antigravity*.py`, their
byte-identical twins under `packages/cli/src/templates/trellis/scripts/agent_memory/`,
and the dedicated `test/scripts/agent-memory-{claude,copilot,antigravity}*` fixtures.
Claude and Copilot are independent, opt-in Linux/POSIX command-hook adapters;
Antigravity is an explicit-only candidate with no installed native hooks.
These are not new storage schemas or automatic host-support guarantees. Preserve existing Codex,
shared storage, checkpoint and semantic authority contracts.

## 2. Signatures

The Claude and Copilot entry points expose the following command choices:

```text
python3 -m agent_memory.claude_cli COMMAND --worktree-root PATH [OPTIONS]
python3 -m agent_memory.copilot_cli COMMAND --worktree-root PATH [OPTIONS]
COMMAND = install | bind | doctor | hook | capture | checkpoint | resume | manifest
```

Common options are `--project-id`, `--worktree-id`, `--store`, `--session-id`,
`--scope`, `--source-scope`, `--task-path` and `--input`.
Scope options contain JSON objects with all six `EventScope` identity fields.
Copilot additionally accepts `--event-name` for the installed hook dispatch.
Command-specific prerequisites must be validated rather than inferred.

The Antigravity candidate exposes only explicit operations:

```text
python3 -m agent_memory.antigravity_cli COMMAND --worktree-root PATH [OPTIONS]
COMMAND = install | bind | doctor | manifest | checkpoint | resume
```

Its `--scope` and optional `--source-scope` are complete six-field JSON objects.
There is no `hook` or automatic `capture` operation. Native conversation
continuation is not a substitute for explicit memory ownership.

For a read-only inspection of an explicitly selected project:

```sh
PYTHONPATH=.trellis/scripts python3 -m agent_memory.copilot_cli doctor \
  --worktree-root "$worktree_root"
```

## 3. Contracts

### Installation and binding

- Installation is opt-in and project-local. Preserve unrelated handlers and
  trust settings; back up replacements and use atomic file writes. Do not
  enable memory in the developer's checkout merely to test an installer.
- Generated wrappers use explicit absolute worktree, runtime and interpreter
  paths. A moved installation requires reinstall/diagnosis, not task guessing.
- Bind an exact host session to
  `project_id/worktree_id/task_id/session_id/agent_id/run_id`, a positive binding
  revision and a contained authoritative task path. Reject stale, conflicting
  or symlinked task authority before assigning scope.
- Cross-session or cross-host recovery names the complete source scope.
  Destination project, worktree and task must match; retain the source session,
  agent, run, adapter and event provenance. Never select the current/latest task
  or checkpoint as a substitute for explicit ownership.

### Antigravity explicit candidate

- Manage only `.trellis/agent-memory-antigravity.json`. Preserve unknown fields
  and unrelated adapter, trust, skill and hook files. Initialization ships
  the explicit-memory skill but does not enable its opt-in configuration.
- Require an explicit absolute worktree, a contained store, and a live direct
  child of `.trellis/tasks` with matching `task.json` identity and regular
  `prd.md`. Reject managed symlinks and path escapes. Revalidate persisted
  binding revision, all identity axes, source scope and task authority before
  constructing `MemoryStore`, not only when first binding.
- Exact bind retries are idempotent; changed task, scope or source is a
  conflict. A moved or stale installation must be repaired explicitly.
- Reuse core task checkpoint and `recovery_view()` behavior without borrowing
  any Codex native hook response. Preserve the core task-memory projection and
  foreign adapter/event provenance on explicit same-task source handoff.
- Return bounded JSON context with source/destination scopes and independent
  machine-readable gaps. Truncating rendered context must not hide gaps or
  convert missing evidence into approval, verification or task acceptance.
- Keep `.agent/workflows` and `.agent/skills` ownership. Do not migrate to a
  shared `.agents/skills` directory merely because rolling documentation
  lists it as the default.
- Manifest manual configuration separately from native capabilities. There
  are no native hook events in this candidate; automatic delivery, compact,
  child-agent, session-end, fork/rewind and kill behavior remain unknown.
  Do not hardcode a developer's installed host version as a runtime guarantee.

### Event and output boundaries

- Claude uses its own event names and payload fields. SessionStart recovery
  uses its event-specific additional-context response. Tool success, tool
  failure and native task observations remain distinct.
- Copilot uses CLI camelCase inputs such as `sessionId`, `cwd` and `timestamp`.
  Its SessionStart response uses top-level `additionalContext`, not Claude's
  `hookSpecificOutput`. Submitted-prompt command hooks do not return an
  injection response.
- Keep submitted and transformed Copilot prompts distinguishable. Neither
  transformed content nor a retained digest establishes an untouched human
  original or user approval. Collection exclusions must be reflected in
  provenance and `_envelope.coverage.original_available`.
- Preserve neutral envelope/source evidence and exact retry/conflict behavior.
  Missing native event identity remains ambiguous; do not invent exact IDs.
- Stop/end and tool/native-task completion are observations, not verification,
  Trellis acceptance, external-operation authority or memory promotion.
  End hooks perform bounded capture only; checkpoint/semantic work is deferred.
- Disabled/missing hooks retain explicit `capture`, `checkpoint` and `resume`.
  Recovery quotes bounded evidence and exposes interruptions and missing data.

### Evidence levels

`doctor` inspects configuration without changing it. Configured handlers,
local fixtures and executable inventory do not prove host admission or output
consumption. Each host separately retains `loading`, `trust`, `delivery`,
`output`, `identity`, `recovery`, `cancellation` and `kill` as `not_verified`
until directly observed for its exact version and mode. Do not borrow another
host's evidence or claim SDK/cloud/editor/native-subagent compatibility.

## 4. Validation & Error Matrix

| Condition | Required result |
| --- | --- |
| Malformed payload, wrong host/session identity or invalid binding | Diagnostic/rejection before ledger mutation |
| Stale task, escaped/symlinked path or mismatched scope axis | Reject; do not fall back to current/latest task |
| Identical native-event retry | Original persisted event/cursor; no duplicate append |
| Changed content under an existing key | Conflict with unchanged ledger |
| Missing original content or excluded prompt | Honest availability/provenance and visible recovery gap |
| Interrupted tool or absent end event | Unknown outcome/gap, never invented success |
| End-hook dispatch | Bounded observation only; no checkpoint or semantic maintenance |
| Read-only doctor or local fixture success | No upgrade of any real-host L3 field |
| Hook disabled | No automatic capture claim; explicit manual recovery remains available |
| Antigravity explicit-only candidate | No native hook writes/response; bounded JSON and visible machine-readable gaps |
| Invalid Antigravity task authority | Reject before opening or mutating the store, including after a prior valid bind |

## 5. Good / Base / Bad Cases

- Good: explicitly hand a Claude source scope to a same-task Copilot session,
  retain the foreign adapter provenance and exclude other worktrees/tasks.
- Base: install twice and retry an identical event without duplicating owned
  hooks, changing trust or replacing the ledger.
- Bad: equate Copilot transformed content with a confirmed human instruction.
- Bad: restore another session's latest checkpoint without naming its source.

## 6. Tests Required

From the repository root:

```sh
pnpm --dir packages/cli exec vitest run \
  test/scripts/agent-memory-claude.integration.test.ts \
  test/scripts/agent-memory-copilot.integration.test.ts \
  test/scripts/agent-memory-antigravity.integration.test.ts \
  test/templates/claude.test.ts test/templates/copilot.test.ts
```

Run both Python fixtures against source and bundled runtimes with fresh
`--evidence-dir` paths. Assert byte parity, per-event response shape, raw/source
provenance, every scope axis, conflicts without mutation, metadata/exclusion
negatives, opt-in preservation and disabled-hook manual recovery.
Restart evidence must use a different process. Cover explicit cross-host
source handoff and bounded end behavior without claiming host shutdown success.
Retain actual command exits, raw artifacts and independent host L3 statuses;
setup exceptions are not passes. Run CLI lint/typecheck/build, adapter Python
typecheck/compilation and existing memory/template regressions.

For Antigravity additionally test fresh-process explicit recovery, all six
identity axes, foreign-source provenance and core task-memory preservation,
small-budget gap visibility, invalid/stale task rejection before store
creation, and atomic config-replacement failure with no temporary residue.
Use real collector/configurator init and update paths to check rendered
skill bytes, idempotency and the absence of default memory/hook enablement.

The local `agy 1.6.4` Linux headless synthetic asset-discovery evidence is
recorded in task `12-27-v07-p2-antigravity-memory`. It is not a version-pinned
hook contract or TUI/ACP/automatic recovery acceptance. Keep runtime fixtures,
native asset discovery and explicit-context consumption as separate rows.

## 7. Wrong vs Correct

Wrong: an installed hook, successful tool, native task completion or persisted
receipt proves automatic recovery, business verification or approval.

Correct: record the scoped observation, keep verification/authority unknown,
expose missing evidence and use explicit checkpoint/resume when host delivery
has not been observed.

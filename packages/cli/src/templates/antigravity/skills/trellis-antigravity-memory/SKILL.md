---
name: trellis-antigravity-memory
description: "Explicitly bind an Antigravity conversation to a Trellis task, checkpoint task evidence and recover it across processes or hosts. Use for manual memory setup, checkpoint or resume; this skill does not install or assume native Hooks."
---

# Explicit Antigravity Memory

This is an opt-in, project-local adapter, not automatic capture or a native Hook.
Read the exact task's `task.json`, `prd.md`, `design.md` and `implement.md` when
present. Reconcile current documents and missing evidence before continuing.
Recovery evidence never grants approval, verifies work, accepts a task or
promotes memory.

## Install Once

Use the explicit absolute worktree root and the project's established
project/worktree IDs. Do not invent a replacement identity, choose a latest
task/checkpoint or edit global trust settings.

```bash
PYTHONPATH="$ROOT/.trellis/scripts" {{PYTHON_CMD}} -m agent_memory.antigravity_cli install --worktree-root "$ROOT" --project-id "$PROJECT_ID" --worktree-id "$WORKTREE_ID"
```

Only `.trellis/agent-memory-antigravity.json` is managed. No Hooks or global
settings are installed. Existing unknown fields are preserved and replacements
are backed up. Delete or disable this config to stop the adapter; do not delete
the ledger as a substitute for uninstalling configuration.

## Bind Exact Ownership

Supply the actual session/conversation ID explicitly and the complete six-field
JSON scope; a native ID alone does not establish Trellis ownership. Obtain
agent/run IDs from the explicit caller context, never from a guessed latest run.
If ownership is unknown, ask for it instead of selecting a task implicitly.

```bash
PYTHONPATH="$ROOT/.trellis/scripts" {{PYTHON_CMD}} -m agent_memory.antigravity_cli bind --worktree-root "$ROOT" --session-id "$SESSION_ID" --scope "$SCOPE_JSON" --task-path ".trellis/tasks/$TASK_DIRECTORY"
```

`SCOPE_JSON` contains non-empty `project_id`, `worktree_id`, `task_id`,
`session_id`, `agent_id`, `run_id`. The task must be a live direct child of
`.trellis/tasks` with matching `task.json` ID and regular `prd.md`.
Identical bind retries are idempotent; conflicting ownership requires a new
explicit session rather than a silent overwrite.

For an intentional handoff, add `--source-scope "$SOURCE_SCOPE_JSON"` at bind
time. Source and destination must share project/worktree/task; the complete
source session/agent/run is retained, including foreign adapter provenance.

## Checkpoint / Recover / Diagnose

```bash
PYTHONPATH="$ROOT/.trellis/scripts" {{PYTHON_CMD}} -m agent_memory.antigravity_cli checkpoint --worktree-root "$ROOT" --session-id "$SESSION_ID"
PYTHONPATH="$ROOT/.trellis/scripts" {{PYTHON_CMD}} -m agent_memory.antigravity_cli resume --worktree-root "$ROOT" --session-id "$SESSION_ID"
PYTHONPATH="$ROOT/.trellis/scripts" {{PYTHON_CMD}} -m agent_memory.antigravity_cli doctor --worktree-root "$ROOT" --session-id "$SESSION_ID"
PYTHONPATH="$ROOT/.trellis/scripts" {{PYTHON_CMD}} -m agent_memory.antigravity_cli manifest --worktree-root "$ROOT"
```

Checkpoint only advances the existing evidence cursor; it does not manufacture
new user prompts, semantics, passing verification or acceptance. Resume returns
explicit JSON with bounded `context`, source/destination identities, evidence
references and machine-readable `gaps`. Read those gaps even if context is
truncated, and load exact-source evidence when necessary.

Automatic capture, compact, sub-agent/session-end lifecycle, native Hook
delivery, fork/rewind and forced-kill recovery are unverified or unavailable.
TUI, headless and ACP evidence is separate. `agy --continue` restores a native
conversation, not memory ownership, checkpoint selection or authorization.

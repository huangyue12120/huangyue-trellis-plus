---
name: trellis-continue
description: "Resume work on the current task. Loads the workflow Phase Index, figures out which phase/step to pick up at, then pulls the step-level detail via get_context.py --mode phase. Use when coming back to an in-progress task and you need to know what to do next."
---

# Continue Current Task

Resume work on the current task — pick up at the right phase/step in `.trellis/workflow.md`.

---

## Step 1: Load Current Context

```bash
python3 ./.trellis/scripts/get_context.py
```

Confirms: current task, git state, recent commits.

## Step 2: Load the Phase Index

```bash
python3 ./.trellis/scripts/get_context.py --mode phase
```

Shows the Phase Index (Plan / Execute / Finish) with routing + skill mapping.

## Step 3: Decide Where You Are

`get_context.py` shows the active task's `status` field. Route by `status` + artifact presence. This command replaces the user needing to remember the Trellis flow; it does not itself approve implementation.

- `status=planning` + no `prd.md` → **1.1** (load `trellis-brainstorm`)
- `status=planning` + `prd.md` only → decide whether the task is lightweight or complex. Lightweight can move to **1.4** review; complex returns to **1.1** to add `design.md` + `implement.md`.
- `status=planning` + complex artifacts complete + sub-agent jsonl not curated (empty, or only a legacy `_example` placeholder row) → **1.3**
- `status=planning` + required artifacts complete + required jsonl curated or inline mode → **1.4** (ask for start review; only run `task.py start` after user confirms)
- `status=in_progress` + implementation not started → **2.1**
- `status=in_progress` + implementation done, not yet checked → **2.2**
- `status=in_progress` + check passed → **3.3** (spec update) → **3.4** (commit)
- `status=completed` (rare; usually archived immediately) → archive flow

Before recovering from another session, bind the exact task to this session
without changing its workflow status:

```bash
python3 ./.trellis/scripts/task.py start <task-dir> --bind-only
```

If recovery needs events from an earlier session, pass an explicitly selected
six-field source scope to the memory CLI. The source scope is a selection
contract, not a guess based on recency or the current working directory:

```bash
PYTHONPATH=.trellis/scripts python3 -m agent_memory \
  --store <destination-store> \
  --scope <destination-scope.json> \
  recover --source-scope <selected-source-scope.json> --max-chars 4000
```

If the source cannot be identified exactly, stop at the candidate/gap report
and ask for a source selection. Do not silently merge an unassigned or
conflicting session into the selected task.

### Bounded Intent Review

Use an intent view only when assistance is enabled, a store is already
configured, and the current six-field binding is verified. The existing CLI
accepts global `--store` and `--scope` before the subcommand:

```bash
PYTHONPATH=.trellis/scripts python3 -m agent_memory \
  --store <configured-store> \
  --scope <verified-current-scope.json> \
  intent-render --worktree-root . --max-chars 4000
```

Compare original user wording, Agent interpretation, exact confirmed target,
withdrawal or replacement, and stale evidence or unresolved gaps with the
current task documents. A budgeted summary is evidence, not a fresh approval.
Do not reuse approval for a different revision or scope.

Missing configuration, disabled assistance, a failed read, or a mismatched
binding means visible fallback to the current user request and task documents.
Do not initialize a store, broaden the scope, or invent confirmation. An
omitted source or truncated view remains a gap when the exact source matters.

Phase rules (full detail in `.trellis/workflow.md`):

1. Run steps **in order** within a phase — `[required]` steps must not be skipped
2. `[once]` steps are already done if the required output exists. `prd.md` alone can be enough only for lightweight tasks; complex tasks also need `design.md` and `implement.md`.
3. You may go back to an earlier phase if discoveries require it

## Step 4: Load the Specific Step

Once you know which step to resume at:

```bash
python3 ./.trellis/scripts/get_context.py --mode phase --step <X.X> --platform codex
```

Follow the loaded instructions. After each `[required]` step completes, move to the next.

---

## Reference

Full workflow and detailed phase steps live in `.trellis/workflow.md`. This command is only an entry point — the canonical guidance is there.

---
name: trellis-finish-work
description: "Wrap up the current session: verify quality gate passed, remind user to commit, archive completed tasks, and record session progress to the developer journal. Use when done coding and ready to end the session."
---

# Finish Work

Wrap up the current session: classify the delivery, archive only eligible tasks,
and record the session journal. Ending a session is not evidence that its task
is complete. Code commits are NOT done here — those happen, when authorized,
in workflow Phase 3.4.

## Step 1: Survey current state

```bash
python3 ./.trellis/scripts/get_context.py --mode record
```

This prints:

- **My active tasks** — review whether any besides the current one are actually done (code merged, AC met) and should be archived this round.
- **Git status** — quick visual on what's dirty.
- **Recent commits** — you'll need their hashes in Step 4 for `--commit`.

Classify the current delivery against the approved acceptance criteria:

- **Complete** — requirements and relevant checks have evidence; eligible for
  the normal archive preflight.
- **Partial** — record delivered scope, missing criteria, verification gaps,
  and the next justified action. Keep a checkpoint, not a normal archive.
- **Paused** — record the resume point and outstanding decisions; keep the task.
- **Blocked** — record the blocker and smallest prerequisite; keep the task.
- **Planning handoff** — preserve artifacts and pending approval; do not label
  planning as implemented or complete.

For each affected acceptance criterion, report the user path, executed check,
observable artifact, and relevant cleanup/final rerun. Generated-only checks,
exit zero without behavioral evidence, missing coverage, stale inputs,
interrupted runs, and absent artifacts remain gaps, not completion evidence.

If `--mode record` surfaces other completed tasks not tied to the current session,
ask once: "These N tasks look done — archive them too in this round? [y/N]".
Default is no. The current task is also subject to the completion and archive
gates; it is never archived merely because this command was invoked.

## Step 2: Sanity check — classify dirty paths

Run:

```bash
git status --porcelain
```

Inspect paths under `.trellis/workspace/` and `.trellis/tasks/` separately as
bookkeeping, not as automatically committed or safe to include. Check the actual
`session_auto_commit` setting in `.trellis/config.yaml` and report the script
results. `session_auto_commit: false` leaves bookkeeping uncommitted; do not
stage or commit it to compensate. Do not change this setting to finish a task.

For each remaining dirty path, decide whether it belongs to **the current task** or to **other parallel work** (e.g., another terminal window editing the same repo). Heuristics:

- Paths referenced in the current task's `prd.md` / `implement.jsonl` / `check.jsonl` → current task
- Paths in code areas matching the task's stated scope, or that you remember editing this session → current task
- Paths in unrelated areas you have no recollection of touching this session → other parallel work

Then route:

- **Any remaining path looks like current-task work** — bail out with:
  > "Working tree has uncommitted code changes from this task: `<list>`. Preserve a truthful checkpoint for incomplete work. For a completed delivery, return to workflow Phase 3.4 for separate commit authorization before archiving."

  For a completed delivery, return to Phase 3.4 and its separate commit
  authorization before retrying `finish-work` (Trellis command).
  For partial, paused, blocked, or planning-only work, preserve
  the checkpoint and dirty paths without committing or archiving. A journal
  may record that state when authorized; it does not make the task complete.
  Do NOT run `git commit` here or prompt for a commit here.
- **All remaining paths look unrelated** (other parallel-window work) — report them once and continue to Step 3:
  > "FYI, dirty files outside this task's scope — leaving them for the other window: `<list>`."
- **Genuinely unsure** — ask the user once: "Are `<list>` part of this task or another window's work? (this task / other work)" — then route by ownership, not as commit permission.

## Step 3: Archive task(s)

```bash
python3 ./.trellis/scripts/task.py archive <task-name>
```

Run this only for completed, eligible tasks and any extra completed tasks the
user confirmed in Step 1. Report the actual archive result. An archive may
produce a bookkeeping commit when configured and authorized; it is not
unconditional. Use the existing `--no-commit` option when recording without
commit permission, and never bypass a failing preflight.

The archive preflight checks active and archived descendants. An unfinished,
unknown, missing, malformed, or cyclic child graph blocks the normal archive.
If the user explicitly accepts an incomplete delivery, all three fields are
required and the archived record remains `in_progress` with a partial outcome:

```bash
python3 ./.trellis/scripts/task.py archive <task-name> \
  --exception-reason "<why this partial delivery is accepted>" \
  --incomplete-scope "<what remains undelivered>" \
  --confirm-incomplete
```

This exception does not mark the parent or the overall product as completed.

If there is no active task and the user did not confirm any cleanup archives, skip this step.
For incomplete work, skip it unless the user separately accepts the precise
partial-delivery exception above. Do not automatically request an exception
just to close the session.

## Step 4: Record session journal

```bash
python3 ./.trellis/scripts/add_session.py \
  --title "Session Title" \
  --commit "hash1,hash2" \
  --summary "Brief summary"
```

Use actual work-commit hashes from Phase 3.4 for `--commit`; omit that option
when no work commit exists. Do not fabricate a hash or include archive commits.
Use `--no-commit` when journal recording is authorized but committing is not.
Report whether the journal was recorded and whether a commit was actually made;
with `session_auto_commit: false`, recording does not stage or commit.

When all three operations are authorized, enabled, and successful, their order
is work commits → archive bookkeeping → journal bookkeeping. A skipped or
failed operation stays visible; never claim that order as proof it happened.

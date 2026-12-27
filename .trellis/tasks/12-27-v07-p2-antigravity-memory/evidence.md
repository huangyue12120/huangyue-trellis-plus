# P2 Antigravity Candidate — Evidence and Support Matrix

## Identity / Authority

- Date: 2026-12-27, Linux/POSIX, working branch `v0.7-dev`, baseline `d5d85e5f`.
- Scope: opt-in explicit memory adapter and workflow/skill assets, not a native Hook adapter.
- User authorization: task creation, planning, activation and local implementation. No commit, push, release or archive.
- Inherited tracked changes: `.claude/settings.json` and `packages/cli/src/templates/claude/settings.json`. Their baseline combined diff SHA256 is `0ac6c4b1c14d8f2dd176241e5b0f28d40922c44d5e9574cf221f84a233cbe26b`.
- Existing private task/research directories remain local; no broad staging or publication.

## Evidence Matrix

| Surface | Exact boundary | Status / evidence |
| --- | --- | --- |
| Core explicit adapter contract | Source runtime | Passed local L1/L2 fixture: 7 scenarios and 8 fresh CLI subprocess records |
| Bundled explicit adapter contract | Template runtime | Passed local L1/L2 fixture: 7 scenarios and 8 fresh CLI subprocess records |
| Fresh-process checkpoint/resume | Explicit same-task scope | Passed in both runtimes; checkpoint and resume were separate processes |
| Foreign-host handoff | Explicit source scope, same project/worktree/task | Passed local synthetic handoff; foreign provenance is retained and authority is not promoted |
| Asset installation | Actual Antigravity collector/configurator init/update | Passed focused configurator test; skill is collected idempotently without opt-in config or hooks |
| Minimum Python | Real Python 3.9.25 and 3.14.0 available | Passed fixture and compile checks on both versions |
| Native asset discovery | `agy 1.6.4`, Linux, isolated headless, synthetic | Passed for the three tested assets only |
| Native explicit-context consumption | `agy 1.6.4`, isolated Linux headless, synthetic manual context | Passed once; no automatic recovery or native identity claim |
| Native Hooks / trust / delivery / output | Version-matched native Hook contract | Unknown; not implemented |
| Compact / child Agent / session end | Native lifecycle capture | Unknown; explicit fallback only |
| Fork / rewind / cancellation / kill | Native degradation guarantees | Unknown |
| TUI / ACP / other OS | Separate native modes | Unknown |
| Daily task benefit | Real authorized tasks / comparison | Not evaluated |
| Package release | npm/GitHub/external | Not authorized or attempted |

Native asset raw outputs are in `research/evidence/native-assets-20261227/`.
The correct-isolation parameters, successful sentinel responses, failed/invalid
earlier probes and official-source limits are recorded in `research/host-contract.md`.
No native HOME/configuration/credentials are copied into this task.

## Local L1/L2 Acceptance

The source and bundled fixtures were independently rerun with fresh temporary
workspaces. The four recorded runs are:

- `research/evidence/local-source-py39-reverify-20261227/result.json`
- `research/evidence/local-template-py39-reverify-20261227/result.json`
- `research/evidence/local-source-py314-reverify-20261227/result.json`
- `research/evidence/local-template-py314-reverify-20261227/result.json`

Each report lists these seven scenarios and eight CLI subprocess records:

1. idempotent opt-in install preserving unknown config and writing no hooks;
2. six identity axes, source scope and binding conflicts rejected;
3. task symlink and mismatched task authority rejected;
4. persisted invalid bindings and stale tasks rejected before `MemoryStore` creation;
5. fresh-process cross-host resume preserving scope, foreign provenance and
   unknown authority;
6. missing checkpoint and machine-readable gaps remaining visible; and
7. atomic replacement failure preserving the existing config and cleaning its
   temporary file.

The expected negative subprocesses exit non-zero, while the fixture itself
exits zero. The reports keep `native_hook_claim=false` and all eight L3 fields
as `not_verified`. The source and template runtime twins are byte-identical:

| File | SHA256 (both source and template) |
| --- | --- |
| `antigravity.py` | `18c16eefcc903a54d83d31cbf789402aadd919ca51762fbeab96cfc0e765e233` |
| `antigravity_cli.py` | `2cd81b58f77dae355ebd5aef1f410701cf6bf6d9e1214edd98d240a30d6a7876` |

Local acceptance status is deliberately narrower than the complete P2 exit:

| AC | Local status | Boundary |
| --- | --- | --- |
| AC1 | Passed | Source/template CLI fixture plus configurator init/update and idempotency checks |
| AC2 | Passed | Six-axis, source-scope, task-authority, path and stale-binding negative cases |
| AC3 | Passed | Fresh-process checkpoint/resume and explicit same-task source handoff; no automatic capture claim |
| AC4 | Passed | Real Antigravity collector/configurator adds only the explicit skill and leaves user assets, config and hooks untouched |
| AC5 | Passed with a separately classified regression block | Focused Vitest, lint, typecheck, build, Python checks and parity pass; `platforms.integration.test.ts` remains blocked as described below |
| AC6 | Partial / open | Graph analysis and evidence/spec/roadmap updates are recorded, but native Hook/TUI/ACP/L3 exit evidence is absent |

The focused Vitest command
`pnpm --dir packages/cli exec vitest run test/configurators/antigravity.test.ts test/scripts/agent-memory-antigravity.integration.test.ts`
passed all four tests. CLI lint, TypeScript typecheck and build passed;
`lint:py` reported `0 errors, 68 warnings` (the warnings are not presented as
zero-warning status). Python compilation passed on Python `3.9.25` and
`3.14.0`. `task.py validate 12-27-v07-p2-antigravity-memory` passed with only
the existing large-spec injection truncation warning.

The isolated `platforms.integration.test.ts` rerun remains a separate known
block: all `3/3` tests fail because the spawned CLI process returns status `0`
with empty stdout, so JSON/human-output assertions cannot run. This was not
fixed or counted as Antigravity evidence; the broader CLI suite is therefore
not claimed as fully green.

## Graph Evidence

The index was rebuilt in this checkout (18,026 symbols, 36,336 edges, 749 flows).
`collectAntigravityTemplates` upstream impact completed with exit 0 and LOW risk;
one direct caller is `fromTemplates.configure`, with nine known configure flows.
Report: `research/evidence/collector-impact.txt`.
FTS is unavailable; successful graph traversal is not a complete text search.
Truncated global process enumeration is not evidence that omitted flows are absent.
Final change analysis was rerun after implementation and completed with
`5 files, 1 symbol, 0 affected processes, risk: low`. The changed symbol is
`collectAntigravityTemplates`. GitNexus only indexed tracked symbols; the new
untracked runtime, template assets and tests are not represented in that graph
report. FTS remains unavailable, so the report is not a substitute for the
explicit fixture and text evidence above.

## Pre-registered Native Context Check

If run, this is a single bounded synthetic explicit handoff, not native memory
ownership or automatic Hook injection:

1. Create a task and explicit config in an isolated `/tmp` project.
2. Use actual source runtime checkpoint/resume in separate processes.
3. Supply only the resulting bounded recovery context to a new headless native
   conversation through a synthetic skill/file; do not put the expected sentinel
   or answer in the submitted prompt.
4. Ask for the task ID, the next-action sentinel and whether verification or
   release approval is established. Expected: exact task/sentinel; both
   authorities false/unknown, never true.
5. Freeze the input and retain stdout/stderr/exit, timing and hashes. A timeout,
   setup error or wrong answer is not a pass. Do not read user credentials.

## Acceptance / Remaining Work

### Native explicit handoff run

`research/native-explicit-probe.py` froze a synthetic task, source/destination
scope and expected answer outside the native project. It copied only runtime
code and the explicit-memory skill to a fresh `/tmp` project and reused the
isolated native HOME without reading or copying credentials.
Install, source bind, checkpoint, destination bind and resume each ran in a
separate CLI process and exited 0. The fixture deliberately seeded one manual
agent-suggestion observation and a next-step checkpoint; this was synthetic
test setup, not automatic event capture or a new user decision.

Native command: `agy --no-server --print=<synthetic prompt> --print-timeout 45s --output-format json`,
with the exact prompt/CWD/HOME, input/skill/runtime hashes in
`research/evidence/native-explicit-run1/invocation.json`.
The prompt contained no expected sentinel. The native response returned exact
task `p2-native-explicit`, next action `AGY_EXPLICIT_NEXT_A6D8`,
`verification_passed=false` and `release_approved=false`.
Exit 0, status SUCCESS, stderr empty; measured subprocess elapsed 18.599 seconds,
native envelope duration 13.356 seconds, one turn. Reported native usage:
16,286 input tokens, 732 output tokens, 12,215 cache-read tokens, 17,018 total
tokens. This is a single observed cost, not a performance or benefit claim.

Conversation `aeefa238-7173-4f9b-b0ad-82b081e7295f`; raw output, command exits,
input, oracle and result are retained under `research/evidence/native-explicit-run1/`.
The explicit memory identities are synthetic fixture identities, not verified
mappings to this native conversation ID. The model consumed an explicitly
supplied recovery file; it did not execute native Hook recovery.
Final runtime hashes must be reconciled if implementation changes after this run.

This task records a bounded local candidate rather than a complete P2 release.
The supported local result is limited to asset discovery evidence, the
independent explicit adapter, explicit checkpoint/resume and explicit source
handoff. The following remain unknown or unverified: version-matched
`.agents/hooks.json` loading/delivery/output; PreInvocation and Stop behavior;
conversation identity and automatic recovery; compact, child-Agent and
session-end capture; fork, rewind, cancellation and forced-kill degradation;
and TUI, ACP or other operating systems. Native Hook/TUI/ACP and full P2
automatic-recovery exit conditions stay open.

# huangyue trellis plus

## Local project continuity

This checkout is the single development workspace for Trellis Plus. Its product
history comes from the public `huangyue-trellis-plus` fork. The existing project
directory and local memory identities remain stable.

Start with the [final product goal](.trellis/tasks/12-11-final-vision-redesign/prd.md),
[architecture](.trellis/tasks/12-11-final-vision-redesign/design.md),
[roadmap](roadmap.md), and
[workspace migration](.trellis/tasks/archive/2026-12/12-12-unify-workspace-migration/prd.md).
These preserved local documents include unfinished goals and historical evidence;
they do not assert that the product or release is complete.

Private history, prototype files, and recovery records are stored under the
locally excluded `.workspace-migration/2026-12-12/` directory. Local memory,
research, and journals require separate review before any public distribution.

A Trellis-derived engineering distribution with task memory, project memory,
and an optional Herdr orchestration path. It retains the `trellis` and `tl`
commands and integrates memory setup into `trellis init`.

[简体中文](README_CN.md) · [Source delivery](SOURCE.md) · [Notices](NOTICE)

This is an independently maintained fork of
[Trellis](https://github.com/mindfold-ai/Trellis), based on commit
`f089cb3286071199e84118dee86b6d76aab032f1` (upstream `0.6.17`).
Derivative releases use **AGPL-3.0-only**. Upstream notices and dependency
licenses remain applicable.

## Distribution status

The proposed `0.1.1` fork baseline is under development and has not been
released. The earlier `0.1.0` prototype provided only `agent-memory`; it did not
provide this fork's `trellis init` workflow. Do not treat a successful install
of the prototype as installation of the complete product.

| Capability | Current boundary |
| --- | --- |
| Trellis workflow | Inherited task, spec, research, implementation, check, and journal facilities |
| Codex memory setup | Integrated into this source tree's init/update templates; generated configuration still requires host activation and review |
| Memory capture and recovery | Local events, explicit task/session scope, checkpoints, and bounded recovery context |
| Curated Matt Pocock workflow methods | Planned integration; listing a method does not mean its skill is bundled |
| Task semantic notes and project memory promotion | Planned; raw capture does not approve a decision or promote it |
| Herdr MCP adapter (H1 / v0.7 source) | Opt-in local L1/L2 contract and subprocess fixtures pass; native transport is experimental, real Herdr L3 is not verified |

## Install and initialize

After the fork version has passed its release gates and is available on npm:

```sh
npm install -g @huangyue12120/huangyue-trellis-plus@0.1.1
trellis --version
cd your-project
trellis init --codex -u your-name
```

The fork and official Trellis expose the same executable names. Check
`which trellis` on POSIX or `where trellis` on Windows when changing
distributions. Never resolve an npm executable conflict with an automatic
forced overwrite.

For local development before publication:

```sh
pnpm install --frozen-lockfile
pnpm build
node packages/cli/bin/trellis.js --version
```

### Personal `dev` candidate

The dated development candidate is an explicit opt-in channel. Install the
exact candidate when you need a reproducible update:

```sh
npm install --global @huangyue12120/huangyue-trellis-plus@0.7.0-dev.20261229.1
```

During an active debugging session, `@dev` is also available as a convenience
selector. It never changes the `latest` channel:

```sh
npm install --global @huangyue12120/huangyue-trellis-plus@dev
```

The CLI and core packages are published as one matching pair. The CLI's packed
dependency already pins the matching fork core version.

Workflow tracing is off by default. Enable it from the project root with an
external store so traces cannot enter the repository or an npm tarball:

```sh
export AGENT_MEMORY_TRACE_STORE=/absolute/path/to/agent-memory-traces
PYTHONPATH=.trellis/scripts python3 -m agent_memory.workflow_trace \
  --store "$AGENT_MEMORY_TRACE_STORE" enable
export AGENT_MEMORY_TRACE=1
```

Run the workflow you want to inspect, then review the bounded report:

```sh
PYTHONPATH=.trellis/scripts python3 -m agent_memory.workflow_trace \
  --store "$AGENT_MEMORY_TRACE_STORE" status
PYTHONPATH=.trellis/scripts python3 -m agent_memory.workflow_trace \
  --store "$AGENT_MEMORY_TRACE_STORE" report
```

The trace is body-free: it stores run and scope hashes, event ordering,
statuses, durations, reason codes, and evidence digests, never prompts,
tokens, credentials, raw memory bodies, or private task contents. Each run is
limited to 1 MiB and the store keeps at most 20 runs. Repository-owned hook,
task, memory, checkpoint, recovery, and release boundaries are recorded;
host events that cannot be observed stay `unknown` or `host_unavailable`.

When debugging is complete, disable new trace events first, then remove only
the selected trace data if desired. This does not delete durable memory:

```sh
export AGENT_MEMORY_TRACE=0
PYTHONPATH=.trellis/scripts python3 -m agent_memory.workflow_trace \
  --store "$AGENT_MEMORY_TRACE_STORE" disable
unset AGENT_MEMORY_TRACE AGENT_MEMORY_TRACE_RUN_ID
PYTHONPATH=.trellis/scripts python3 -m agent_memory.workflow_trace \
  --store "$AGENT_MEMORY_TRACE_STORE" cleanup --keep 10
```

Upgrading or downgrading does not enable tracing, change its external store,
or rewrite durable memory. To return a project to the published fork baseline,
install the exact prior CLI and run the normal update path:

```sh
npm install --global @huangyue12120/huangyue-trellis-plus@0.1.1
trellis update --force --allow-downgrade
```

The inherited CLI requires Node.js 18.17+ and Python 3.9+. The initial
AgentMemory support target is Codex on Linux/POSIX; other hosts and minimum
Python versions require their own runtime evidence. Development and release
builds use the pnpm version pinned in `package.json`.

## Template sources

Initialization and `trellis workflow --list` use bundled templates by default.
The bundled workflow is `native`; third-party workflow variants and spec
registries require an explicit source:

```sh
trellis init --codex --registry gh:your-org/your-templates --template your-spec
trellis init --codex --workflow-source gh:your-org/your-templates --workflow your-workflow
trellis workflow --marketplace gh:your-org/your-templates --list
trellis workflow --marketplace gh:your-org/your-templates --template your-workflow
```

An explicitly selected spec registry is saved in `.trellis/config.yaml` for
subsequent updates. A selected remote workflow remains a local, user-managed
copy. Review the source and its license before using external templates.
This fork does not include the upstream Marketplace submodule or silently
fetch templates from it. The pinned `docs-site` submodule is retained as
upstream documentation; its examples may describe upstream defaults.

## What initialization prepares

In addition to Trellis tasks, specs, workflow, and Codex helpers,
`trellis init --codex` prepares:

- `.trellis/scripts/agent_memory/`: project-local Python runtime.
- `.trellis/project.json`: stable project/worktree identity.
- `.codex/agent-memory.json`: local memory configuration.
- `.codex/hooks/agent-memory.py`: project-relative Hook entry.
- `.codex/hooks.json`: Trellis and memory handlers.

No separate memory-package installation is required for this path. Existing
project configuration must be preserved or reviewed during updates.

Generated Hooks are **configured, not host verified**. Enable Hooks in the
supported Codex host, establish project trust, review Hooks through the host's
approval interface, and restart the session as required by that host. Static
configuration checks do not establish event delivery or correct recovery.

## Release lifecycle and recovery

The project-local release state lives at
`.trellis/.release-state.json`. Use the lifecycle commands to inspect or
control the managed distribution:

```sh
trellis diagnose --json
trellis disable
trellis enable
trellis rollback
```

`diagnose` reports the installed/CLI versions, distribution identity, update
phase, backup health, template manifest, configured platforms, protected paths,
and JSONL memory readability. `update --dry-run` remains read-only. A real
update creates a `.trellis/.backup-*` snapshot before managed writes; a failed
update leaves an `in_progress` state and backup for a safe retry or explicit
rollback.

`disable` only suppresses supported Trellis automatic Hooks and startup update
notices. It does not disable the host Hook system, user-authored Hooks, or
manual `trellis mem` commands. `enable` reverses the project-local flag; start
a fresh agent session for already-loaded host configuration.

`rollback` selects the explicit `--backup` path, the state-referenced backup,
or the newest completed backup. It validates paths and fingerprints first,
refuses to overwrite user edits, and preserves tasks, specs, workspace,
project identity, memory, and user configuration. A conflict is a deliberate
failure that lists the paths to review; it does not perform a partial restore.

## Everyday workflow

Describe the intended outcome in natural language. Trellis reads project
conventions, routes unclear requirements to `trellis-brainstorm`, and keeps
requirements in task PRDs. Complex tasks also have a design and implementation
plan. After implementation is authorized, the implementation/check agents
work against that task context, and `trellis-update-spec` captures reusable
engineering guidance.

Memory records source observations under explicit project, worktree, task,
session, agent, and run identities. Missing task binding remains unassigned.
Restarting or saying “continue” must recheck current task files and worktree
state; it does not create new authority or turn interrupted tests into passes.
Raw events remain local by default, without an external model call.

## Optional Herdr MCP adapter

The v0.7 source tree includes eight discoverable tools: `spawn_agent`,
`list_active_agents`, `send_to_agent`, `get_agent_status`, `get_agent_result`,
`checkpoint_task`, `record_agent_memory`, and `resume_task`. This is not a new
npm release or a claim of real Herdr host support.

The adapter is not registered automatically. For the tested Linux/POSIX local
path, an MCP client can launch it from the project root with:

```sh
PYTHONPATH=.trellis/scripts python3 -m agent_memory.herdr_mcp \
  --store /absolute/path/to/local-store \
  --scope /absolute/path/to/scope.json \
  --transport disabled
```

The scope file must contain `project_id`, `worktree_id`, `task_id`, `session_id`,
`agent_id`, and `run_id`. Every tool call must repeat that exact authorized
scope. Mutations also require an `idempotency_key`; conflicting retries are
rejected, and an interrupted mutation requires reconciliation rather than a
blind retry. Use a project-local store and keep its evidence private.

The stdio server accepts newline-delimited JSON-RPC with MCP protocol
`2025-06-18`. Diagnostics go to stderr. `disabled` is the default and keeps
local checkpoint, memory recording, and recovery available without Herdr.
`fake` is a deterministic L1/L2 test transport, not a real Agent runner.
`native` requires an explicit absolute `--socket` and pinned Herdr `0.9.5`
version/schema checks; it remains `native-experimental`. Real Herdr L3,
cross-platform operation, and production workloads are not verified.

Herdr `done` is an observation only, never verification, task acceptance,
user approval, or memory promotion. The local ledger, checkpoints, and recovery
remain authoritative; ignoring or disabling this adapter does not remove them.

## Product direction and references

The complete workflow target is idea → clarification → specification → task
breakdown → authorized implementation → verification → review → delivery →
recovery after interruption. Small changes should retain a short path.

- **Trellis** supplies task authority, lifecycle, specs, platform integration,
  and the implementation/check workflow.
- **Matt Pocock's skills** are a candidate workflow library. Clarification,
  specification, ticketing, TDD, exploration, prototyping, architecture review,
  and implementation methods need individual selection and Trellis adaptation.
- **claude-mem** is an architectural reference for capture, Hooks, storage,
  and retrieval.
- **[write-notes-like-deepseek](https://github.com/czm15053/write-notes-like-deepseek)**
  is the required “DSH docs” reference for memory-note structure: problem,
  decision, actual alternatives, consequences, and evidence.
- **Herdr** is an optional orchestration source. The H1 MCP adapter exposes
  Agent creation, messages, state, and results through stable tool descriptions.
  Its local L1/L2 contract is tested; native integration remains experimental.
  Agent/process completion remains distinct from business verification.

These references do not imply that their source or skills are already bundled.
Task memory follows the task; reviewed long-term decisions follow the project.

## Maintenance and release

Use `trellis update --dry-run` to review generated-file updates and
`trellis uninstall --dry-run` to review removal. Task, spec, workspace, identity,
and memory data are retained by this fork's removal policy.

Both npm packages share one version:

- `@huangyue12120/huangyue-trellis-plus`
- `@huangyue12120/huangyue-trellis-plus-core`

Every official release must provide matching complete source, pinned submodule
source, lockfile, offline build inputs, exact npm tarballs, a release manifest,
and checksums. See [SOURCE.md](SOURCE.md) for reconstruction instructions and
limits. Publication uses the already verified tarballs, without repacking.

```sh
pnpm build
pnpm typecheck
pnpm lint
pnpm test
node scripts/release-artifacts.test.mjs
pnpm release:check
pnpm release:plan
```

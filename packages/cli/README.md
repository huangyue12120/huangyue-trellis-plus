# huangyue trellis plus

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

CLI and core `0.1.1` were published on December 18, 2026, completing M1 release
acceptance. Later local skill-integration and memory-contract changes are not
included in that published version. The earlier `0.1.0` prototype provided only
`agent-memory`; it did not provide this fork's `trellis init` workflow. Do not
treat a successful install of the prototype as installation of the complete product.

| Capability | Current boundary |
| --- | --- |
| Trellis workflow | Inherited task, spec, research, implementation, check, and journal facilities |
| Codex memory setup | Integrated into this source tree's init/update templates; generated configuration still requires host activation and review |
| Memory capture and recovery | Local events, explicit task/session scope, checkpoints, and bounded recovery context |
| Curated Matt Pocock workflow methods | Planned integration; listing a method does not mean its skill is bundled |
| Task semantic notes and project memory promotion | Planned; raw capture does not approve a decision or promote it |
| Herdr MCP/plugin adapter | Planned optional integration |

## Install and initialize

Install the published fork version from npm:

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
- **Herdr** is an optional orchestration source. Its future MCP/plugin adapter
  should expose Agent creation, messages, state, and results without repeatedly
  reading Herdr documentation. Agent/process completion remains distinct from
  business verification.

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

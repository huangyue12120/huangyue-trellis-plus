# Optional Herdr MCP Adapter

## 1. Scope / Trigger

Apply this contract to `agent_memory/herdr_facade.py`, `herdr_mcp.py`,
`herdr_transport.py`, `herdr_core_transport.py`, `herdr_project.py`, their bundled runtime copies, and the focused Herdr
fixtures. The adapter is optional and disabled by default. It owns neither
Trellis task state nor channel, verification, acceptance, approval, or memory
promotion state.

The local `MemoryStore`, `CodexTrellisAdapter`, checkpoints, and recovery remain
authoritative. Source and bundled Python files must remain byte-identical.
L1/L2 evidence covers the local fake and subprocess path on Linux/POSIX.
Legacy native Herdr remains `native-experimental`. Current `hc` coverage must
be reported separately: a real shell lifecycle proves terminal orchestration,
not coding-agent task delivery or model completion.

## 2. Signatures

Launch from a project root on the tested Linux/POSIX path:

```sh
PYTHONPATH=.trellis/scripts python3 -m agent_memory.herdr_mcp \
  --store /absolute/path/to/local-store \
  --scope /absolute/path/to/scope.json \
  --transport disabled
```

`--transport` accepts `disabled`, `fake`, `native`, or `hc`. Native requires an
explicit absolute `--socket`. `--herdr-executable`, `--schema-path`,
`--evidence-dir`, and `--timeout` are opt-in configuration, not global discovery.
Explicit store/scope mode defaults to disabled transport. Project mode uses
`--project-root /absolute/project/path`; with saved AgentMemory and Herdr consent,
omitted transport selects current HC. Explicit `disabled` still disables it.
Project-local registration is written only after opt-in; no global registration
or backend auto-start is performed.

```text
HerdrFacade(adapter, *, transport=None, evidence_dir=None,
            max_evidence_bytes=65536, target_bindings=None)
HerdrFacade.list_tools() -> {"tools": [...]}
HerdrFacade.call(tool, arguments=None) -> result envelope
HerdrTransport.request(method, params, *, request_id=None, timeout_ms=None)
McpStdioServer(facade).handle(request) -> response | None
```

| Tool | Required fields besides `scope` | Native action |
| --- | --- | --- |
| `spawn_agent` | `idempotency_key`, `name`, `kind`, `pane_id` | `agent.start` |
| `list_active_agents` | none | `agent.list` |
| `send_to_agent` | `idempotency_key`, `target`, `text` | `agent.prompt` |
| `get_agent_status` | `target` | `agent.get` |
| `get_agent_result` | `target`, `source` | `agent.read` |
| `checkpoint_task` | `idempotency_key`, `checkpoint` | local checkpoint |
| `record_agent_memory` | `idempotency_key`, `memory` | local observation |
| `resume_task` | none | local recovery |

Optional argument schemas are defined by `tool_definitions()`; do not
forward unknown fields. Native `agent.start.args` is a string array,
`timeout_ms` is `3001..300000`, and `agent.prompt.wait.until` is an array of
AgentStatus strings. Native I/O uses the explicit Unix socket, not CLI stdin;
the executable is used for version/schema probes.

Project mode exposes the eight tools plus read-only `diagnose({})`; it permits
omitting `scope` and, for current HC spawn, `pane_id`. Explicit scope mode keeps
its existing required fields. The project boundary resolves the exact calling
thread and injects its six-field scope; supplied mismatched scope is rejected.

Current HC maps `agent.start/list/get/read/prompt` to
`terminal.run/list/get/read/send` over its generation-one JSONL socket.
The reviewed host version is `0.1.23`, distinct from legacy `herdr 0.9.5`.
Launch uses an argv array, explicit project cwd, `no_parent`, `no_notify`,
and `wait: false`; it does not inherit parent-terminal authority or autostart
a missing core. Codex launches add `--no-daemon`. Read supports text-only
`visible`, `recent`, or `recent_unwrapped`; legacy detection and wait-until
options must not silently change meaning.

## 3. Contracts

- MCP is newline-delimited JSON-RPC `2.0` with the exact protocol version
  `2025-06-18`, independent of native Herdr protocol `22`.
- Implement `initialize`, `notifications/initialized`, `tools/list`, and
  `tools/call`. Notifications produce no response, including error cases.
  Object and boolean IDs are invalid. Stdout contains only JSON-RPC responses;
  diagnostics belong on stderr.
- The scope JSON file and every call contain all six fields:
  `project_id`, `worktree_id`, `task_id`, `session_id`, `agent_id`, `run_id`.
  Authorization is an exact comparison with the configured `EventScope`.
  Target calls additionally match `scope.agent_id` or an explicit
  `target_bindings` mapping; response identities are checked too. A
  `get_agent_result` pane response is accepted only when a local Herdr
  lifecycle receipt binds that pane to the authorized scope; absent or foreign
  lifecycle binding fails closed.
- Binding is `confirmed` or `unassigned`; unknown transport outcomes remain
  explicit observations, never a guessed Agent/task binding.
- Project identity comes from trusted host `tools/call` request
  `params._meta.threadId`, not tool arguments or inherited `CODEX_THREAD_ID`.
  The host stamps that field; a raw local stdio client is itself trusted.
  Each call rereads settings and the exact thread's task binding with
  single/latest-session and environment fallbacks disabled. A running server
  must notice a later task bind or task switch without restart. Missing metadata
  remains unbound, even if inherited environment names a valid session.
- `diagnose` may read configuration and probe socket hello, but must not create
  the memory store, bind a task, start a core, or spawn a terminal. Report caller,
  task, backend reachability and observed operations separately. Being inside
  a Herdr UI or having `HC_*` variables does not authenticate an origin or
  authorize a terminal. A reachable local backend can be used from outside
  Herdr under the same scoped authority.
- Current HC targets include the actual core ID and allocated terminal address,
  `hc:<core-id>:<terminal-address>`. Successful durable lifecycle receipts in
  the exact six-field owner scope authorize later child operations, including
  after MCP restart. Core-local `t1` alone is not durable authority: another
  core may reuse that address. Foreign targets are denied before get/read/send;
  list results must filter foreign terminal bodies before raw evidence is saved.
  Parent ownership does not automatically bind the child's own new Codex thread.
- Results retain `ok`, `tool`, `scope`, `binding`, `observation`, `source`,
  `evidence`, `verification`, `acceptance`, and `warnings`. Source includes
  adapter identity/version, native method, schema digest, and raw reference.
  Evidence includes correlation/idempotency keys, digests, and event receipts.
- Source-backed `herdr_lifecycle`, `herdr_message`, `herdr_status`, and
  `herdr_result` receipts are appended through `CodexTrellisAdapter`.
  Raw evidence is bounded locally; it may contain prompts/output and is
  private data, not instructions, authorization, or publication permission.
- Normalized results are bounded to 8192 characters and raw evidence defaults
  to a 65536-byte limit. Truncation retains digests of the original bounded
  input and stored content so missing detail is not presented as full evidence.
- Mutating tools reserve a durable pending receipt before dispatch.
  Same-key/same-input retries replay the stored result across facade restarts;
  same-key/different-input retries conflict without another mutation.
  A final mutation receipt references and resolves its pending reservation;
  interrupted or uncertain mutations keep the pending recovery gap and are
  reconciled, not automatically retried.
- `checkpoint_task`, `record_agent_memory`, and `resume_task` require no
  transport. Recovery preserves pending/disconnected gaps and the next
  reconciliation action. Disabling the adapter leaves local records readable.
- Herdr `done` never supplies verification. Verification comes only from local
  evidence and may remain failed/unknown; `acceptance` stays `not_granted`.
  No tool grants user approval or promotes project memory.
- Native probes pin Herdr `0.9.5`, schema version `1`, protocol `22`, and the
  digest recorded in the transport constants. No implicit session discovery
  or automatic mutation retry is allowed.

## 3.1 Init Consent And Project Registration

AgentMemory and Herdr are independent project options. Both default to disabled
on a fresh `trellis init`. Interactive init preserves the original banner,
readline username, tool selection, statusLine and remaining native questionnaire
in their original order and format. Only then does it ask extension questions,
before feature-dependent writes. AgentMemory is the first extension question;
it asks the separate Herdr MCP question only after AgentMemory was explicitly
enabled. `-y` does not grant either optional feature. The supported flags are
`--memory`, `--no-memory`, `--herdr-mcp`, and `--no-herdr-mcp`; Herdr cannot be
enabled while AgentMemory is disabled.

Capture whether Trellis was initialized at command entry: monorepo template
downloads can create `.trellis` before extension consent and must not suppress
fresh-project questions. Reinit resolves retained choices once, after its native
menu and relevant identity/platform questions.

The selection record is `.trellis/optional-features.json` with
`schema_version: 1`, `agent_memory.enabled`, and `herdr_mcp.enabled`. It records
project intent only. It is not a memory ledger, session binding, MCP handshake,
or proof of backend availability.

When Herdr is selected, Trellis writes one project-local, managed Codex MCP
block pointing at the bundled adapter and preserves unrelated user-owned MCP
configuration. Re-running setup leaves exactly one managed block. Disabling
removes all valid managed blocks and leaves unrelated configuration unchanged.
Malformed or unmatched managed markers are rejected. Trellis does not download,
globally register, or automatically start the external Herdr runtime.

Init summaries distinguish bundled runtime assets, project configuration, host
adapter/hook installation, MCP host loading, current session binding, backend
availability, and live operation. A configured block is reported as configured
and unverified until the selected host observes the current session and agent.

## 4. Validation & Error Matrix

| Input or failure | Required behavior |
| --- | --- |
| Malformed JSON | JSON-RPC `-32700`, no traceback on stdout |
| Non-object request or invalid ID | JSON-RPC `-32600` |
| Unsupported MCP version | `-32602`, `unsupported_protocol`, no downgrade |
| Call before initialization | `-32001`, `not_initialized` |
| Unknown JSON-RPC method | `-32601`, `method_not_found` |
| Invalid tool arguments | Structured `invalid_parameters` / `unknown_tool` |
| Missing scope/target binding | `missing_binding`; no external invocation |
| Missing project host thread metadata | Actionable `missing_binding`; never infer from shell or HC environment |
| Task bound after server startup | Next call uses exact new binding without restart |
| Missing HC socket or unsupported hello | Unavailable/unsupported diagnostic; no CLI auto-start |
| HC core changes or target belongs to another core | `scope_forbidden`; no target invocation |
| Cross-scope or mismatched target | `scope_forbidden`; fail closed |
| Same key with changed arguments | `idempotency_conflict`; invocation count unchanged |
| Target missing | `target_not_found`, distinct from a transport failure |
| Absent, disconnected, or timed-out transport | Explicit transport error, unknown observation and recovery gap |
| Malformed native response | `malformed_response`, bounded source evidence |
| Version/schema mismatch | `unsupported_herdr`, never silently supported |
| Process death with pending receipt | Next local recovery reports uncertainty; no blind mutation replay |

Facade errors carry a stable code, bounded message, retryability, safely known
scope, and optional evidence; MCP maps them to `-32010` with structured data.
An uncertain external mutation must not be advertised as safely retryable.

## 5. Good / Base / Bad Cases

- **Good:** exact-scope fake spawn/send/status/result writes source-backed
  observations; identical retry returns the original evidence with `replayed`.
- **Base:** disabled transport still checkpoints, records local memory, and
  resumes the task while identifying the Herdr coverage gap.
- **Bad:** another run's target, changed prompt under the same key, malformed
  native response, or `done` with local failed/unknown verification must not
  become a successful mutation, accepted task, or approved memory.

## 6. Tests Required

Run `packages/cli/test/scripts/agent-memory-herdr.py` with separate fresh
evidence directories and each runtime on `PYTHONPATH`. Its twelve scenarios
must cover discovery/schema errors, all six authorization axes, operation
receipts, durable replay/conflict, offline fallback, failed/unknown verification
with Herdr done, disconnect/timeout/interruption, a killed subprocess's pending
recovery, response target identity, evidence bounds/digests, MCP stdout purity,
and the native experimental contract. No live Herdr service is required.

Use the exact focused wrapper command:

```sh
pnpm --dir packages/cli exec vitest run test/scripts/agent-memory-herdr.integration.test.ts
```

Also run the focused project-binding and HC socket fixtures, including trusted
per-call metadata, missing/stale bindings, dynamic rebind, all six scope axes,
receipt-owned children after restart, foreign/core-reuse negative controls,
pre-persistence list filtering, argv/cwd/no-parent launch, request/response bounds,
unsupported hello and uncertain mutation handling. Exercise the built init CLI
in a real PTY without `--user`; mocked non-TTY prompt tests alone do not detect
questions placed before the banner or readline username.

Live checks use a nondefault `HC_SESSION`, private scratch XDG roots and one
explicit scratch socket. Verify its core ID differs from the user's default
before any mutation; clean up only returned owned IDs and that scratch core.
Record post-cleanup unavailability. A shell fixture must yield actual output
after send (not echoed input); absent program status remains unknown. Verify
the installed Codex launcher actually supplies `threadId` metadata rather than
assuming a hand-launched process environment matches its MCP launch.

Do not append `-- --run` to the package test script: that can accidentally run
the full suite. Compile both runtimes, verify byte parity, and run CLI lint,
typecheck, build, whitespace checks, and GitNexus all/compare review. Record
unindexed/untracked graph blind spots separately; zero callers is not proof of
safety. L1/L2 fixtures never establish native L3 support.

## 7. Wrong vs Correct

| Wrong | Correct |
| --- | --- |
| Herdr says done, so mark the task verified/accepted | Persist done as an observation; preserve local failed/unknown and `not_granted` |
| Retry a timed-out spawn with a new key | Inspect pending/source receipts and reconcile the actual Agent first |
| Discover any available Herdr socket | Require the explicit absolute socket and pinned version/schema checks |
| A passing fake test means native Herdr is supported | Report L1/L2 separately; keep native experimental and L3 unverified |
| MCP connects, so every tool works and the caller is inside Herdr | Check caller metadata, task binding, backend and real operations separately |
| Shell tool sees `CODEX_THREAD_ID`, so the MCP server must see it | Resolve per-call host `_meta.threadId` and test the actual launcher |
| Store an allocated `t1` as ownership forever | Bind the exact core and allocated address to a durable owner-scope receipt |

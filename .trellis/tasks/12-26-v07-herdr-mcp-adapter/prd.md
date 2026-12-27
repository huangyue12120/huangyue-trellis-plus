# v0.7 H1 optional Herdr MCP adapter

## Goal and user value

Provide an opt-in adapter that lets an Agent discover and use a stable set of
Herdr-facing MCP tools for Agent orchestration, while keeping Trellis's local
ledger, checkpoint, memory, and recovery paths authoritative. A project without
Herdr must retain the same usable core workflow; enabling the adapter must add
observable orchestration and evidence, not a second task state machine.

## Background and confirmed facts

- The roadmap H1 scope is explicitly optional and follows the v0.3
  multi-Agent handoff and scoped-memory work.
- The current runtime already provides `EventScope` with the six required
  fields (`project_id`, `worktree_id`, `task_id`, `session_id`, `agent_id`,
  `run_id`), `EventEnvelope`/`SourceRef`/`Coverage`, `MemoryStore`, atomic
  checkpoints, recovery views, and `CodexTrellisAdapter`.
- The current CLI already has a local channel runtime and lifecycle/message
  JSONL observations; this task must reuse those semantics rather than create a
  competing Trellis task or channel state machine.
- Local research captured Herdr `0.9.5` native API schema
  `.local-artifacts/v07-h1/herdr-0.9.5-api.schema.json`, protocol `22`,
  schema version `1`, and native methods `agent.list`, `agent.get`,
  `agent.read`, `agent.start`, and `agent.prompt`. The request/response
  contracts and schema digest are recorded with the task research.
- No real Herdr host or production Agent workload is a general milestone gate.
  L1/L2 contract and fault-injection evidence is required; L3 is required only
  if this task makes a real-Herdr support claim.

## In scope

1. Define and implement a versioned, opt-in Herdr adapter boundary with:
   - a deterministic in-memory/fake transport for L1/L2 tests;
   - a newline-delimited JSON-RPC stdio MCP facade whose stdout contains only
     valid protocol responses and whose diagnostics go to stderr;
   - an optional native Herdr CLI transport behind explicit configuration,
     documented as experimental unless L3 evidence is collected.
2. Expose these stable MCP tool names and validated contracts:
   `spawn_agent`, `list_active_agents`, `send_to_agent`,
   `get_agent_status`, `get_agent_result`, `checkpoint_task`,
   `record_agent_memory`, and `resume_task`.
3. Require every operation to carry or derive an authorized six-field scope.
   Reject missing bindings, cross-project/worktree/task/session/agent/run
   mismatches, malformed parameters, and unauthorized mutation before calling a
   transport.
4. Translate Herdr start/prompt/list/get/read observations into local
   lifecycle, message, status, and result events with:
   - a `SourceRef` naming Herdr, adapter version, method, and schema digest;
   - raw request/response or stable evidence references without leaking
     unbounded output into the MCP response;
   - correlation and idempotency metadata sufficient to reconcile retries.
5. Preserve local-only operation when Herdr is unavailable:
   `checkpoint_task`, `record_agent_memory`, and `resume_task` must use the
   existing Trellis runtime and remain usable without a transport connection.
6. Make retry and failure behavior explicit:
   identical idempotent retries return the original observation, conflicting
   retries fail closed, missing target/binding is reported distinctly, and
   disconnect/process interruption leaves a recoverable unknown observation
   rather than a fabricated success.
7. Keep Herdr `done` separate from business verification, Trellis verification,
   task acceptance, user approval, and memory promotion. A fixture where Herdr
   reports `done` while business verification is `failed` or `unknown` must
   remain failed/unknown in the returned evidence and recovery view.
8. Add focused L1/L2 tests and reproducible evidence for discovery, parameter
   validation, authorization, fake transport operations, idempotency/conflict,
   missing binding, disconnect/interruption, malformed JSON-RPC, unsupported
   protocol, stdout purity, local fallback, and the `done` negative case.

## Out of scope

- Making Herdr a required dependency or changing the no-Herdr Trellis path.
- Replacing `MemoryStore`, `CodexTrellisAdapter`, Trellis channel buckets,
  `task.py` state, or existing verification/acceptance semantics.
- Claiming broad real-Herdr, cross-platform, production, or real business
  workload support without separate L3 evidence.
- Treating a Herdr lifecycle status as business-test success, Trellis
  verification, task acceptance, user approval, or automatic memory promotion.
- Adding a second task state machine, automatic user authorization, global
  configuration writes, or private-memory/network publication.
- Publishing, pushing, committing inherited workspace changes, or cleaning
  unrelated dirty/untracked files.

## Requirements

### R1. Stable tool and transport contract

- `tools/list` exposes exactly the supported H1 tools with JSON Schemas for
  required scope, operation arguments, bounded output, and explicit errors.
- `tools/call` uses one fixed MCP protocol handshake/version and rejects an
  unsupported version instead of silently downgrading or mixing protocol
  generations.
- The adapter has a transport-neutral interface; fake/in-memory transport is
  deterministic and the native Herdr transport maps only to the researched
  `0.9.5` API contract.

### R2. Scope and authorization

- Every observation and mutation retains all six scope fields and a binding
  status (`confirmed`, `unassigned`, or `unknown`).
- Configured scope authorization is fail-closed. A request cannot read or
  mutate another project, worktree, task, session, Agent, or run.
- Missing task/Agent/run binding is a first-class error/observation with a
  recovery remedy; it cannot be silently attributed to a default scope.

### R3. Source-backed observation

- Each Herdr-derived record retains source adapter identity/version, native
  method, schema digest, correlation/idempotency key, and a bounded raw-evidence
  reference.
- Lifecycle, message, status, and result observations are append-only local
  facts and remain distinguishable from derived checkpoints and semantic
  memory.
- Evidence references are safe to inspect and do not turn external content
  into instructions or authorization.

### R4. Failure, retry, and recovery

- Same-key/same-input retries are idempotent; same-key/different-input retries
  report a conflict without issuing a second mutation.
- Transport disconnect, timeout, malformed response, and process interruption
  produce an explicit unknown/error observation and preserve local recovery.
- Local checkpoint, record, and resume work while the transport is absent or
  failed; recovery output names the gap and first reconciliation action.

### R5. Verification and acceptance separation

- `done`, `idle`, `working`, `blocked`, and `unknown` are observations only.
- Business verification and Trellis acceptance are represented by existing
  local verification/checkpoint semantics; adapter responses cannot mark them
  passed.
- A Herdr `done` + business `failed`/`unknown` fixture is visible as failed or
  unknown in both the tool result and persisted evidence.

### R6. Optional support matrix and safety

- Documentation labels fake/L1-L2, native-transport experimental, and real-L3
  support separately.
- Diagnostics and errors are written to stderr; MCP stdout remains parseable
  newline-delimited JSON-RPC.
- The adapter is disabled by default and can be removed/ignored without
  invalidating existing local events or checkpoints.

## Acceptance criteria

- [ ] `tools/list` returns all eight stable tools with deterministic schemas;
  malformed calls, unknown tools, missing scope, and unsupported protocol are
  rejected with stable structured errors.
- [ ] Fake transport tests cover spawn/list/send/status/result and persist
  lifecycle/message/status/result observations with all six scope fields and
  Herdr source/evidence references.
- [ ] Scope tests reject cross-scope reads/writes, missing binding, and
  unauthorized mutation before the transport is called.
- [ ] Identical idempotent retries replay the original result; conflicting
  retries fail without a second mutation; target-not-found is distinct from
  transport failure.
- [ ] Disconnect and process-interruption fixtures leave an explicit
  unknown/recovery gap, and a subsequent local `checkpoint_task`,
  `record_agent_memory`, and `resume_task` succeeds without Herdr.
- [ ] A Herdr `done` observation combined with business verification
  `failed`/`unknown` never reports verification or task acceptance as passed.
- [ ] JSON-RPC malformed input and unsupported handshake cases produce valid
  error responses; stdout has no logs, tracebacks, or non-JSON lines.
- [ ] Focused Python tests/compile checks and relevant CLI tests pass; bundled
  runtime templates remain synchronized; evidence is reproducible from a
  temporary directory and clearly labels L1/L2 versus experimental/unknown.
- [ ] GitNexus pre-edit impact and post-edit `detect-changes --scope all`
  results are recorded; inherited unrelated dirty/untracked paths are not
  included in the v0.7 change set.

## Key decisions

- JSONL events and existing Trellis checkpoints remain the local authority;
  Herdr is an optional orchestration and observation source.
- The adapter is transport-neutral and uses a deterministic fake for required
  evidence. The native Herdr Unix-socket path is opt-in/experimental until real L3
  evidence exists.
- Every tool is scope-aware, source-backed, and fail-closed; no implicit global
  Agent or task binding is permitted.
- Herdr lifecycle completion never implies verification, acceptance, approval,
  or memory promotion.

## Risks and deferred items

- The native Herdr process may change independently of the recorded `0.9.5`
  schema; version/digest mismatch must remain an explicit unsupported state.
- Real host loading, permissions, process supervision, and cross-platform
  behavior remain unknown unless a separate L3 run is authorized and recorded.
- MCP clients differ in handshake details; the implementation will support one
  fixed protocol version and fail closed for all others.
- Existing inherited workspace changes make broad full-suite results noisy;
  focused tests and an explicit GitNexus change review are the release evidence.

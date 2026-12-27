# v0.7 H1 technical design

## Boundary and authority

The H1 adapter is a boundary around the existing local runtime. It does not
own Trellis task status, channel thread state, verification state, acceptance,
approval, or memory promotion. `MemoryStore` remains the append-only local
authority and checkpoints/recovery views remain replaceable derived views.
`CodexTrellisAdapter` remains the only writer used to construct scoped,
source-backed observations.

The implementation is split into three layers:

1. **Contract layer** — immutable scope, tool schemas, stable error codes,
   source/evidence metadata, and transport-neutral request/response types.
2. **Transport layer** — a deterministic fake transport for L1/L2 and an
   optional native Herdr `0.9.5` Unix-socket transport. Transports perform no local
   memory writes.
3. **Facade layer** — MCP newline-delimited JSON-RPC handling, authorization,
   idempotency/conflict checks, observation persistence, and local fallback.

The same Python modules are shipped from `.trellis/scripts/agent_memory/` and
`packages/cli/src/templates/trellis/scripts/agent_memory/`. A thin CLI entry
point may invoke the facade, but it must not introduce another state store.

## Scope and authorization

Every public call has a normalized `EventScope`:

```text
project_id, worktree_id, task_id, session_id, agent_id, run_id
```

The facade receives an explicit scope object for all Herdr calls. For local
fallback calls it may resolve the current Trellis binding, but the resolved
scope is included in the returned envelope. A configured authorization policy
contains allowed values or exact bindings for each field. Missing, reserved,
malformed, or cross-scope values fail before transport invocation. An
unassigned task uses the existing `__unassigned__` semantics and records a
binding gap; it is never silently converted into a task chosen by the
adapter.

## Tool contracts

The facade publishes eight tools:

| Tool | Herdr/native action | Local authority |
| --- | --- | --- |
| `spawn_agent` | `agent.start` | observation + lifecycle event |
| `list_active_agents` | `agent.list` | observation |
| `send_to_agent` | `agent.prompt` | message observation |
| `get_agent_status` | `agent.get` | status observation |
| `get_agent_result` | `agent.read` | result observation |
| `checkpoint_task` | none required | existing checkpoint writer |
| `record_agent_memory` | none required | existing scoped capture |
| `resume_task` | none required | existing recovery view |

Each request includes `scope`; mutation-like calls also include an
`idempotency_key`. `spawn_agent` carries Herdr's `name`, `kind`, `pane_id`, and
optional bounded `args`/`timeout_ms`. `send_to_agent` carries `target`, `text`,
and optional bounded wait options. `get_agent_result` carries `target` and a
validated read `source` (with optional `format`, `lines`, and `strip_ansi`).
Local calls accept only the existing checkpoint/memory/recovery fields and
reject unknown fields rather than passing them through.

Tool results use a stable envelope:

```json
{
  "ok": true,
  "tool": "get_agent_status",
  "scope": { "...six fields..." },
  "observation": { "...bounded normalized result..." },
  "source": { "adapter_id": "herdr", "adapter_version": "...",
              "event_name": "agent.get", "schema_digest": "..." },
  "evidence": { "event_id": "...", "raw_ref": "...", "correlation_id": "..." },
  "verification": "unknown",
  "acceptance": "not_granted",
  "warnings": []
}
```

Errors retain `code`, `message`, `retryable`, `scope` (when safely known), and
an optional evidence reference. They never include an unbounded native response.

## MCP stdio protocol

The server reads one JSON object per line from stdin and emits one JSON-RPC
object per response line on stdout. The implementation selects one exact MCP
protocol version constant (the supported 2025 protocol revision recorded in
the module and tests) and rejects all other `initialize.params.protocolVersion`
values. It implements `initialize`, `notifications/initialized`,
`tools/list`, and `tools/call`; unknown methods return JSON-RPC errors. Startup,
transport stderr, and trace diagnostics are written only to stderr. A
malformed line returns a parse/invalid-request error when an id is available
and never prints a traceback to stdout.

The facade does not mix Herdr protocol `22` with MCP protocol negotiation:
Herdr's native schema/version is metadata for the transport, while MCP
handshake is a separate fixed contract.

## Native Herdr transport

The native transport probes the configured `herdr` executable for version and
schema, then sends newline-delimited JSON requests through an explicitly
configured absolute AF_UNIX socket. It does not discover sessions, launch a
Herdr service, or treat CLI stdin as an RPC endpoint. It validates the recorded
schema digest/version before use and maps:

- `spawn_agent` → `agent.start` (`name`, `kind`, `pane_id`, optional `args`,
  `timeout_ms`);
- `send_to_agent` → `agent.prompt` (`target`, `text`, optional wait);
- `list_active_agents` → `agent.list`;
- `get_agent_status` → `agent.get`;
- `get_agent_result` → `agent.read` (`target`, `source`, optional read fields).

Native errors retain Herdr's request id and `{code, message}` as raw evidence.
Protocol/schema mismatch, missing executable, non-zero exit, timeout, malformed
JSON, and EOF are explicit transport errors. The adapter does not retry a
mutation after an uncertain process interruption unless the idempotency record
proves the original request was durably accepted.

The fake transport implements the same interface and deterministic state
transitions, can inject each failure class, and records invocation counts so
tests can prove conflict retries do not call the transport twice.

## Observation and evidence flow

For each successful or failed transport operation, the facade builds a
`SourceRef` containing adapter id/version, native method, and schema digest.
`CodexTrellisAdapter.capture_receipt` writes a scoped event whose payload
contains the normalized observation, operation kind (`lifecycle`, `message`,
`status`, or `result`), correlation/idempotency key, bounded raw evidence
reference, and transport outcome. The raw request/response is stored only in
the configured local evidence area with a digest and size limit; the event
remains useful if the raw body is unavailable.

Local checkpoint/memory/recovery operations continue through the existing
adapter/store APIs. `resume_task` renders the existing recovery view and adds a
transport gap when Herdr is disconnected or unavailable. It never treats a
Herdr status as a checkpoint or verification result.

## Idempotency, conflicts, and failures

The facade uses the existing event ledger for durable pending and outcome
receipts, including across facade/process restarts. A key is bound to a
canonical request digest:

- same key + same digest → return the original envelope and mark `replayed`;
- same key + different digest → `idempotency_conflict`, no transport call;
- missing key on a mutation → `idempotency_required`;
- read retries may use a generated correlation key but never mutate.

Target-not-found, missing binding, authorization denial, schema/protocol
mismatch, disconnect, timeout, interruption, and malformed native response use
distinct stable error codes. An uncertain mutation persists an `unknown`
observation and a recovery gap before returning the error. A later checkpoint
or resume can reconcile the exact scope and evidence; it cannot invent a
success.

## Verification separation

The adapter records Herdr status/result as observations. The normalized result
always includes `verification="unknown"` and `acceptance="not_granted"` unless
an existing local verification record explicitly supplies a different
already-authorized fact. A fixture that reports Herdr `done` while local
business verification is `failed` or `unknown` preserves that local state and
returns `done` only under `observation.status`; no task or memory state is
promoted.

## Optional support matrix and rollout

| Layer | Evidence | Claim |
| --- | --- | --- |
| L1 | contract/unit tests and fake transport | supported local adapter contract |
| L2 | temporary directory, stdio subprocess, fault injection | supported local integration path |
| L3 | minimal isolated Herdr `0.9.5` process with source/version capture | only then may native Herdr support be claimed |

Default configuration leaves the adapter off. Enabling it is explicit and
diagnostics report `disabled`, `fake-l1-l2`, `native-experimental`, or
`native-l3-verified`. Removing or disabling it leaves existing JSONL events and
checkpoints readable.

## Rollback and safety

New adapter files are additive. If a transport or facade fails, disable the
opt-in entry and use the existing CLI/runtime paths. No migration rewrites
historical events. Any evidence directory is bounded, local, and excluded from
user protected data and publication paths. The implementation must preserve
stdout purity and must not log secrets, full prompts, or unbounded Herdr output.

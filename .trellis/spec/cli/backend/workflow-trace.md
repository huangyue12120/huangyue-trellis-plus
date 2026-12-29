# Workflow Trace

## Scenario: Opt-in workflow observability

### 1. Scope / Trigger

- Trigger: adding or changing the shared Python/JavaScript workflow trace,
  hook/task/memory boundaries, release evidence, or the normal-mode rollback
  path.
- Tracing is a debugging aid. It is disabled by default, independent of
  durable memory, and must never become a release or workflow success gate.

### 2. Signatures

- Python module: `agent_memory.workflow_trace`
  - `WorkflowTrace.from_environment()`
  - `TraceSpan(component, operation, ...)`
  - `trace_report(store, run_id)`
  - subcommands `enable`, `disable`, `status`, `report`, `cleanup`, and `run`.
- JavaScript module: `opencode/lib/workflow-trace.js`
  - `emitWorkflowTrace(options)`
- Environment contract:
  `AGENT_MEMORY_TRACE`, `AGENT_MEMORY_TRACE_STORE`,
  `AGENT_MEMORY_TRACE_RUN_ID`, and optional parent/scope identifiers.

### 3. Contracts

- The store must be outside the worktree; trace files cannot enter Git or npm
  tarballs.
- The config is a single owner-owned file; each run is one UUID directory
  containing only `events.jsonl`.
- Event data is body-free: schema, run/event IDs, parent ID, timestamp,
  sequence, component, operation, kind, status, bounded duration/attempt,
  scope hashes, input/output hashes, reason, source, and an explicit
  body-free marker. It never stores prompts, credentials, tokens, memory
  bodies, task contents, or other raw values.
- Limits are 1 MiB per run, 20 runs, and 4 KiB per encoded event.
- Terminal states are `passed`, `failed`, `skipped`, `not_triggered`,
  `not_delivered`, or `unknown`; started spans without a terminal become
  `unknown` with `missing_terminal`.
- Repository-owned boundaries are `observed` or `synthetic`. Host events that
  cannot be observed are `host_unavailable`, not inferred successes.
- Reports declare `repository_boundaries_only` and list host gaps and
  limitations.

### 4. Validation & Error Matrix

- Trace disabled or missing store -> emit no event; normal commands continue.
- Store inside the worktree -> reject.
- Symlink, non-regular file, busy directory, malformed JSON, unsupported
  schema, or invalid UUID -> reject or report `unknown`; never repair private
  data silently.
- Oversized event/run or too many runs -> drop new events without deleting
  durable memory.
- Missing/malformed terminal -> report `unknown`/`missing_terminal`.

### 5. Good/Base/Bad Cases

- Good: enable tracing, run a repository-owned workflow, report observed and
  host-unavailable boundaries, disable, then optionally clean old runs.
- Base: tracing remains disabled and normal commands emit no trace events.
- Bad: a host adapter or compaction boundary is reported as passed because a
  synthetic harness succeeded, or a trace is stored under `.trellis/`.

### 6. Tests Required

- Unit tests cover configuration validation, external-store enforcement,
  event schema/redaction, size/run limits, parent correlation, malformed
  traces, report outcomes, cleanup retention, and disable behavior.
- Integration tests run the Python and JavaScript twins from an external
  store and verify normal-mode behavior after disable/cleanup.
- Candidate evidence must enumerate every registered scenario as `passed`,
  `failed`, or `unknown`; unavailable host events remain explicit gaps.

### 7. Wrong vs Correct

#### Wrong

```javascript
emitWorkflowTrace({ component: "skill", input_value: prompt, status: "passed" })
```

#### Correct

```javascript
emitWorkflowTrace({
  component: "skill",
  operation: "skill.invoke",
  status: "not_delivered",
  source: "host_unavailable",
  input_hash: hash(safeMetadata),
})
```

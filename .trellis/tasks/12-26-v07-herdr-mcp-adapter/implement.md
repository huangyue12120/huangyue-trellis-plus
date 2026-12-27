# v0.7 H1 implementation plan

## Preconditions and gates

- Keep the current `v0.7-dev` branch and all inherited dirty/untracked paths;
  do not reset, stash, clean, commit, push, or publish them.
- Confirm the task artifacts and Herdr schema digest before implementation.
- Run exact GitNexus impact for every runtime/CLI symbol that will be edited.
  Treat `HIGH`, `CRITICAL`, `UNKNOWN`, `partial`, or `truncated` results as
  review items, not as permission to skip text/caller checks.
- Activate the task only after the final planning summary is explicitly
  approved, then run `task.py start v07-herdr-mcp-adapter`.

## Ordered implementation checklist

1. Add transport-neutral Herdr contracts, fixed MCP protocol constant, stable
   tool schemas, scope authorization, error codes, bounded evidence helpers,
   and deterministic fake transport under the local AgentMemory runtime.
2. Add facade dispatch for `tools/list`, `tools/call`, JSON-RPC handshake,
   stdout/stderr discipline, idempotency/conflict handling, observation
   persistence, and local fallback calls. Reuse `CodexTrellisAdapter` and
   `MemoryStore`; do not create a second task/channel state machine.
3. Add the opt-in native Herdr `0.9.5` Unix-socket transport with schema/version/digest
   validation, request mapping, bounded read options, and explicit process/
   disconnect/error behavior. Keep it experimental unless L3 evidence is
   actually collected.
4. Mirror changed Python runtime files into
   `packages/cli/src/templates/trellis/scripts/agent_memory/` and add only the
   smallest CLI/template entry needed to launch the opt-in stdio facade.
5. Add focused L1/L2 fixtures/tests for tool discovery, schema validation,
   scope authorization, fake operations, source/evidence persistence,
   idempotent replay/conflict, missing binding, disconnect/interruption,
   local no-Herdr checkpoint/record/resume, malformed JSON-RPC, unsupported
   protocol, stdout purity, and Herdr-done/business-failed-or-unknown.
6. Add support-matrix/evidence documentation and a reproducible temporary
   directory runner. Do not state L3/native support unless a separate
   isolated Herdr run supplies the required version and raw evidence.

## Validation commands

Run the narrowest relevant checks first, then broaden:

```bash
PYTHONPATH=.trellis/scripts python3 packages/cli/test/scripts/agent-memory-herdr.py \
  --evidence-dir /tmp/v07-herdr-source-fresh
PYTHONPATH=packages/cli/src/templates/trellis/scripts \
  python3 packages/cli/test/scripts/agent-memory-herdr.py \
  --evidence-dir /tmp/v07-herdr-template-fresh
python3 -m compileall -q .trellis/scripts/agent_memory \
  packages/cli/src/templates/trellis/scripts/agent_memory
pnpm --dir packages/cli exec vitest run test/scripts/agent-memory-herdr.integration.test.ts
pnpm --dir packages/cli lint
pnpm --dir packages/cli typecheck
pnpm --dir packages/cli build
node .gitnexus/run.cjs detect-changes --scope all --repo .
node .gitnexus/run.cjs detect-changes --scope compare --base-ref main --repo .
```

Use fresh, non-existing evidence directories for every fixture run. Full CLI
tests are optional evidence when inherited dirty changes make
the result non-isolating; any failure must be classified rather than fixed
outside this task.

## Risky files and rollback points

- `.trellis/scripts/agent_memory/{contracts,adapters,runtime,__main__}.py` and
  their template copies are shared runtime paths. Before editing a symbol, run
  GitNexus impact and retain a focused regression baseline.
- Any new CLI command/entry can affect packaging and template manifests. Keep
  it additive and verify `copy-templates`, build, and bundled parity.
- MCP stdout handling is a protocol boundary. Use subprocess fixtures to
  capture raw stdout/stderr and fail if a traceback/log line is emitted.
- Native process interruption is intentionally ambiguous. Persist the
  unknown observation before returning and test that local resume still works.

If the adapter introduces a regression, disable the opt-in facade and revert
only the new H1 files/entry points in a patch; never restore or overwrite the
inherited dirty baseline. Existing event/checkpoint files must remain readable
after the rollback.

## Completion gates

- Review focused test output and evidence artifacts against every PRD
  acceptance criterion.
- Run GitNexus `detect-changes --scope all` again after all edits and inspect
  affected processes/risk; rerun if output is partial/truncated.
- Update the applicable spec only if a durable new coding/operational rule was
  discovered.
- Do not commit inherited unrelated changes. Leave the task in the existing
  local workflow for the user to review; do not push or publish.

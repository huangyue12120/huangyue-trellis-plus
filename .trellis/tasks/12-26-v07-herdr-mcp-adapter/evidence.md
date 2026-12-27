# v0.7 H1 evidence and support matrix

Recorded on 2026-12-27 from branch `v0.7-dev` at baseline commit
`374ad4b6`.

## Support matrix

| Layer | Status | Evidence | Boundary |
| --- | --- | --- | --- |
| L1 | Supported | Deterministic `FakeHerdrTransport` and focused fixture scenarios | Local contract and fault behavior only |
| L2 | Supported | Newline-delimited MCP subprocess fixture, temporary stores, replay, interruption, and bounded evidence | Local integration path only |
| Native Herdr | Experimental | Pinned Herdr `0.9.5` schema/protocol validation and explicit absolute-socket transport contract | No production host or live Herdr claim |
| L3 real Herdr | Not verified | No real Herdr host or workload was available or required | Must not be described as supported |

Herdr lifecycle status remains an observation. `done` does not grant
verification, acceptance, approval, or memory promotion. Local ledger,
checkpoint, and recovery state remain authoritative.

## Reproducible fixture evidence

Both source and bundled template runtimes passed all twelve scenarios:

- `baseline-tools-and-jsonrpc`
- `scope-and-authorization`
- `parameter-validation`
- `source-evidence-and-durable-replay`
- `offline-memory-and-done-negative`
- `disconnect-timeout-interruption-recovery`
- `subprocess-interruption-pending-recovery`
- `response-target-binding`
- `successful-mutation-pending-resolution`
- `bounded-evidence-digests`
- `mcp-subprocess-protocol-purity`
- `native-experimental-contract`

The original baseline summaries remain locally at:

- `.local-artifacts/v07-h1/evidence-source-final-result.json`
- `.local-artifacts/v07-h1/evidence-source-final/`
- `.local-artifacts/v07-h1/evidence-template-final-result.json`
- `.local-artifacts/v07-h1/evidence-template-final/`

The boundary-regression rerun is retained at:

- `.local-artifacts/v07-h1/evidence-source-boundary-final/summary.json`
- `.local-artifacts/v07-h1/evidence-source-boundary-final/`
- `.local-artifacts/v07-h1/evidence-template-boundary-final/summary.json`
- `.local-artifacts/v07-h1/evidence-template-boundary-final/`

Re-run from the repository root with fresh (non-existing) evidence paths:

```bash
SOURCE_EVIDENCE="$(mktemp -u /tmp/v07-herdr-source.XXXXXX)"
PYTHONPATH=.trellis/scripts \
  python3 packages/cli/test/scripts/agent-memory-herdr.py \
  --evidence-dir "$SOURCE_EVIDENCE"

TEMPLATE_EVIDENCE="$(mktemp -u /tmp/v07-herdr-template.XXXXXX)"
PYTHONPATH=packages/cli/src/templates/trellis/scripts \
  python3 packages/cli/test/scripts/agent-memory-herdr.py \
  --evidence-dir "$TEMPLATE_EVIDENCE"
```

## Quality gates

Passed:

- `python3 -m compileall -q .trellis/scripts/agent_memory packages/cli/src/templates/trellis/scripts/agent_memory`
- `pnpm --dir packages/cli exec vitest run test/scripts/agent-memory-herdr.integration.test.ts`
- `pnpm --dir packages/cli lint`
- `pnpm --dir packages/cli typecheck`
- `pnpm --dir packages/cli build`
- `git diff --check`
- source/template byte parity for all three Herdr runtime files

The Vitest command was run outside the sandbox because its fixture starts a
Python subprocess; the sandbox-only run failed with `spawnSync python3 EPERM`.
The direct focused run passed both source and template tests.

## Graph review

Pre-edit GitNexus impact for `McpStdioServer` was exact and LOW risk, with
`herdr_mcp.py` as the sole direct importer. The method-qualified lookup was
not indexed (`UNKNOWN`/not found), so the source and template text callers
were confirmed before editing.

Post-edit `detect-changes --scope all` and
`detect-changes --scope compare --base-ref main` both completed without
`partial` or `truncated` output. Each reported 19 files, 31 symbols, two
affected flows, and medium aggregate risk. The listed changes are dominated by
inherited dirty documentation/runtime paths; detailed logs are retained at
`.local-artifacts/v07-h1/detect-changes-all-final.log` and
`.local-artifacts/v07-h1/detect-changes-compare-main-final.log`.

# H1 validation record

Date: 2026-12-27

## Implementation boundary

- Added the transport-neutral Herdr facade, fake transport, native
  `0.9.5` experimental transport, and fixed MCP `2025-06-18` JSON-RPC stdio
  boundary under both the source runtime and bundled template runtime.
- The local `MemoryStore`, checkpoints, recovery view, and
  `CodexTrellisAdapter` remain authoritative.
- JSON-RPC notifications are silent, object and boolean request IDs are
  rejected with `-32600`, and protocol diagnostics never enter stdout.

## Reproducible results

The source and template fixture runners each passed all twelve scenarios. The
full JSON summaries and raw bounded evidence are in the baseline directories
`.local-artifacts/v07-h1/evidence-source-final/` and
`.local-artifacts/v07-h1/evidence-template-final/`; the boundary-regression
rerun is in `.local-artifacts/v07-h1/evidence-source-boundary-final/` and
`.local-artifacts/v07-h1/evidence-template-boundary-final/`.

The boundary regression additions explicitly reject a result pane without a
recorded local Herdr lifecycle binding and verify that successful idempotent
mutations clear their pending recovery receipts.

Passed quality gates:

```text
python3 -m compileall -q .trellis/scripts/agent_memory packages/cli/src/templates/trellis/scripts/agent_memory
pnpm --dir packages/cli exec vitest run test/scripts/agent-memory-herdr.integration.test.ts
pnpm --dir packages/cli lint
pnpm --dir packages/cli typecheck
pnpm --dir packages/cli build
git diff --check
```

The focused Vitest run passed both source and template tests. A prior
package-script invocation expanded to the full suite and exposed unrelated
inherited failures; it was interrupted rather than used as H1 evidence.

## Support claims

- L1 fake/local contract: supported.
- L2 local subprocess and fault-injection integration: supported.
- Native Herdr transport: `native-experimental` only.
- Real Herdr L3 host/workload: not verified and not claimed.

## Graph review

`McpStdioServer` exact upstream impact was LOW and identified
`herdr_mcp.py` as the direct importer. The method-qualified graph lookup was
unavailable in the stale index, so text callers in both source and template
copies were confirmed before editing. Final all-scope and `main`-comparison
`detect-changes` checks completed without partial/truncated output; both found
19 files, 31 symbols, two affected flows, and medium aggregate risk from the
inherited dirty workspace. Logs are retained under
`.local-artifacts/v07-h1/detect-changes-*-final.log`.

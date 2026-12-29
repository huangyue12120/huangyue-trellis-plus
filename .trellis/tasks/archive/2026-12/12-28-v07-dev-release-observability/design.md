# Technical Design

## 1. Boundaries and non-goals

The change has two cooperating boundaries:

1. **Release boundary:** turn the existing CLI/core pair into a dated `dev`
   candidate without weakening formal artifact, source, manifest, integrity,
   or OIDC gates.
2. **Workflow boundary:** add a shared, opt-in trace contract around the
   existing hook/runtime and template logging paths. The trace explains what
   the local runtime observed; it does not manufacture host-level evidence.

The implementation must not fold `.trellis/` task data, journals, memory
stores, runtime databases, or candidate evidence into the npm package.

## 2. Release identity and state machine

### 2.1 Canonical version

The release planner accepts an explicit date or derives the date once from the
project release timezone (`Asia/Shanghai`) at the start of planning. It
validates:

```text
0.7.0-dev.(?<date>[0-9]{8}).(?<sequence>[1-9][0-9]*)
```

The sequence is the smallest positive integer not already represented by a
matching local/remote tag or either package version on the registry. Conflicting
registry answers, a missing date, a non-integer sequence, or a date mismatch
between requested and derived values is a hard error. The selected version is
written to both package manifests and the exact product migration manifest
before any tag or publication side effect.

### 2.2 Ref and tag rules

- A dev candidate may be cut only from `v0.7-dev` (or the single configured
  equivalent stored in the release script, not an arbitrary topic branch).
- The tag must be exactly `v${version}` and point to the source commit used for
  artifacts.
- The dev workflow replaces only the stable `origin/main` ancestry assertion;
  it still requires a clean source checkout, matching package versions, exact
  manifest continuity, and verified source/artifact correspondence.
- Stable, beta, rc, and alpha behavior remains unchanged.

### 2.3 npm publication and idempotence

`computeNpmTag` maps the `-dev.` prerelease to `dev`, and every publish command
passes the registry and dist-tag explicitly. The plan checks both packages
before publishing:

- neither version exists: publish core then CLI from the verified tarballs;
- both versions exist with matching integrity and `dev` visibility: record a
  no-op reuse;
- only one exists, or any metadata/integrity/tag differs: fail closed and
  require manual inspection;
- `latest` must be read before and after the run and remain unchanged.

The GitHub workflow receives a dev-specific tag/ref branch in a narrow
conditional job path. It continues to use OIDC Trusted Publishing and
publishes the exact artifact already verified by the artifact job. No local
credential or direct `npm publish` shortcut is introduced.

### 2.4 Rollback

Rollback is an installation operation, not an unpublish operation:

1. record the last known-good exact package pair and local trace digest;
2. install the prior exact pair (or the previously approved channel version)
   into the isolated project;
3. disable debug mode and remove or retain traces according to the retention
   policy;
4. rerun the normal-mode smoke suite and verify `latest` and the `dev` tag
   have not been changed accidentally.

Moving the `dev` dist-tag to another already verified version, deleting a bad
   local trace, or changing GitHub/npm state requires explicit release
   authorization. Unpublishing is never part of the automated rollback.

## 3. Workflow trace contract

### 3.1 Storage and correlation

Debug traces live outside the repository, under the configured
AgentMemory-local store in a `workflow-traces/<run-id>/` directory. A run
creates one random `run_id` and carries it through hooks, task commands,
templates, and child agents. Existing invocation IDs remain useful as
per-event IDs; `parent_event_id` and `correlation_id` reconstruct ordering.

The trace writer is shared by Python runtime code and JavaScript templates via
the smallest stable file/JSONL boundary. Existing hook diagnostics remain
backward-compatible; the workflow trace may reference their file path and
digest instead of duplicating event bodies.

### 3.2 Event schema

Each JSONL event contains only bounded metadata:

```json
{
  "schema_version": 1,
  "run_id": "uuid",
  "event_id": "uuid",
  "parent_event_id": "uuid|null",
  "timestamp": "UTC ISO-8601",
  "component": "hook|skill|tool|agent|compact|memory|checkpoint|recovery|release",
  "operation": "stable-name",
  "status": "started|passed|failed|skipped|not_triggered|not_delivered|unknown",
  "duration_ms": 0,
  "attempt": 1,
  "scope_hashes": {"project": "...", "worktree": "...", "task": "...", "session": "..."},
  "input_hash": "...",
  "output_hash": "...",
  "reason_code": "stable-code",
  "source": "observed|synthetic|host_unavailable",
  "artifact_refs": ["relative-local-path-or-digest"],
  "redaction": "body_free"
}
```

`started` and terminal events share the same event key; a missing terminal is
reported as `unknown`. Timeout, retry, or persistence loss is represented by a
reason code and not by a fabricated success. Raw prompts, command bodies,
tokens, credentials, memory contents, absolute private paths, and arbitrary
stack traces are excluded. Error type and a stable redacted reason are enough
for the candidate report.

### 3.3 Coverage matrix

The candidate registers at least these scenario families:

| Area | Required observations |
| --- | --- |
| Task lifecycle | create/bind/start, status transitions, archive gate |
| Hooks | binding, capture, persisted, snapshot, checkpoint, deferred, complete/failed |
| Skills | selected skill, invocation boundary, completion, skipped/not-delivered |
| Tools/agents | parent-child correlation, tool start/end, retry, timeout |
| Compaction | pre/post compact, source, output hash, missing host event |
| Memory | capture, durable append, semantic replay/organization, backlog |
| Checkpoint/resume | checkpoint write, resume source, stale/missing source |
| Recovery | attempted, output state/hash, authority or unknown boundary |
| Release | version/tag/ref, build, pack, archive, integrity, registry plan |

Host-visible events that cannot be intercepted receive an explicit
`host_unavailable`/`unknown` event and appear as a limitation in the report.

### 3.4 Enable/disable and compatibility

Debug mode is opt-in through one documented configuration boundary and an
equivalent environment override for isolated runs. The selected mode is
recorded at run start, but normal mode remains the default. Disabling debug
mode stops new verbose events without deleting durable memory; a separate
cleanup command applies retention/deletion policy. Upgrading or downgrading
the package never changes the user's selected mode, store path, or retention
limits. An older runtime that cannot parse a newer trace records `unknown`
and stays quiet rather than enabling verbose fallback.

The OpenCode `debugLog` helper is changed behind this boundary so existing
callers continue to work. In normal mode it is a no-op except for existing
error visibility; in debug mode it emits redacted structured events to the
configured local trace. Both the source template and bundled template must
remain synchronized.

## 4. Candidate evidence

Evidence is written only to the task's local research/evidence area or another
explicitly ignored local directory. A candidate bundle contains:

- `run-manifest.json` with version, source commit, tag/ref, environment
  summary, mode, scenario registry, and privacy policy;
- `events.jsonl` or a digest/reference to the bounded workflow trace;
- one result record per scenario (`passed`, `failed`, or `unknown`);
- package/source/release-manifest digests and a tarball file list;
- commands and interventions without secret-bearing arguments;
- cleanup and rollback receipts;
- a limitations section separating observed, synthetic, unavailable, and
  unknown evidence.

The bundle validator rejects unlisted files, path traversal, private-store
paths, raw prompt/memory bodies, and any package/source archive that contains
`.trellis` private task data or unrelated workspace files.

## 5. Failure and rollback behavior

- Release planning, preflight, artifact assembly, and evidence validation fail
  closed.
- A diagnostic write failure must not corrupt or silently widen the normal
  runtime path; the existing bounded failure stream remains the fallback.
- A missing terminal, unavailable host event, or stale checkpoint is an
  explicit unknown/failed scenario, never a pass.
- Partial npm publication stops before the second package when the pair cannot
  be proven consistent; reruns inspect and reuse only exact matching versions.
- No automated step deletes a published version, rewrites `latest`, or pushes
  a tag.

## 6. Graph and compatibility review

Before editing, rerun impact for all touched symbols, especially
`debugLog`, release preflight exports, artifact preparation/verification, and
manifest continuity. Treat `UNKNOWN` as unresolved. Before any commit, run
GitNexus change detection for the full scope and review all high/critical
risks; a non-zero or truncated result blocks the commit review.

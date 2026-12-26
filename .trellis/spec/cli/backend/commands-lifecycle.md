# Trellis Release Lifecycle Commands

This guide defines the durable release state and the lifecycle commands that
explain, pause, resume, and restore the project-local Trellis distribution:
`diagnose`, `disable`, `enable`, and `rollback`. The update write pipeline is
specified in [`commands-update.md`](./commands-update.md); this document
defines the shared state and recovery contract.

## Command surface

```text
trellis diagnose [--json]
trellis disable
trellis enable
trellis rollback [--backup <.trellis/.backup-...>]
```

All commands operate on the current project. They must reject a missing or
foreign `.trellis/.distribution.json` identity before changing state. They do
not modify `.trellis/tasks/`, `.trellis/spec/`, `.trellis/workspace/`,
`.agent-memory/`, or user-level configuration.

`disable` is deliberately narrow: it suppresses supported Trellis automatic
hooks and CLI update notices through the project-local state flag. It is not a
host-wide hook switch, does not disable user-authored hooks, and does not block
manual memory commands. `enable` clears the same flag. A fresh agent session is
required for host processes that already loaded hook configuration.

## Release state protocol

The state file is `.trellis/.release-state.json`. It is schema-versioned,
validated with strict fields, written with a same-directory temporary file and
atomic rename, and never followed through a symlink. Backup paths are limited
to direct children matching `.trellis/.backup-<safe-token>`.

| Field | Contract |
| --- | --- |
| `schemaVersion` | Literal `1`; unknown schemas are diagnostic errors, not migration guesses. |
| `distribution` | Exact package identity; cross-distribution recovery is refused. |
| `installedVersion` | Project `.trellis/.version` represented by the state transition. |
| `status` | `ready` or `in_progress`. |
| `phase` | Human-readable phase such as `ready`, `applying`, `failed`, `no-op-apply`, `rollback`, or `disabled`. |
| `backupPath` | `null` or a safe `.trellis/.backup-*` relative path. |
| `startedAt` / `completedAt` | ISO timestamps; an incomplete transaction has no `completedAt`. |
| `error` | Last update failure, or `null` after a successful transition. |
| `disabled` | Reversible project-local automation gate. |

Missing state is treated as an initial `ready` state for commands that can
initialize it. Malformed state is never repaired implicitly: `diagnose`
reports the validation error, while mutating commands fail closed and leave
the file and user data untouched.

## Update transaction

`trellis update` computes and prints its normal plan first. `--dry-run` returns
before creating state or backup files. A real apply follows this order:

1. Snapshot managed files and write a backup manifest before the first managed
   write.
2. Write `status: "in_progress"`, `phase: "applying"`, and the backup path.
3. Run migrations, template writes, version/hash updates, and migration-task
   creation using the existing ownership and protected-path rules.
4. Complete the backup manifest and atomically write `status: "ready"` with the
   installed version and completion timestamp.

Any thrown error leaves the complete backup and an `in_progress` state with the
failure phase and message. The next update validates the pending backup before
reusing it; an incomplete, tampered, or incompatible snapshot is rejected
instead of being overwritten. `diagnose` exposes the phase, error, and backup
health so the operator can choose retry or explicit rollback.

## Diagnostics contract

`trellis diagnose --json` emits a stable top-level `schemaVersion: 1` object
with these groups:

- `project`: initialization status, distribution identity, project version, and
  CLI version.
- `release`: state status, phase, disable flag, timestamps, backup path, last
  error, and compatibility diagnostic.
- `platforms`: detected configured platforms.
- `backup`: missing/valid/incomplete/invalid status and diagnostic.
- `manifest`: template-hash status and tracked-file count.
- `protectedPaths`: paths excluded from release snapshots and rollback.
- `memory`: JSONL path, readable/missing/invalid status, valid event count, and
  malformed-line count.

Text output is for humans; automation should parse `--json` and treat
`invalid` as an actionable failure rather than attempting repair.

## Disable and enable

Both commands require a matching distribution and a non-`in_progress` state.
They are idempotent: repeating the current operation reports the existing
state without rewriting project files. Only `.trellis/.release-state.json` is
changed. The bundled automatic hook entrypoints and startup update notice
check the `disabled` flag; manual `trellis mem` and direct runtime commands
remain available.

## Rollback contract

`trellis rollback` selects the explicit `--backup` path when provided, then the
state's backup path, then the newest completed backup manifest. It refuses:

- unsafe or cross-distribution backup paths;
- missing, incomplete, invalid, or tampered backup manifests;
- destination symlinks, non-regular files, or symlinked parent directories;
- user edits made after the update, unless the current file still equals the
  recorded post-update bytes;
- writes to protected project data (those entries are skipped and preserved).

For a file created by the update, rollback removes it only when it is unchanged
from the recorded post-update fingerprint. For a pre-existing file, rollback
restores the pre-update bytes through a temporary sibling and rename. A
conflict aborts the entire operation before any file is restored and lists each
conflicting path. A completed rollback is recorded as `phase: "rollback"` and
is idempotent on repeat invocation.

## Error matrix

| Condition | `diagnose` | Mutating command |
| --- | --- | --- |
| Missing state | `release.status = "missing"` | Initializes a safe initial state when needed |
| Malformed/unknown state schema | `release.status = "invalid"` with diagnostic | Refuses write; run `diagnose` and repair deliberately |
| Foreign distribution | Reports compatibility diagnostic | Refuses lifecycle mutation |
| `in_progress` update | Reports phase, error, and backup health | `disable`/`enable` refuse; update retries only after backup validation |
| Incomplete/tampered backup | Reports `backup.status = "incomplete"` or `"invalid"` | Rollback refuses and preserves all files |
| Post-update user conflict | No mutation | Rollback refuses and lists paths |

## Test requirements

Changes to this contract require unit coverage for state schema/atomic writes,
path and symlink guards, backup selection, conflict refusal, and disable/enable
idempotency. Integration coverage must exercise `update --dry-run`, successful
and failed transactions, `diagnose --json`, hook suppression/positive
controls, rollback of created and modified files, and preservation of protected
task/spec/workspace/memory data. Evidence scripts must state when they use
synthetic subprocesses rather than a real host hook dispatcher.

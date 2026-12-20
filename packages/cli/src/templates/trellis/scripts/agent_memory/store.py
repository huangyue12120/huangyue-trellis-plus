"""Append-only local event storage and replay primitives.

The store is deliberately independent from Trellis, Herdr, and any model
provider. Events are the source of truth; checkpoints are replaceable views
that can be rebuilt from the event log.
"""

from __future__ import annotations

import hashlib
import errno
import importlib
import json
import os
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypeVar

platform_lock = importlib.import_module("msvcrt" if os.name == "nt" else "fcntl")


class StoreError(ValueError):
    """Raised when a memory record violates the local storage contract."""


class _FrozenDict(dict[str, Any]):
    def __setitem__(self, key: str, value: Any) -> None:
        raise TypeError("event payload is immutable")

    def __delitem__(self, key: str) -> None:
        raise TypeError("event payload is immutable")

    def clear(self) -> None:
        raise TypeError("event payload is immutable")

    def pop(self, key: str, default: Any = None) -> Any:
        raise TypeError("event payload is immutable")

    def popitem(self) -> tuple[str, Any]:
        raise TypeError("event payload is immutable")

    def setdefault(self, key: str, default: Any = None) -> Any:
        raise TypeError("event payload is immutable")

    def update(self, *args: Any, **kwargs: Any) -> None:
        raise TypeError("event payload is immutable")

    def __ior__(self, value: Any) -> "_FrozenDict":
        raise TypeError("event payload is immutable")


def _freeze_payload(value: Any, active: set[int] | None = None) -> Any:
    active = set() if active is None else active
    if isinstance(value, Mapping):
        identity = id(value)
        if identity in active:
            raise StoreError("event payload must not contain cycles")
        active.add(identity)
        frozen = _FrozenDict()
        try:
            for key, item in value.items():
                if not isinstance(key, str):
                    raise StoreError("event payload keys must be strings")
                dict.__setitem__(frozen, key, _freeze_payload(item, active))
        finally:
            active.remove(identity)
        return frozen
    if isinstance(value, list):
        identity = id(value)
        if identity in active:
            raise StoreError("event payload must not contain cycles")
        active.add(identity)
        try:
            return tuple(_freeze_payload(item, active) for item in value)
        finally:
            active.remove(identity)
    if isinstance(value, tuple):
        identity = id(value)
        if identity in active:
            raise StoreError("event payload must not contain cycles")
        active.add(identity)
        try:
            return tuple(_freeze_payload(item, active) for item in value)
        finally:
            active.remove(identity)
    return value


@dataclass(frozen=True)
class EventScope:
    """Explicit identity boundary for every event and checkpoint."""

    project_id: str
    worktree_id: str
    task_id: str
    session_id: str
    agent_id: str
    run_id: str

    def __post_init__(self) -> None:
        for name, value in asdict(self).items():
            if not isinstance(value, str) or not value.strip():
                raise StoreError(f"scope field {name!r} must be a non-empty string")

    def as_dict(self) -> dict[str, str]:
        return asdict(self)

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "EventScope":
        if not isinstance(value, Mapping):
            raise StoreError("scope must be an object")
        try:
            return cls(**{field_name: value[field_name] for field_name in _SCOPE_FIELDS})
        except (KeyError, TypeError) as error:
            raise StoreError(f"missing scope field: {error.args[0]}") from error


_SCOPE_FIELDS = tuple(EventScope.__annotations__)


@dataclass(frozen=True)
class MemoryEvent:
    """An immutable event accepted by the append-only event ledger."""

    scope: EventScope
    kind: str
    idempotency_key: str
    payload: Mapping[str, Any] = field(default_factory=dict)
    event_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    schema_version: int = 1
    source_adapter: str = "manual"
    parent_agent_id: str | None = None
    occurred_at: str = field(default_factory=lambda: _now())
    captured_at: str = field(default_factory=lambda: _now())
    sequence: int | None = None
    store_sequence: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.scope, EventScope):
            raise StoreError("event scope must be an EventScope")
        if not isinstance(self.event_id, str) or not self.event_id.strip():
            raise StoreError("event event_id must not be empty")
        if not isinstance(self.kind, str) or not self.kind.strip():
            raise StoreError("event kind must not be empty")
        if not isinstance(self.idempotency_key, str) or not self.idempotency_key.strip():
            raise StoreError("event idempotency_key must not be empty")
        if not isinstance(self.source_adapter, str) or not self.source_adapter.strip():
            raise StoreError("event source_adapter must not be empty")
        if self.schema_version != 1:
            raise StoreError(f"unsupported event schema version: {self.schema_version}")
        if self.sequence is not None and (not isinstance(self.sequence, int) or self.sequence < 0):
            raise StoreError("event sequence must be non-negative")
        if self.store_sequence is not None and (
            not isinstance(self.store_sequence, int) or self.store_sequence < 0
        ):
            raise StoreError("event store_sequence must be non-negative")
        if self.parent_agent_id is not None and not isinstance(self.parent_agent_id, str):
            raise StoreError("event parent_agent_id must be a string or null")
        if not isinstance(self.payload, Mapping):
            raise StoreError("event payload must be an object")
        try:
            payload = _freeze_payload(self.payload)
            json.dumps(
                payload,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            )
        except (TypeError, ValueError) as error:
            raise StoreError("event payload must be JSON serializable") from error
        object.__setattr__(self, "payload", payload)

    @property
    def payload_digest(self) -> str:
        try:
            encoded = json.dumps(
                self.payload,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            )
        except (TypeError, ValueError) as error:
            raise StoreError("event payload must be JSON serializable") from error
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def to_record(self, *, deleted: bool = False) -> dict[str, Any]:
        payload: Mapping[str, Any] | None = None if deleted else self.payload
        record = {
            "event_id": self.event_id,
            "schema_version": self.schema_version,
            "scope": self.scope.as_dict(),
            "parent_agent_id": self.parent_agent_id,
            "source_adapter": self.source_adapter,
            "kind": self.kind,
            "occurred_at": self.occurred_at,
            "captured_at": self.captured_at,
            "sequence": self.sequence,
            "store_sequence": self.store_sequence,
            "idempotency_key": self.idempotency_key,
            "payload": payload,
            "payload_digest": self.payload_digest,
        }
        if deleted:
            record["deleted"] = True
        return record

    @classmethod
    def from_record(cls, record: Mapping[str, Any]) -> "MemoryEvent":
        if not isinstance(record, Mapping):
            raise StoreError("event record must be an object")
        try:
            scope = EventScope.from_mapping(record["scope"])
            payload = record.get("payload")
            if payload is None:
                payload = {}
            if not isinstance(payload, Mapping):
                raise StoreError("event payload must be an object")
            event = cls(
                event_id=record["event_id"],
                schema_version=record["schema_version"],
                scope=scope,
                parent_agent_id=record.get("parent_agent_id"),
                source_adapter=record["source_adapter"],
                kind=record["kind"],
                occurred_at=record["occurred_at"],
                captured_at=record["captured_at"],
                sequence=record.get("sequence"),
                store_sequence=record.get("store_sequence"),
                idempotency_key=record["idempotency_key"],
                payload=dict(payload),
            )
            payload_digest = record.get("payload_digest")
            if not isinstance(payload_digest, str) or payload_digest != event.payload_digest:
                raise StoreError("event payload digest does not match its payload")
            return event
        except (KeyError, TypeError, ValueError) as error:
            raise StoreError(f"missing event field: {error.args[0]}") from error


@dataclass(frozen=True)
class Checkpoint:
    """Minimum durable recovery view."""

    scope: EventScope
    last_persisted_event_cursor: int
    last_semantic_cursor: int
    confirmed_decisions: tuple[Mapping[str, Any], ...] = ()
    completed: tuple[Mapping[str, Any], ...] = ()
    active: tuple[Mapping[str, Any], ...] = ()
    blocked: tuple[Mapping[str, Any], ...] = ()
    verification: Mapping[str, Any] = field(default_factory=dict)
    next_steps: tuple[Mapping[str, Any], ...] = ()
    gaps: tuple[Mapping[str, Any], ...] = ()
    state: str = "planned"
    generated_from: tuple[str, ...] = ()
    checkpoint_schema: int = 1
    created_at: str = field(default_factory=lambda: _now())

    def __post_init__(self) -> None:
        if not isinstance(self.scope, EventScope):
            raise StoreError("checkpoint scope must be an EventScope")
        if self.checkpoint_schema != 1:
            raise StoreError(f"unsupported checkpoint schema version: {self.checkpoint_schema}")
        if (
            not isinstance(self.last_persisted_event_cursor, int)
            or not isinstance(self.last_semantic_cursor, int)
            or self.last_persisted_event_cursor < 0
            or self.last_semantic_cursor < 0
        ):
            raise StoreError("checkpoint cursors must be non-negative")
        if self.last_semantic_cursor > self.last_persisted_event_cursor:
            raise StoreError("semantic cursor cannot exceed persisted cursor")
        if not isinstance(self.state, str) or self.state not in {
            "planned",
            "active",
            "blocked",
            "paused",
            "completed",
            "archived",
            "conflict",
        }:
            raise StoreError(f"unsupported checkpoint state: {self.state}")
        for name, value in (
            ("confirmed_decisions", self.confirmed_decisions),
            ("completed", self.completed),
            ("active", self.active),
            ("blocked", self.blocked),
            ("next_steps", self.next_steps),
            ("gaps", self.gaps),
        ):
            if not isinstance(value, tuple) or any(not isinstance(item, Mapping) for item in value):
                raise StoreError(f"checkpoint {name} must be a tuple of objects")
        if not isinstance(self.verification, Mapping):
            raise StoreError("checkpoint verification must be an object")
        if not isinstance(self.generated_from, tuple) or any(
            not isinstance(item, str) or not item.strip() for item in self.generated_from
        ):
            raise StoreError("checkpoint generated_from must be a tuple of non-empty strings")

    def to_record(self) -> dict[str, Any]:
        return {
            "checkpoint_schema": self.checkpoint_schema,
            "scope": self.scope.as_dict(),
            "last_persisted_event_cursor": self.last_persisted_event_cursor,
            "last_semantic_cursor": self.last_semantic_cursor,
            "confirmed_decisions": list(self.confirmed_decisions),
            "progress": {
                "completed": list(self.completed),
                "active": list(self.active),
                "blocked": list(self.blocked),
            },
            "verification": dict(self.verification),
            "next_steps": list(self.next_steps),
            "gaps": list(self.gaps),
            "state": self.state,
            "generated_from": list(self.generated_from),
            "created_at": self.created_at,
        }

    @classmethod
    def from_record(cls, record: Mapping[str, Any]) -> "Checkpoint":
        if not isinstance(record, Mapping):
            raise StoreError("checkpoint record must be an object")
        try:
            progress = record.get("progress", {})
            if not isinstance(progress, Mapping):
                raise StoreError("checkpoint progress must be an object")
            verification = record.get("verification", {})
            if not isinstance(verification, Mapping):
                raise StoreError("checkpoint verification must be an object")
            return cls(
                checkpoint_schema=record["checkpoint_schema"],
                scope=EventScope.from_mapping(record["scope"]),
                last_persisted_event_cursor=record["last_persisted_event_cursor"],
                last_semantic_cursor=record["last_semantic_cursor"],
                confirmed_decisions=tuple(record.get("confirmed_decisions", ())),
                completed=tuple(progress.get("completed", ())),
                active=tuple(progress.get("active", ())),
                blocked=tuple(progress.get("blocked", ())),
                verification=dict(verification),
                next_steps=tuple(record.get("next_steps", ())),
                gaps=tuple(record.get("gaps", ())),
                state=record.get("state", "planned"),
                generated_from=tuple(record.get("generated_from", ())),
                created_at=record["created_at"],
            )
        except (KeyError, TypeError, ValueError) as error:
            raise StoreError(f"missing checkpoint field: {error.args[0]}") from error


T = TypeVar("T")
Reducer = Callable[[T, MemoryEvent], T]


class MemoryStore:
    """A local append-only JSONL store with atomic checkpoint files."""

    _locks: dict[Path, threading.RLock] = {}
    _locks_guard = threading.Lock()

    def __init__(self, root: Path | str, *, deadline: float | None = None) -> None:
        self.deadline = deadline
        self.root = Path(root)
        self.events_path = self.root / "events.jsonl"
        self.checkpoints_path = self.root / "checkpoints"
        self.deleted_path = self.root / "deleted.json"
        self.metadata_path = self.root / "storage.json"
        self.recovery_path = self.root / "recovery.json"
        self.root.mkdir(parents=True, exist_ok=True)
        self.checkpoints_path.mkdir(parents=True, exist_ok=True)
        self._lock = self._get_lock(self.events_path)
        self._local = threading.local()
        self._validated_signature: tuple[int, int, int, int, int] | None = None
        self._validated_records: tuple[dict[str, Any], ...] | None = None
        self._cached_validated_events: tuple[MemoryEvent, ...] | None = None
        with self._transaction():
            self._check_storage_version()

    @classmethod
    def _get_lock(cls, path: Path) -> threading.RLock:
        with cls._locks_guard:
            return cls._locks.setdefault(path.resolve(), threading.RLock())

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        deadline = min(time.monotonic() + 8.0, self.deadline or float("inf"))
        if not self._lock.acquire(timeout=max(0.0, deadline - time.monotonic())):
            raise StoreError("store lock timeout; persistence unknown")
        try:
            if getattr(self._local, "depth", 0):
                self._local.depth += 1
                try:
                    yield
                finally:
                    self._local.depth -= 1
                return
            with (self.root / ".store.lock").open("a+b") as lock_stream:
                if os.name == "nt":
                    if lock_stream.seek(0, os.SEEK_END) == 0:
                        lock_stream.write(b"\0")
                        lock_stream.flush()
                    lock_stream.seek(0)
                while True:
                    if time.monotonic() >= deadline:
                        raise StoreError("store deadline exceeded; event persistence unknown")
                    try:
                        if os.name == "nt":
                            lock_stream.seek(0)
                            platform_lock.locking(lock_stream.fileno(), platform_lock.LK_NBLCK, 1)
                        else:
                            platform_lock.flock(lock_stream.fileno(), platform_lock.LOCK_EX | platform_lock.LOCK_NB)
                        break
                    except OSError as error:
                        if error.errno not in {errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK}:
                            raise StoreError("could not acquire store lock") from error
                        if time.monotonic() >= deadline:
                            raise StoreError("store lock timeout; event not persisted by this transaction") from error
                        time.sleep(min(0.01, max(0.0, deadline - time.monotonic())))
                self._local.depth = 1
                self._local.records = None
                self._local.events = None
                try:
                    yield
                finally:
                    self._local.depth = 0
                    self._local.records = None
                    self._local.events = None
                    if os.name == "nt":
                        lock_stream.seek(0)
                        platform_lock.locking(lock_stream.fileno(), platform_lock.LK_UNLCK, 1)
                    else:
                        platform_lock.flock(lock_stream.fileno(), platform_lock.LOCK_UN)
        finally:
            self._lock.release()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Hold the store lock across a caller-owned read-modify-write."""
        with self._transaction():
            yield

    def append_event(self, event: MemoryEvent) -> MemoryEvent:
        """Append an event once, returning the existing event on retry."""
        if not isinstance(event, MemoryEvent):
            raise StoreError("event must be a MemoryEvent")
        with self._transaction():
            self._validate_deletion_marker(event)
            existing_by_id = self._find_by_id(event.event_id)
            if existing_by_id is not None:
                if not self._events_are_equivalent(existing_by_id, event):
                    raise StoreError("event_id already belongs to a different event")
                self._sync_event_log()
                return existing_by_id
            existing = self._find_by_idempotency(event.scope, event.idempotency_key)
            if existing is not None:
                if not self._events_are_equivalent(existing, event):
                    raise StoreError("idempotency key already belongs to a different event")
                self._sync_event_log()
                return existing
            store_sequence = self._next_store_sequence()
            stored = MemoryEvent(
                scope=event.scope,
                kind=event.kind,
                idempotency_key=event.idempotency_key,
                payload=dict(event.payload),
                event_id=event.event_id,
                schema_version=event.schema_version,
                source_adapter=event.source_adapter,
                parent_agent_id=event.parent_agent_id,
                occurred_at=event.occurred_at,
                captured_at=event.captured_at,
                sequence=event.sequence,
                store_sequence=store_sequence,
            )
            self._append_record(stored.to_record())
            return stored

    def capture(self, envelope: Any) -> Any:
        """Persist a neutral envelope without changing the v1 ledger schema."""
        from .contracts import CaptureReceipt, EventEnvelope

        if not isinstance(envelope, EventEnvelope):
            raise StoreError("capture requires an EventEnvelope")
        try:
            event = MemoryEvent(
                scope=envelope.scope,
                kind=envelope.kind,
                idempotency_key=envelope.idempotency_key,
                payload=envelope.to_payload(),
                event_id=envelope.event_id,
                source_adapter=envelope.source.adapter_id,
                parent_agent_id=envelope.parent_agent_id,
                occurred_at=envelope.occurred_at,
                sequence=envelope.source_sequence,
            )
        except (TypeError, ValueError) as error:
            raise StoreError(f"invalid capture envelope: {error}") from error
        with self._transaction():
            existing_by_id = self._find_by_id(event.event_id)
            existing_by_key = self._find_by_idempotency(event.scope, event.idempotency_key)
            if existing_by_id is not None and existing_by_key is not None and existing_by_id.event_id != existing_by_key.event_id:
                raise StoreError("event_id and idempotency key belong to different events")
            if existing_by_id is not None:
                if existing_by_id.scope != event.scope or existing_by_id.idempotency_key != event.idempotency_key:
                    raise StoreError("event_id already belongs to a different event")
                if not self._capture_payloads_are_equivalent(existing_by_id.payload, event.payload):
                    raise StoreError("event_id already belongs to a different event")
                self._sync_event_log()
                return CaptureReceipt(
                    "duplicate", existing_by_id,
                    "exact" if envelope.source.native_event_id else "ambiguous",
                )
            existing = existing_by_id or existing_by_key
            if existing_by_key is not None and existing_by_id is None:
                if not self._capture_payloads_are_equivalent(existing_by_key.payload, event.payload):
                    raise StoreError("idempotency key already belongs to a different event")
                self._sync_event_log()
                return CaptureReceipt(
                    "duplicate", existing_by_key,
                    "exact" if envelope.source.native_event_id else "ambiguous",
                )
            stored = self.append_event(event)
            return CaptureReceipt(
                "duplicate" if existing is not None else "persisted",
                stored,
                "exact" if envelope.source.native_event_id else "ambiguous",
            )

    @staticmethod
    def _capture_payloads_are_equivalent(
        existing: Mapping[str, Any], candidate: Mapping[str, Any]
    ) -> bool:
        def stable_payload(value: Mapping[str, Any]) -> dict[str, Any]:
            result = dict(value)
            metadata = result.get("_envelope")
            if isinstance(metadata, Mapping):
                metadata = dict(metadata)
                metadata.pop("event_id", None)
                metadata.pop("occurred_at", None)
                result["_envelope"] = metadata
            return result

        return stable_payload(existing) == stable_payload(candidate)

    def read_events(
        self,
        scope: EventScope | None = None,
        *,
        after_cursor: int = 0,
        include_deleted: bool = False,
    ) -> list[MemoryEvent]:
        if type(after_cursor) is not int or after_cursor < 0:
            raise StoreError("after_cursor must be non-negative")
        with self._transaction():
            deleted = self._load_deleted()
            events: list[MemoryEvent] = []
            for event in self._validated_events():
                store_sequence = event.store_sequence
                if not isinstance(store_sequence, int) or store_sequence <= after_cursor:
                    continue
                if scope is not None and event.scope != scope:
                    continue
                is_deleted = event.event_id in deleted
                if is_deleted and not include_deleted:
                    continue
                if is_deleted:
                    event = MemoryEvent(
                        scope=event.scope,
                        kind=event.kind,
                        idempotency_key=event.idempotency_key,
                        event_id=event.event_id,
                        schema_version=event.schema_version,
                        source_adapter=event.source_adapter,
                        parent_agent_id=event.parent_agent_id,
                        occurred_at=event.occurred_at,
                        captured_at=event.captured_at,
                        sequence=event.sequence,
                        store_sequence=event.store_sequence,
                    )
                events.append(event)
            return events

    def mark_deleted(self, event_id: str, *, reason: str = "user_request") -> MemoryEvent:
        """Record a deletion marker and redact the target on future reads."""
        if not isinstance(event_id, str) or not event_id.strip():
            raise StoreError("event_id must not be empty")
        if not isinstance(reason, str) or not reason.strip():
            raise StoreError("deletion reason must not be empty")
        with self._transaction():
            target = self._find_by_id(event_id)
            if target is None:
                raise StoreError(f"event not found: {event_id}")
            deleted = self._load_deleted()
            marker_key = f"delete:{event_id}"
            existing_marker = self._find_by_idempotency(target.scope, marker_key)
            if existing_marker is not None:
                if existing_marker.payload.get("reason") != reason:
                    raise StoreError("deletion marker already has a different reason")
                if event_id not in deleted:
                    deleted[event_id] = {"reason": reason, "deleted_at": _now()}
                    self._write_json_atomic(self.deleted_path, deleted)
                return existing_marker
            marker = MemoryEvent(
                scope=target.scope,
                kind="deletion_marker",
                idempotency_key=marker_key,
                payload={"target_event_id": event_id, "reason": reason},
                source_adapter="manual",
            )
            marker = self.append_event(marker)
            deleted[event_id] = {"reason": reason, "deleted_at": _now()}
            self._write_json_atomic(self.deleted_path, deleted)
            return marker

    def write_checkpoint(self, checkpoint: Checkpoint) -> None:
        """Atomically replace the checkpoint for one exact scope."""
        if not isinstance(checkpoint, Checkpoint):
            raise StoreError("checkpoint must be a Checkpoint")
        path = self.checkpoints_path / f"{_scope_key(checkpoint.scope)}.json"
        with self._transaction():
            self._validate_checkpoint_evidence(checkpoint)
            existing = self.load_checkpoint(checkpoint.scope)
            if existing is not None and (
                checkpoint.last_persisted_event_cursor < existing.last_persisted_event_cursor
                or checkpoint.last_semantic_cursor < existing.last_semantic_cursor
            ):
                raise StoreError("checkpoint cursor cannot move backwards")
            self._write_json_atomic(path, checkpoint.to_record())

    def load_checkpoint(self, scope: EventScope) -> Checkpoint | None:
        path = self.checkpoints_path / f"{_scope_key(scope)}.json"
        with self._transaction():
            if not path.exists():
                return None
            try:
                checkpoint = Checkpoint.from_record(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError) as error:
                raise StoreError(f"could not read checkpoint: {path}") from error
            if checkpoint.scope != scope:
                raise StoreError("checkpoint scope does not match requested scope")
            return checkpoint

    def rebuild_projection(
        self,
        scope: EventScope,
        reducer: Reducer[T],
        initial_state: T,
        *,
        after_cursor: int = 0,
    ) -> T:
        """Replay visible events in store order through a caller reducer."""
        state = initial_state
        for event in self.read_events(scope, after_cursor=after_cursor):
            state = reducer(state, event)
        return state

    def migrate(self, target_version: int = 1) -> dict[str, Any]:
        """Adopt the version-one format without rewriting original evidence."""
        if type(target_version) is not int or target_version != 1:
            raise StoreError(f"unsupported target storage version: {target_version}")
        with self._transaction():
            self._check_storage_version()
            self._read_records()
            for path in self.checkpoints_path.glob("*.json"):
                try:
                    checkpoint = Checkpoint.from_record(json.loads(path.read_text(encoding="utf-8")))
                except (OSError, ValueError) as error:
                    raise StoreError(f"invalid checkpoint during migration: {path}") from error
                if path.stem != _scope_key(checkpoint.scope):
                    raise StoreError("checkpoint filename does not match its scope")
            metadata = {"storage_schema": 1, "event_schema": 1, "checkpoint_schema": 1}
            if not self.metadata_path.exists():
                self._write_json_atomic(self.metadata_path, metadata)
            return metadata

    def recovery_gaps(self) -> list[dict[str, Any]]:
        """Return retained crash evidence; gaps are never inferred as facts."""
        with self._transaction():
            if not self.recovery_path.exists():
                return []
            try:
                document = json.loads(self.recovery_path.read_text(encoding="utf-8"))
                gaps = document["gaps"]
                if not isinstance(gaps, list) or any(not isinstance(gap, dict) for gap in gaps):
                    raise ValueError("invalid gaps")
                return gaps
            except (OSError, ValueError, KeyError, TypeError) as error:
                raise StoreError("could not read recovery evidence") from error

    def recover(self) -> list[dict[str, Any]]:
        """Explicitly quarantine an unfinished last line and retain a gap."""
        with self._transaction():
            if not self.events_path.exists():
                return self.recovery_gaps()
            try:
                content = self.events_path.read_bytes()
            except OSError as error:
                raise StoreError(f"could not read event log: {self.events_path}") from error
            if not content or content.endswith(b"\n"):
                self._read_records()
                return self.recovery_gaps()
            boundary = content.rfind(b"\n") + 1
            self._decode_records(content[:boundary])
            tail = content[boundary:]
            digest = hashlib.sha256(tail).hexdigest()
            evidence_path = self.root / f"recovery-{boundary}-{digest}.bin"
            try:
                with evidence_path.open("wb") as stream:
                    stream.write(tail)
                    stream.flush()
                    os.fsync(stream.fileno())
                _sync_directory(self.root)
            except OSError as error:
                raise StoreError(f"could not retain recovery evidence: {evidence_path}") from error
            gaps = self.recovery_gaps()
            evidence = {
                "kind": "incomplete_event_tail",
                "byte_offset": boundary,
                "byte_length": len(tail),
                "digest": digest,
                "evidence_file": evidence_path.name,
            }
            if evidence not in gaps:
                gaps.append(evidence)
            self._write_json_atomic(self.recovery_path, {"gaps": gaps})
            try:
                with self.events_path.open("r+b") as stream:
                    stream.truncate(boundary)
                    stream.flush()
                    os.fsync(stream.fileno())
            except OSError as error:
                raise StoreError(f"could not truncate recovered event log: {self.events_path}") from error
            return gaps

    def _check_storage_version(self) -> None:
        if not self.metadata_path.exists():
            return
        try:
            metadata = json.loads(self.metadata_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise StoreError("could not read storage version") from error
        expected = {"storage_schema": 1, "event_schema": 1, "checkpoint_schema": 1}
        if metadata != expected:
            raise StoreError("unsupported storage version")

    def _find_by_idempotency(self, scope: EventScope, key: str) -> MemoryEvent | None:
        for event in self._validated_events():
            if event.scope == scope and event.idempotency_key == key:
                return event
        return None

    @staticmethod
    def _events_are_equivalent(existing: MemoryEvent, candidate: MemoryEvent) -> bool:
        return (
            existing.scope == candidate.scope
            and existing.kind == candidate.kind
            and existing.idempotency_key == candidate.idempotency_key
            and existing.payload_digest == candidate.payload_digest
            and existing.schema_version == candidate.schema_version
            and existing.source_adapter == candidate.source_adapter
            and existing.parent_agent_id == candidate.parent_agent_id
            and existing.sequence == candidate.sequence
        )

    def _validate_checkpoint_evidence(self, checkpoint: Checkpoint) -> None:
        events = {event.event_id: event for event in self._validated_events()}
        latest = max((event.store_sequence or 0 for event in events.values()), default=0)
        if checkpoint.last_persisted_event_cursor > latest:
            raise StoreError("checkpoint cursor exceeds available evidence")
        for event_id in checkpoint.generated_from:
            event = events.get(event_id)
            if event is None:
                raise StoreError("checkpoint references missing evidence")
            if event.scope != checkpoint.scope:
                raise StoreError("checkpoint evidence scope does not match checkpoint")
            if (event.store_sequence or 0) > checkpoint.last_persisted_event_cursor:
                raise StoreError("checkpoint references evidence beyond its cursor")

    def _validate_deletion_marker(self, event: MemoryEvent) -> None:
        if event.kind != "deletion_marker":
            return
        target = event.payload.get("target_event_id")
        reason = event.payload.get("reason")
        if (
            not isinstance(target, str)
            or not target.strip()
            or not isinstance(reason, str)
            or not reason.strip()
        ):
            raise StoreError("invalid deletion marker")
        if target == event.event_id:
            raise StoreError("deletion marker cannot target itself")
        target_event = self._find_by_id(target)
        if target_event is None:
            raise StoreError("deletion marker target does not exist")
        if target_event.scope != event.scope:
            raise StoreError("deletion marker target scope does not match marker")
        for record in self._read_records():
            if record.get("kind") != "deletion_marker":
                continue
            existing = MemoryEvent.from_record(record)
            if (
                existing.payload.get("target_event_id") == target
                and existing.payload.get("reason") != reason
            ):
                raise StoreError("deletion marker already has a different reason")

    def _find_by_id(self, event_id: str) -> MemoryEvent | None:
        for event in self._validated_events():
            if event.event_id == event_id:
                return event
        return None

    def _next_store_sequence(self) -> int:
        events = self._validated_events()
        return (events[-1].store_sequence or 0) + 1 if events else 1

    def _append_record(self, record: Mapping[str, Any]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        purge_state = self.root / "purge-state.json"
        if purge_state.is_file() and json.loads(purge_state.read_text()).get("status") == "pending":
            raise StoreError("physical purge pending; resume the reviewed purge before capture")
        try:
            encoded = json.dumps(record, sort_keys=True, ensure_ascii=False) + "\n"
            with self.events_path.open("a", encoding="utf-8") as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            _sync_directory(self.root)
        except (OSError, TypeError, ValueError) as error:
            self._local.records = None
            self._local.events = None
            raise StoreError(f"could not append event log: {self.events_path}") from error
        if getattr(self._local, "records", None) is not None:
            self._local.records.append(dict(record))
            self._local.events.append(MemoryEvent.from_record(record))
            self._cache_validated_snapshot(self._local.records, self._local.events)

    def _sync_event_log(self) -> None:
        try:
            with self.events_path.open("a+b") as stream:
                stream.flush()
                os.fsync(stream.fileno())
            _sync_directory(self.root)
        except OSError as error:
            raise StoreError(f"could not make event log durable: {self.events_path}") from error

    def _read_records(self) -> list[dict[str, Any]]:
        cached = getattr(self._local, "records", None)
        if cached is not None:
            return cached
        signature = self._event_log_signature()
        if signature == self._validated_signature and self._validated_records is not None:
            if self._event_log_signature() == signature:
                records = list(self._validated_records)
                self._local.records = records
                self._local.events = list(self._cached_validated_events or ())
                return records
        content = b""
        if self.events_path.exists():
            try:
                content = self.events_path.read_bytes()
            except OSError as error:
                raise StoreError(f"could not read event log: {self.events_path}") from error
        if content and not content.endswith(b"\n"):
            raise StoreError("incomplete event tail; explicit recover() required")
        events: list[MemoryEvent] = []
        records = self._decode_records(content, events=events)
        if self._event_log_signature() != signature:
            raise StoreError("event log changed during validation")
        self._local.records = records
        self._local.events = events
        self._cache_validated_snapshot(records, events)
        return records

    def _event_log_signature(self) -> tuple[int, int, int, int, int] | None:
        try:
            metadata = self.events_path.stat()
        except FileNotFoundError:
            return None
        except OSError as error:
            raise StoreError(f"could not stat event log: {self.events_path}") from error
        return (
            metadata.st_dev,
            metadata.st_ino,
            metadata.st_size,
            metadata.st_mtime_ns,
            metadata.st_ctime_ns,
        )

    def _cache_validated_snapshot(
        self, records: list[dict[str, Any]], events: list[MemoryEvent]
    ) -> None:
        self._validated_signature = self._event_log_signature()
        self._validated_records = tuple(records)
        self._cached_validated_events = tuple(events)

    def _validated_events(self) -> list[MemoryEvent]:
        self._read_records()
        return self._local.events

    @staticmethod
    def _decode_records(content: bytes, *, events: list[MemoryEvent] | None = None) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        event_ids: set[str] = set()
        previous_sequence = 0
        for line_number, line in enumerate(content.splitlines(), 1):
            try:
                record = json.loads(line)
            except (ValueError, UnicodeError) as error:
                raise StoreError(f"invalid event record at line {line_number}") from error
            event = MemoryEvent.from_record(record)
            sequence = event.store_sequence
            if type(sequence) is not int or sequence <= previous_sequence:
                raise StoreError("event store_sequence must strictly increase")
            if event.event_id in event_ids:
                raise StoreError("duplicate event_id in event log")
            event_ids.add(event.event_id)
            previous_sequence = sequence
            records.append(record)
            if events is not None:
                events.append(event)
        return records

    def _load_deleted(self) -> dict[str, dict[str, str]]:
        value = {}
        if self.deleted_path.exists():
            try:
                value = json.loads(self.deleted_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as error:
                raise StoreError(f"could not read deletion markers: {self.deleted_path}") from error
        if not isinstance(value, dict):
            raise StoreError("deletion markers must be an object")
        events = {event.event_id: event for event in self._validated_events()}
        indexed_targets: set[str] = set()
        for target, metadata in value.items():
            if target not in events:
                raise StoreError("deletion markers reference an unknown event")
            if (
                not isinstance(metadata, Mapping)
                or not isinstance(metadata.get("reason"), str)
                or not isinstance(metadata.get("deleted_at"), str)
            ):
                raise StoreError("invalid deletion marker index entry")
            indexed_targets.add(target)
        marker_targets: set[str] = set()
        marker_reasons: dict[str, str] = {}
        for marker in events.values():
            if marker.kind != "deletion_marker":
                continue
            target = marker.payload.get("target_event_id")
            reason = marker.payload.get("reason")
            target_event = events.get(target) if isinstance(target, str) else None
            if (
                not isinstance(target, str)
                or target_event is None
                or not isinstance(reason, str)
                or not reason.strip()
                or target_event.scope != marker.scope
            ):
                raise StoreError("invalid deletion marker")
            previous_reason = marker_reasons.get(target)
            if previous_reason is not None and previous_reason != reason:
                raise StoreError("deletion marker already has a different reason")
            marker_targets.add(target)
            marker_reasons[target] = reason
            value[target] = {"reason": reason, "deleted_at": marker.captured_at}
        if indexed_targets - marker_targets:
            raise StoreError("deletion index has no durable marker")
        return value

    @staticmethod
    def _write_json_atomic(path: Path, value: Mapping[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
        except OSError as error:
            raise StoreError(f"could not create temporary file for {path}") from error
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(value, stream, sort_keys=True, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary_path, path)
            _sync_directory(path.parent)
        except (OSError, TypeError, ValueError) as error:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise StoreError(f"could not write {path}") from error


def _scope_key(scope: EventScope) -> str:
    encoded = json.dumps(scope.as_dict(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sync_directory(path: Path) -> None:
    if os.name == "nt":
        return
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)

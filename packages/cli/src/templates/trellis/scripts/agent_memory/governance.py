"""Explicit collection and managed-copy erasure, never external file cleanup."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping

from .store import MemoryStore, StoreError, _sync_directory


def collection_policy(value: Any = None) -> dict[str, Any]:
    if value is not None and not isinstance(value, Mapping):
        raise StoreError("collection must be an object")
    policy = dict(value) if isinstance(value, Mapping) else {}
    raw = policy.setdefault("raw", "legacy_full")
    if raw not in {"full", "legacy_full", "metadata_only"}:
        raise StoreError("collection.raw must be full or metadata_only")
    for name in ("exclude_fields", "redact_values"):
        values = policy.setdefault(name, [])
        if not isinstance(values, list) or any(not isinstance(item, str) or not item for item in values):
            raise StoreError(f"collection.{name} must contain non-empty strings")
    if any(item.split(".")[0] not in {"prompt", "tool_input", "tool_response"}
           for item in policy["exclude_fields"]):
        raise StoreError("only prompt/tool_input/tool_response body fields may be excluded")
    days = policy.setdefault("retention_days", None)
    if days is not None and (type(days) is not int or days < 1):
        raise StoreError("retention_days must be a positive integer or null")
    return policy


def govern_hook(envelope: Mapping[str, Any], policy: Mapping[str, Any]) -> tuple[dict[str, Any], tuple[str, ...]]:
    document = json.loads(json.dumps(dict(envelope), allow_nan=False))
    gaps: list[str] = []
    if policy["raw"] == "metadata_only":
        for name in ("prompt", "tool_input", "tool_response"):
            if name in document:
                document[name] = "" if name == "prompt" else {}
        gaps.append("collection:original_excluded")
    for reference in policy["exclude_fields"]:
        parts = reference.split(".")
        parent = document
        for part in parts[:-1]:
            parent = parent.get(part, {}) if isinstance(parent, dict) else {}
        if isinstance(parent, dict) and parts[-1] in parent:
            parent[parts[-1]] = "" if parts[-1] == "prompt" else None
            gaps.append("collection:field_excluded")

    def redact(value: Any) -> Any:
        if isinstance(value, str):
            for secret in policy["redact_values"]:
                value = value.replace(secret, "[REDACTED]")
            return value
        if isinstance(value, dict):
            return {redact(key): redact(item) for key, item in value.items()}
        if isinstance(value, list):
            return [redact(item) for item in value]
        return value

    for name in ("prompt", "tool_input", "tool_response"):
        if name in document:
            document[name] = redact(document[name])
    if policy["redact_values"]:
        gaps.append("collection:configured_redaction")
    return document, tuple(dict.fromkeys(gaps))


def _inventory(store: MemoryStore) -> dict[str, str]:
    paths = [store.events_path, store.deleted_path, store.recovery_path]
    paths.extend(store.root.glob("recovery-*.bin"))
    for directory in ("checkpoints", "semantic", "diagnostics", "backups"):
        paths.extend(path for path in (store.root / directory).rglob("*") if path.is_file())
    paths.extend(store.root.glob(".purge-*"))
    result: dict[str, str] = {}
    for path in paths:
        if path.is_symlink() or not path.resolve().is_relative_to(store.root.resolve()):
            raise StoreError("managed inventory contains an unsafe path")
        if path.is_file():
            result[path.relative_to(store.root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return dict(sorted(result.items()))


def _retention_layer_paths(inventory: Mapping[str, str]) -> dict[str, list[str]]:
    layers: dict[str, list[str]] = {
        "raw_events": [],
        "candidate_intent_correction_summaries": [],
        "checkpoints": [],
        "indexes": [],
        "recovery_tails": [],
        "diagnostics": [],
        "managed_backups": [],
        "logical_deletion_index": [],
    }
    for relative in inventory:
        if relative == "events.jsonl":
            layers["raw_events"].append(relative)
        elif relative == "deleted.json":
            layers["logical_deletion_index"].append(relative)
        elif relative.startswith("checkpoints/"):
            layers["checkpoints"].append(relative)
        elif relative.startswith("semantic/"):
            layers["indexes"].append(relative)
        elif relative == "recovery.json" or relative.startswith("recovery-"):
            layers["recovery_tails"].append(relative)
        elif relative.startswith("diagnostics/"):
            layers["diagnostics"].append(relative)
        elif relative.startswith("backups/"):
            layers["managed_backups"].append(relative)
    # Candidate, intent and correction projections are durable events today;
    # retain the explicit class even when no separate summary file exists.
    layers["candidate_intent_correction_summaries"] = list(layers["raw_events"])
    return {name: sorted(paths) for name, paths in layers.items()}


def retention_inventory(store: MemoryStore) -> dict[str, Any]:
    """Describe every managed retention class without exposing event bodies."""
    with store.transaction():
        inventory = _inventory(store)
        layer_paths = _retention_layer_paths(inventory)
        layers = [
            {
                "name": name,
                "managed": True,
                "paths": paths,
                "file_count": len(paths),
            }
            for name, paths in layer_paths.items()
        ]
        return {
            "schema_version": 1,
            "store": str(store.root.resolve()),
            "inventory": inventory,
            "retention_layers": layers,
            "limitations": [
                "external exports, source documents, filesystem snapshots and global logs are not managed",
                "retained event headers and content-free tombstones may remain after payload redaction",
            ],
        }


def _purge_dependency_closure(events: list[Any], roots: set[str]) -> tuple[set[str], set[str]]:
    """Return selected roots and transitive managed events that depend on them."""
    by_id = {event.event_id: event for event in events}
    affected = set(roots)
    changed = True
    while changed:
        changed = False
        for event in events:
            if event.event_id in affected:
                continue
            payload = event.payload if isinstance(event.payload, Mapping) else {}
            references: set[str] = set()
            for field in ("source_event_ids", "depends_on_event_ids"):
                values = payload.get(field, ())
                if isinstance(values, (list, tuple, set)):
                    references.update(item for item in values if isinstance(item, str))
            if references & affected:
                affected.add(event.event_id)
                changed = True
    missing = roots - set(by_id)
    if missing:
        raise StoreError("purge preview references missing events")
    dependent = affected - roots
    return affected, dependent


def purge_preview(store: MemoryStore, *, event_ids: list[str] | None = None,
                  retention_days: int | None = None, now: datetime | None = None) -> dict[str, Any]:
    with store.transaction():
        events = store.read_events(include_deleted=True)
        targets = set(event_ids or ())
        if retention_days is not None:
            collection_policy({"retention_days": retention_days})
            cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=retention_days)
            for event in events:
                try:
                    captured = datetime.fromisoformat(event.captured_at)
                    if captured.tzinfo is None:
                        raise ValueError("timezone required")
                except ValueError as error:
                    raise StoreError("retention requires valid captured_at timestamps") from error
                if captured < cutoff and event.kind != "deletion_marker":
                    targets.add(event.event_id)
        affected, dependent = _purge_dependency_closure(events, targets)
        by_id = {event.event_id: event for event in events}
        if any(by_id[event_id].kind == "deletion_marker" for event_id in affected):
            raise StoreError("purge cannot target structural deletion markers")
        plan = {
            "schema_version": 1, "store": str(store.root.resolve()),
            "event_ids": sorted(targets), "retention_days": retention_days,
            "dependent_event_ids": sorted(dependent),
            "affected_event_ids": sorted(affected),
            "inventory": _inventory(store),
            "retention_layers": retention_inventory(store)["retention_layers"],
            "effect": "redact selected event bodies; reset all managed derived views, diagnostics, recovery tails and backups",
            "limitations": ["external exports, source documents and global logs are not managed"],
        }
        plan["token"] = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
        return plan


def execute_purge(store: MemoryStore, plan: Mapping[str, Any], *, confirm_token: str) -> dict[str, Any]:
    token = plan.get("token")
    unsigned = {key: value for key, value in plan.items() if key != "token"}
    if not isinstance(token, str) or confirm_token != token or token != hashlib.sha256(json.dumps(unsigned, sort_keys=True).encode()).hexdigest():
        raise StoreError("physical purge requires the exact reviewed preview token")
    if plan.get("store") != str(store.root.resolve()):
        raise StoreError("purge plan belongs to a different store")
    state_path = store.root / "purge-state.json"
    with store.transaction():
        raw_pending = json.loads(state_path.read_text()) if state_path.is_file() else None
        if raw_pending is not None and not isinstance(raw_pending, dict):
            raise StoreError("purge state must be an object")
        pending: dict[str, Any] = raw_pending if isinstance(raw_pending, dict) else {}
        resuming = bool(pending) and pending.get("status") == "pending"
        if resuming and pending.get("token") != token:
            raise StoreError("another purge is pending; resume its reviewed plan")
        if not resuming and plan.get("inventory") != _inventory(store):
            raise StoreError("purge preview is stale; preview again before authorizing")
        targets = set(plan.get("affected_event_ids", plan["event_ids"]))
        if not targets:
            return {"status": "no_matching_events", "physical": False}
        records = store._read_records()
        tombstones_path = store.root / "purged.json"
        previous = json.loads(tombstones_path.read_text()) if tombstones_path.is_file() else {}
        for record in records:
            if record["event_id"] in targets:
                previous[record["event_id"]] = {
                    "scope": record["scope"], "key_hash": hashlib.sha256(record["idempotency_key"].encode()).hexdigest(),
                }
        store._write_json_atomic(state_path, {"status": "pending", "token": token})
        temporary = store.root / ".purge-clean"
        rollback = store.root / ".purge-original"
        if not rollback.exists():
            with rollback.open("xb") as stream:
                stream.write(store.events_path.read_bytes())
                stream.flush()
                os.fsync(stream.fileno())
            _sync_directory(store.root)
        lines = []
        from .store import MemoryEvent
        for record in records:
            if record["event_id"] in targets:
                event = MemoryEvent.from_record(record)
                record = replace(event, payload={"purged": True}).to_record()
            lines.append(json.dumps(record, sort_keys=True))
        content = ("\n".join(lines) + "\n").encode()
        store._decode_records(content)
        with temporary.open("wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        store._write_json_atomic(tombstones_path, previous)
        os.replace(temporary, store.events_path)
        _sync_directory(store.root)
        store._local.records = None
        store._local.events = None
        for relative in _inventory(store):
            if relative in {"events.jsonl", "deleted.json"}:
                continue
            path = store.root / relative
            if path.is_file():
                path.unlink()
        rollback.unlink(missing_ok=True)
        temporary.unlink(missing_ok=True)
        _sync_directory(store.root)
        store._write_json_atomic(state_path, {"status": "complete", "token": token, "event_ids": sorted(targets)})
        return {"status": "complete", "physical": True, "event_ids": sorted(targets),
                "limitations": plan["limitations"]}


def restore_managed_backup(store: MemoryStore, backup: Path) -> None:
    if not backup.resolve().is_relative_to((store.root / "backups").resolve()) or backup.is_symlink():
        raise StoreError("restore accepts only managed backups")
    with store.transaction():
        content = backup.read_bytes()
        if content and not content.endswith(b"\n"):
            raise StoreError("backup has an incomplete tail")
        records = store._decode_records(content)
        tombstones = store.root / "purged.json"
        purged = json.loads(tombstones.read_text()) if tombstones.is_file() else {}
        from .store import MemoryEvent
        sanitized = []
        for record in records:
            identity = purged.get(record["event_id"])
            key_hash = hashlib.sha256(record["idempotency_key"].encode()).hexdigest()
            if identity is not None or any(item["scope"] == record["scope"] and item["key_hash"] == key_hash for item in purged.values()):
                record = replace(MemoryEvent.from_record(record), payload={"purged": True}).to_record()
            sanitized.append(record)
        incoming = {record["event_id"] for record in sanitized}
        if {record["event_id"] for record in store._read_records()} - incoming:
            raise StoreError("backup restore would discard newer evidence")
        temporary = store.root / ".purge-restore"
        temporary.write_text("".join(json.dumps(record) + "\n" for record in sanitized))
        with temporary.open("rb") as stream:
            os.fsync(stream.fileno())
        os.replace(temporary, store.events_path)
        _sync_directory(store.root)
        backup.unlink()
        for relative in _inventory(store):
            if relative.startswith(("checkpoints/", "semantic/")):
                (store.root / relative).unlink()
        store._local.records = None
        store._local.events = None

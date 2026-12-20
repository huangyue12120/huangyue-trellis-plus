"""Synthetic storage failures and receipt propagation, source and template."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agent_memory.adapters import CodexTrellisAdapter
from agent_memory.contracts import EventEnvelope, ScopeBinding, SourceRef
from agent_memory.store import EventScope, MemoryEvent, MemoryStore, StoreError
from agent_memory.runtime import HookSettings, automatic_hook


def durability() -> None:
    scope = EventScope("p", "w", "t", "s", "a", "r")
    for failure in ("fsync", "directory"):
        for same_id in (True, False):
            with TemporaryDirectory() as directory:
                store = MemoryStore(directory)
                envelope = EventEnvelope(
                    scope=scope, binding=ScopeBinding(scope, 1, "confirmed"),
                    source=SourceRef("codex", "1", native_event_id="native"),
                    observation={"value": "synthetic"}, idempotency_key="key", kind="hook",
                )
                target = "os.fsync" if failure == "fsync" else "agent_memory.store._sync_directory"
                with patch(target, side_effect=OSError("injected")):
                    try:
                        store.capture(envelope)
                    except StoreError:
                        pass
                    else:
                        raise AssertionError("first failure must not return success")
                    retry = envelope
                    if not same_id:
                        from dataclasses import replace
                        retry = replace(envelope, event_id="new-attempt")
                    try:
                        store.capture(retry)
                    except StoreError:
                        pass
                    else:
                        raise AssertionError("duplicate cannot report durable while sync fails")
                receipt = store.capture(retry)
                assert receipt.status == "duplicate"
                assert receipt.to_record()["durable"] is True
                assert len(store.read_events(scope)) == 1


def ambiguity() -> None:
    with TemporaryDirectory() as directory:
        root = Path(directory)
        scope = EventScope("p", "w", "t", "s", "s", "s")
        adapter = CodexTrellisAdapter(MemoryStore(root / "store"), scope)
        envelope = {"hook_event_name": "PreToolUse", "session_id": "s",
                    "cwd": str(root), "tool_name": "shell", "tool_use_id": "one",
                    "tool_input": {"command": "synthetic"}}
        receipt = adapter.capture_hook_receipt(envelope, idempotency_key="one", worktree_root=root)
        assert receipt.quality == "ambiguous"
        assert adapter.capture_hook_receipt(envelope, idempotency_key="one", worktree_root=root).status == "duplicate"
        adapter.sync_checkpoint()
        view = adapter.recovery_view()
        assert "capture:ambiguous" in view.gaps, view.gaps
        assert "ambiguous" in view.render(max_chars=1400)
        assert "ambiguous" in view.render(max_chars=256)
        assert "unknown" in view.render(max_chars=256)
        envelope["tool_use_id"] = "two"
        adapter.capture_hook_receipt(envelope, idempotency_key="two", worktree_root=root)
        assert len(adapter.store.read_events(scope)) == 2
        exact = dict(envelope, event_id="stable")
        assert adapter.capture_hook_receipt(exact, idempotency_key="stable", worktree_root=root).quality == "exact"
        try:
            adapter.capture_hook_receipt(dict(exact, tool_input={}), idempotency_key="stable", worktree_root=root)
        except StoreError:
            pass
        else:
            raise AssertionError("same native ID with changed content must conflict")
        adapter.sync_checkpoint(gaps=({"gap_kind": "previous_gap"},))
        task = root / ".trellis/tasks/test"
        task.mkdir(parents=True)
        (task / "task.json").write_text('{"id":"t","status":"in_progress"}')
        (task / "prd.md").write_text("Synthetic")
        settings = HookSettings(root, "p", "w", root / "store", True, 6000,
                                {"s": {"task_path": ".trellis/tasks/test"}})
        automatic_hook(settings, envelope)
        checkpoint = adapter.store.load_checkpoint(scope)
        assert any(item.get("gap_kind") == "previous_gap" for item in checkpoint.gaps)
        assert any(item.get("gap_kind") == "capture:ambiguous" for item in checkpoint.gaps)


def validated_snapshot_invalidation() -> None:
    with TemporaryDirectory() as directory:
        root = Path(directory)
        scope = EventScope("p", "w", "t", "s", "a", "r")
        store = MemoryStore(root / "store")
        first = MemoryEvent(scope=scope, kind="synthetic", idempotency_key="first",
                            event_id="first", payload={"value": 1})
        store.append_event(first)
        assert [event.event_id for event in store.read_events(scope)] == ["first"]

        external = MemoryEvent(scope=scope, kind="synthetic", idempotency_key="external",
                               event_id="external", payload={"value": 2}, store_sequence=2)
        with store.events_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(external.to_record()) + "\n")
        assert [event.event_id for event in store.read_events(scope)] == ["first", "external"]

        with store.events_path.open("a", encoding="utf-8") as stream:
            stream.write('{"corrupt":true}\n')
        try:
            store.read_events(scope)
        except StoreError:
            pass
        else:
            raise AssertionError("external corruption must invalidate a validated snapshot")

        content = store.events_path.read_bytes()
        store.events_path.write_bytes(content[:content.rfind(b"\n") + 1] + b'{"partial":')
        try:
            store.read_events(scope)
        except StoreError as error:
            assert "incomplete event tail" in str(error)
        else:
            raise AssertionError("external incomplete tail must not use a validated snapshot")


if __name__ == "__main__":
    {"durability": durability, "ambiguity": ambiguity,
     "validated-snapshot": validated_snapshot_invalidation}[sys.argv[1]]()

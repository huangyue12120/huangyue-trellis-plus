"""Synthetic local interruption and recovery matrix for AC04."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agent_memory.adapters import CodexTrellisAdapter
from agent_memory.runtime import HookSettings, automatic_hook
from agent_memory.store import EventScope, MemoryStore


def run() -> None:
    with TemporaryDirectory(prefix="agent-memory-recovery-matrix-") as directory:
        root = Path(directory)
        task = root / ".trellis/tasks/test"
        task.mkdir(parents=True)
        task_file = task / "task.json"
        prd_file = task / "prd.md"
        task_file.write_text('{"id":"t","status":"in_progress"}', encoding="utf-8")
        prd_file.write_text("Synthetic task", encoding="utf-8")
        (root / ".codex").mkdir()
        (root / ".codex/agent-memory.json").write_text(json.dumps({
            "schema_version": 1,
            "project_id": "p",
            "worktree_id": "w",
            "enabled": False,
            "sessions": {"s": {"task_path": ".trellis/tasks/test"}},
        }), encoding="utf-8")
        settings = HookSettings.load(root)
        scope = EventScope("p", "w", "t", "s", "s", "s")
        adapter = CodexTrellisAdapter(MemoryStore(settings.store), scope)

        disabled_input = {
            "hook_event_name": "PreCompact", "session_id": "s",
            "event_id": "disabled-hook", "cwd": str(root),
        }
        assert automatic_hook(settings, disabled_input) == {}
        assert adapter.store.read_events(scope) == []
        adapter.capture(source="manual", kind="task_memory", payload={
            "actor": "user", "semantic_action": {"type": "constraint", "value": "offline-safe"},
        }, idempotency_key="manual-while-hooks-disabled")
        adapter.replay_semantics()
        assert adapter.store.load_checkpoint(scope).last_semantic_cursor == 1

        compact_events = [("PreCompact", "manual-compact")]
        adapter.capture(source="manual", kind="hook", payload={"hook": {
            "hook_event_name": "PreCompact", "session_id": "s",
            "event_id": "manual-compact", "cwd": str(root),
        }}, idempotency_key="manual-compact")
        adapter.sync_checkpoint()
        config_path = root / ".codex/agent-memory.json"
        config = json.loads(config_path.read_text(encoding="utf-8"))
        config["enabled"] = True
        config_path.write_text(json.dumps(config), encoding="utf-8")
        settings = HookSettings.load(root)
        automatic_compactions = (
            ("PostCompact", "automatic-compact"),
            ("PreCompact", "consecutive-compact-1"),
            ("PostCompact", "consecutive-compact-2"),
        )
        for event_name, event_id in automatic_compactions:
            assert automatic_hook(settings, {
                "hook_event_name": event_name, "session_id": "s",
                "event_id": event_id, "tool_use_id": event_id, "cwd": str(root),
                "trigger": "auto" if "automatic" in event_id or event_id.startswith("consecutive") else "manual",
            }) == {}
            compact_events.append((event_name, event_id))
        reopened = CodexTrellisAdapter(MemoryStore(settings.store), scope)
        reopened_events = reopened.store.read_events(scope)
        compact_hook_events = [event for event in reopened_events
                               if isinstance(event.payload.get("hook"), dict)]
        assert [event.payload["hook"]["hook_event_name"] for event in compact_hook_events] == [
            item[0] for item in compact_events
        ]
        persisted_before_offline = reopened.store.load_checkpoint(scope).last_persisted_event_cursor
        assert persisted_before_offline >= 5
        reopened_projection = reopened.replay_semantics()
        assert reopened_projection.cursor == persisted_before_offline
        assert reopened.store.load_checkpoint(scope).last_semantic_cursor == persisted_before_offline

        offline = CodexTrellisAdapter(MemoryStore(settings.store), scope)
        offline.capture(source="manual", kind="task_memory", payload={
            "actor": "user", "semantic_action": {"type": "answer", "value": "catch up"},
        }, idempotency_key="offline-backlog")
        with patch("agent_memory.adapters.project_events", side_effect=OSError("synthetic offline")):
            try:
                offline.replay_semantics()
            except OSError:
                pass
            else:
                raise AssertionError("offline projection must fail visibly")
        lagged = offline.recovery_view(worktree_root=root)
        assert "semantic_backlog" in lagged.gaps
        assert lagged.source_scope == scope
        assert "authority:" in lagged.render(max_chars=1200)
        assert "first_action: reconcile gaps" in lagged.render(max_chars=6000)
        recovered = CodexTrellisAdapter(MemoryStore(settings.store), scope)
        projection = recovered.replay_semantics()
        catchup_cursor = persisted_before_offline + 1
        assert projection.cursor == catchup_cursor
        assert recovered.store.load_checkpoint(scope).last_semantic_cursor == catchup_cursor
        replayed = recovered.replay_semantics()
        assert replayed.entries == projection.entries
        assert recovered.store.load_checkpoint(scope).last_semantic_cursor == catchup_cursor

        recovered.capture_trellis_task(worktree_root=root, task_path=task)
        prd_file.write_text("Changed after snapshot", encoding="utf-8")
        stale = recovered.recovery_view(worktree_root=root)
        assert "document_revision_conflict:prd.md" in stale.gaps
        assert "approval scope" in stale.render(max_chars=1200)
        assert "first_action: reconcile gaps" in stale.render(max_chars=6000)
        persisted_with_snapshot = stale.persisted_cursor
        task_file.unlink()
        missing = recovered.recovery_view(worktree_root=root)
        assert "document_missing:task.json" in missing.gaps
        assert missing.persisted_cursor == persisted_with_snapshot
        assert missing.source_scope == scope


if __name__ == "__main__":
    run()

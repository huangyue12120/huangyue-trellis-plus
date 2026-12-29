"""Check SessionEnd capture stays inside its separate three-second budget."""

import hashlib
import json
from pathlib import Path
import time
from tempfile import TemporaryDirectory

from agent_memory.runtime import HookSettings, automatic_hook
from agent_memory.store import EventScope, MemoryEvent, MemoryStore


def run() -> None:
    with TemporaryDirectory(prefix="agent-memory-session-end-") as directory:
        root = Path(directory)
        task = root / ".trellis/tasks/test"
        task.mkdir(parents=True)
        (task / "task.json").write_text('{"id":"t","status":"in_progress"}')
        (task / "prd.md").write_text("Synthetic SessionEnd deadline task")
        (root / ".codex").mkdir()
        (root / ".codex/agent-memory.json").write_text(json.dumps({
            "schema_version": 1, "project_id": "p", "worktree_id": "w", "enabled": True,
            "sessions": {"s": {"task_path": ".trellis/tasks/test"}},
        }))
        store = MemoryStore(root / ".agent-memory")
        scope = EventScope("p", "w", "t", "s", "s", "s")
        with store.events_path.open("w", encoding="utf-8") as stream:
            for number in range(1664):
                event = MemoryEvent(
                    scope=scope, kind="synthetic", idempotency_key=f"seed:{number}",
                    event_id=f"seed-{number}", payload={"synthetic": "x" * 6300},
                    store_sequence=number + 1,
                )
                stream.write(json.dumps(event.to_record()) + "\n")
        settings = HookSettings.load(root)
        event_id = "session-end-deadline"
        started = time.monotonic()
        assert automatic_hook(settings, {
            "hook_event_name": "SessionEnd", "session_id": "s", "event_id": event_id,
            "tool_use_id": event_id, "cwd": str(root), "reason": "exit",
        }) == {}
        elapsed = time.monotonic() - started
        assert elapsed < 3.0, elapsed
        reopened = MemoryStore(root / ".agent-memory")
        captured = next(event for event in reopened.read_events(scope)
                        if event.idempotency_key == f"codex:{event_id}")
        assert captured.store_sequence == 1665
        assert reopened.load_checkpoint(scope) is None
        digest = hashlib.sha256(event_id.encode()).hexdigest()
        records = [json.loads(line) for path in (root / ".agent-memory/diagnostics").glob("*.jsonl")
                   for line in path.read_text(encoding="utf-8").splitlines()]
        invocation = [record for record in records
                      if record.get("identity_hashes", {}).get("event_id") == digest]
        stages = {record["stage"] for record in invocation}
        assert {"persisted", "derived_work_deferred", "deferred_with_lag"} <= stages, stages
        assert "complete" not in stages, stages
        assert "checkpoint" not in stages and "recovery" not in stages


if __name__ == "__main__":
    run()

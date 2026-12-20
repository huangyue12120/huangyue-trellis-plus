"""Synthetic cold-process hook benchmark. Does not read private projects."""

import argparse
import concurrent.futures
import hashlib
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory


def worker(root: Path, event_id: str) -> float:
    started = time.monotonic()
    result = subprocess.run(
        [sys.executable, __file__, "--worker", str(root), event_id],
        capture_output=True, text=True, timeout=90,
    )
    elapsed = time.monotonic() - started
    if result.returncode:
        raise RuntimeError(result.stderr)
    from agent_memory.store import EventScope, MemoryStore

    scope = EventScope("p", "w", "synthetic", "session", "session", "session")
    store = MemoryStore(root / ".agent-memory")
    event = next((item for item in store.read_events(scope)
                  if item.idempotency_key == f"codex:{event_id}"), None)
    if event is None:
        raise RuntimeError(f"durable event missing: {event_id}")
    checkpoint = store.load_checkpoint(scope)
    identity_hash = hashlib.sha256(event_id.encode()).hexdigest()
    invocation_records = []
    for path in (root / ".agent-memory/diagnostics").glob("*.jsonl"):
        for line in path.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            if record.get("identity_hashes", {}).get("event_id") == identity_hash:
                invocation_records.append(record)
    stages = {record["stage"] for record in invocation_records}
    successful_stages = {"persisted", "snapshot", "checkpoint", "recovery", "complete"}
    lag_stages = {"persisted", "checkpoint_lag", "complete"}
    if successful_stages <= stages:
        if checkpoint is None or checkpoint.last_persisted_event_cursor < event.store_sequence:
            raise RuntimeError(f"checkpoint does not cover durable event: {event_id}")
        outcome = "complete"
    elif lag_stages <= stages:
        outcome = "explicit_lag"
    else:
        raise RuntimeError(f"incomplete hook stages for {event_id}: {sorted(stages)}")
    return elapsed, outcome


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", nargs=2)
    parser.add_argument("--count", type=int, default=1664)
    parser.add_argument("--samples", type=int, default=30)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--output")
    args = parser.parse_args()
    if args.worker:
        from agent_memory.runtime import HookSettings, automatic_hook
        root = Path(args.worker[0])
        result = automatic_hook(HookSettings.load(root), {
            "hook_event_name": "SessionStart", "source": "startup", "event_id": args.worker[1],
            "session_id": "session", "cwd": str(root),
        })
        if not result.get("hookSpecificOutput", {}).get("additionalContext"):
            raise RuntimeError("recovery stage returned no recovery context")
        return
    if not args.output:
        parser.error("--output is required for benchmark runs")
    from agent_memory.store import EventScope, MemoryEvent
    with TemporaryDirectory(prefix="agent-memory-benchmark-") as directory:
        root = Path(directory)
        runtime = root / "runtime"
        shutil.copytree(Path(os.environ["PYTHONPATH"]) / "agent_memory", runtime / "agent_memory")
        os.environ["PYTHONPATH"] = str(runtime)
        task = root / ".trellis/tasks/synthetic"
        task.mkdir(parents=True)
        (task / "task.json").write_text(json.dumps({"id": "synthetic", "status": "in_progress"}))
        (task / "prd.md").write_text("Synthetic benchmark task")
        (root / ".codex").mkdir()
        (root / ".codex/agent-memory.json").write_text(json.dumps({
            "schema_version": 1, "project_id": "p", "worktree_id": "w",
            "sessions": {"session": {"task_path": ".trellis/tasks/synthetic"}},
        }))
        store = root / ".agent-memory"
        store.mkdir()
        scope = EventScope("p", "w", "synthetic", "session", "session", "session")
        with (store / "events.jsonl").open("w") as stream:
            for number in range(args.count):
                event = MemoryEvent(scope=scope, kind="synthetic", idempotency_key=f"fixture:{number}",
                                    event_id=f"fixture-{number}", payload={"synthetic": "x" * 6300},
                                    store_sequence=number + 1)
                stream.write(json.dumps(event.to_record()) + "\n")
        byte_count = (store / "events.jsonl").stat().st_size
        durations = []
        outcomes = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as executor:
            for batch in range(0, args.samples, args.workers):
                futures = [executor.submit(worker, root, f"probe-{number}")
                           for number in range(batch, min(batch + args.workers, args.samples))]
                for future in futures:
                    duration, outcome = future.result()
                    durations.append(duration)
                    outcomes.append(outcome)
        values = sorted(durations)
        report = {
            "count": args.count, "bytes": byte_count, "workers": args.workers,
            "samples": len(values), "cold_process": True, "seconds": durations,
            "outcomes": outcomes, "complete": outcomes.count("complete"),
            "explicit_lag": outcomes.count("explicit_lag"),
            "p50": statistics.median(values), "p95": values[(95 * len(values) + 99) // 100 - 1],
            "max": max(values), "environment": platform.platform(),
            "python": sys.version, "cpu_count": os.cpu_count(),
            "threshold_p95": 10, "threshold_max_exclusive": 12,
        }
        Path(args.output).write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps({key: value for key, value in report.items() if key != "seconds"}))


if __name__ == "__main__":
    main()

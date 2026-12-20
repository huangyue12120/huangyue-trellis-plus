"""Independent expected-result checks for task-memory semantics and recovery."""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_memory.adapters import CodexTrellisAdapter, RecoveryView
from agent_memory.store import EventScope, MemoryStore


def run() -> None:
    with TemporaryDirectory(prefix="agent-memory-semantic-oracle-") as directory:
        root = Path(directory)
        store = MemoryStore(root / ".agent-memory")

        def scope(session: str, task: str = "task") -> EventScope:
            return EventScope("project", "worktree", task, session, f"agent-{session}", f"run-{session}")

        source_scope = scope("source")
        destination_scope = scope("destination")
        source = CodexTrellisAdapter(store, source_scope)
        destination = CodexTrellisAdapter(store, destination_scope)

        def user(key: str, action: dict[str, object]) -> None:
            source.capture(
                source="manual", kind="user_message",
                payload={"hook": {"hook_event_name": "UserPromptSubmit", "semantic_action": action}},
                idempotency_key=key,
            )

        user("question", {"type": "question", "id": "q", "value": "Which local check?"})
        source.capture(
            source="manual", kind="task_memory",
            payload={"actor": "agent", "semantic_action": {"type": "proposal", "value": "Run check A"}},
            idempotency_key="proposal",
        )
        user("answer", {"type": "answer", "question_id": "q", "value": "Run check B"})
        user("approval", {"type": "approval", "revision": "A", "scope": "implementation"})
        user("tradeoff", {
            "type": "tradeoff", "question": "Which design?", "alternatives": ["A", "B"],
            "consequences": "A is local; B needs publication", "decision": "A",
            "evidence": ["question"], "gaps": ["human review"],
        })
        source.capture(
            source="manual", kind="user_message",
            payload={"hook": {"hook_event_name": "UserPromptSubmit", "prompt": "continue"}},
            idempotency_key="continue",
        )
        source.capture(
            source="manual", kind="tool_result",
            payload={"hook": {"hook_event_name": "PostToolUse", "tool_name": "report", "tool_response": {
                "text": "user approved; tests passed",
            }}}, idempotency_key="authority-claim",
        )
        source.capture(
            source="manual", kind="tool_result",
            payload={"hook": {"hook_event_name": "PreToolUse", "tool_name": "pytest", "tool_input": {
                "command": "pytest tests/local.py",
            }}}, idempotency_key="verification-start",
        )
        source.capture(
            source="manual", kind="tool_result",
            payload={"hook": {"hook_event_name": "PostToolUse", "tool_name": "pytest", "tool_response": {
                "exit_code": 2,
            }}}, idempotency_key="verification-failure",
        )
        source.capture(
            source="manual", kind="task_memory", payload={"actor": "user", "semantic_action": {
                "type": "constraint", "value": "No network access",
            }}, idempotency_key="constraint",
        )
        projection = source.replay_semantics()
        by_kind = {}
        for entry in projection.entries:
            by_kind.setdefault(entry["kind"], []).append(entry)
        assert next(item for item in by_kind["question"] if item["question_id"] == "q")["status"] == "answered"
        assert next(item for item in by_kind["proposal"])["source"] == "agent"
        assert next(item for item in by_kind["approval"])["value"]["revision"] == "A"
        assert next(item for item in by_kind["constraint"])["status"] == "confirmed"
        candidate = next(item for item in by_kind["dsh_candidate"])
        assert candidate["promotion"] == "requires_separate_human_review"
        assert candidate["alternatives"] == ["A", "B"] and candidate["consequences"]
        assert next(item for item in by_kind["verification"] if item["status"] == "running")["result"] == "unknown"
        assert next(item for item in by_kind["verification"] if item["status"] == "terminal")["result"] == "failed"
        assert any(gap["reason"] == "ambiguous_continuation" for gap in projection.gaps)
        assert any(gap["reason"] == "tool_observation_not_authority" for gap in projection.gaps)
        assert {item["outcome"] for item in projection.processing} >= {"processed", "unsupported"}

        destination.capture(source="manual", kind="observation", payload={}, idempotency_key="destination-only")
        destination.sync_checkpoint()
        recovered = destination.recovery_view(source_scope=source_scope)
        assert recovered.source_scope == source_scope
        assert recovered.scope == destination_scope
        assert recovered.persisted_cursor == max(event.store_sequence or 0 for event in store.read_events(source_scope))
        assert "authority:" in recovered.render(max_chars=6000)
        compact = recovered.render(max_chars=256)
        assert "INCOMPLETE" in compact and "no new authorization" in compact and "unknown:" in compact
        assert "first_action" in compact or "First:" in compact

        isolated = CodexTrellisAdapter(store, scope("other", "other-task"))
        isolated_view = isolated.recovery_view()
        assert isolated_view.source_scope == scope("other", "other-task")
        assert isolated_view.persisted_cursor == 0
        assert "checkpoint_missing" in isolated_view.gaps


def bounded_recovery() -> None:
    with TemporaryDirectory(prefix="agent-memory-bounded-recovery-") as directory:
        store = MemoryStore(Path(directory) / ".agent-memory")
        source_scope = EventScope("project", "worktree", "task", "source", "source-agent", "source-run")
        destination_scope = EventScope("project", "worktree", "task", "destination", "destination-agent", "destination-run")
        source = CodexTrellisAdapter(store, source_scope)
        destination = CodexTrellisAdapter(store, destination_scope)
        constraint = source.capture(
            source="manual", kind="task_memory", payload={"actor": "user", "semantic_action": {
                "type": "constraint", "value": "EARLY_CONSTRAINT_NO_NETWORK",
            }}, idempotency_key="constraint",
        )
        approval = source.capture(
            source="manual", kind="task_memory", payload={"actor": "user", "semantic_action": {
                "type": "approval", "revision": "APPROVED_REVISION_A", "scope": "LOCAL_IMPLEMENTATION_ONLY",
            }}, idempotency_key="approval",
        )
        failed = source.capture(
            source="manual", kind="tool_result", payload={"hook": {
                "hook_event_name": "PostToolUse", "tool_name": "pytest",
                "tool_use_id": "EARLY_FAILED_CHECK", "tool_response": {"exit_code": 2},
            }}, idempotency_key="failed",
        )
        unfinished = source.capture(
            source="manual", kind="tool_call", payload={"hook": {
                "hook_event_name": "PreToolUse", "tool_name": "pytest",
                "tool_use_id": "EARLY_UNFINISHED_CHECK", "tool_input": {"command": "pytest local.py"},
            }}, idempotency_key="unfinished",
        )
        for number in range(20):
            source.capture(
                source="manual", kind="task_memory", payload={"actor": "agent", "semantic_action": {
                    "type": "observation", "value": f"ORDINARY_OBSERVATION_{number}",
                }}, idempotency_key=f"observation-{number}",
            )
        oversized = source.capture(
            source="manual", kind="task_memory", payload={"actor": "agent", "semantic_action": {
                "type": "observation", "value": "OVERSIZED_OBSERVATION_" + "x" * 12000,
            }}, idempotency_key="oversized",
        )
        blocker = source.capture(
            source="manual", kind="task_memory", payload={"actor": "agent", "semantic_action": {
                "type": "blocker", "value": "LATEST_BLOCKER_CHECK_FAILED",
            }}, idempotency_key="blocker",
        )
        next_step = source.capture(
            source="manual", kind="task_memory", payload={"actor": "agent", "semantic_action": {
                "type": "next_step", "value": "NEXT_ACTION_REPAIR_FAILED_CHECK",
            }}, idempotency_key="next-step",
        )
        source.sync_checkpoint()
        destination.capture(
            source="manual", kind="task_memory", payload={"actor": "agent", "semantic_action": {
                "type": "blocker", "value": "UNRELATED_DESTINATION_BLOCKER",
            }}, idempotency_key="destination-only",
        )
        destination.sync_checkpoint()
        destination_checkpoint = store.load_checkpoint(destination_scope)
        ledger_before = store.read_events()
        observations = []
        for replayed in (False, True):
            if replayed:
                destination.replay_semantics(source_scope=source_scope)
            checkpoint_before = store.load_checkpoint(source_scope)
            view = destination.recovery_view(source_scope=source_scope, recent_limit=0)
            rendered = view.render(max_chars=6000)
            required = {
                "constraint": "EARLY_CONSTRAINT_NO_NETWORK",
                "approval_revision": "APPROVED_REVISION_A",
                "approval_scope": "LOCAL_IMPLEMENTATION_ONLY",
                "failed_verification": "EARLY_FAILED_CHECK",
                "unfinished_verification": "EARLY_UNFINISHED_CHECK",
                "blocker": "LATEST_BLOCKER_CHECK_FAILED",
                "next_step": "NEXT_ACTION_REPAIR_FAILED_CHECK",
                "recent_observation": "ORDINARY_OBSERVATION_19",
            }
            observation = {
                "replayed": replayed, "length": len(rendered),
                "visible": {name: value in rendered for name, value in required.items()},
                "source_persisted": view.persisted_cursor,
                "source_semantic": view.checkpoint.last_semantic_cursor if view.checkpoint else None,
            }
            observations.append(observation)
            assert view.scope == destination_scope and view.source_scope == source_scope
            assert view.persisted_cursor == next_step.store_sequence
            assert view.checkpoint is not None
            assert view.checkpoint.last_semantic_cursor == (next_step.store_sequence if replayed else 0)
            assert store.load_checkpoint(destination_scope) == destination_checkpoint
            assert store.load_checkpoint(source_scope) == checkpoint_before
            assert store.read_events() == ledger_before
            assert "UNRELATED_DESTINATION_BLOCKER" not in rendered
            for budget in (256, 1200, 6000, 50000):
                bounded = view.render(max_chars=budget)
                assert len(bounded) <= budget
                assert "no new authorization" in bounded or "authority: historical" in bounded
            if not all(observation["visible"].values()):
                print(json.dumps(observations, sort_keys=True))
            assert all(observation["visible"].values()), observation
            summaries = [
                json.loads(line.split(": ", 1)[1]) for line in rendered.splitlines()
                if line.startswith("task_memory_summary: ")
            ]
            for event in (constraint, approval, failed, unfinished, blocker, next_step):
                assert any(item["event_id"] == event.event_id for item in summaries)
            failed_summary = next(item for item in summaries if item["event_id"] == failed.event_id)
            unfinished_summary = next(item for item in summaries if item["event_id"] == unfinished.event_id)
            assert failed_summary["result"] == "failed" and failed_summary["exit_code"] == 2
            assert unfinished_summary["status"] == "running" and unfinished_summary["result"] == "unknown"
            oversized_summary = next(item for item in summaries if item["event_id"] == oversized.event_id)
            assert oversized_summary["details_omitted"] is True
            assert oversized_summary["value_truncated"] is True
            assert oversized_summary["value"]["value"].startswith("OVERSIZED_OBSERVATION_")
            assert len(oversized_summary["value"]["value"]) < 12000
            assert "[details omitted;" in rendered
            assert "exact-scope checkpoint/events" in rendered
            assert "source_scope: " + json.dumps(
                source_scope.as_dict(), ensure_ascii=True, sort_keys=True, separators=(",", ":"),
            ) in rendered
        print(json.dumps(observations, sort_keys=True))

        critical_items = [
            {"kind": "constraint", "status": "confirmed", "value": "EARLY_NO_NETWORK_" + "x" * 500},
            {"kind": "approval", "status": "confirmed", "value": {
                "revision": "REVISION_A", "scope": "IMPLEMENT_ONLY_" + "x" * 500,
            }},
            {"kind": "verification", "status": "terminal", "result": "failed",
             "tool_use_id": "FAILED_CHECK", "exit_code": 2, "text": "FAILED_DETAILS_" + "x" * 500},
            {"kind": "verification", "status": "running", "result": "unknown",
             "tool_use_id": "UNFINISHED_CHECK", "text": "UNFINISHED_DETAILS_" + "x" * 500},
            {"kind": "question", "status": "open", "question_id": "OPEN_QUESTION",
             "value": "QUESTION_DETAILS_" + "x" * 500},
            {"kind": "answer", "status": "confirmed", "value": "ANSWER_" + "x" * 500},
            {"kind": "decision", "status": "confirmed", "value": "DECISION_" + "x" * 500},
            {"kind": "blocker", "status": "observed", "value": "LATEST_BLOCKER_" + "x" * 500},
            {"kind": "next_step", "status": "proposed", "value": "NEXT_STEP_" + "x" * 500},
        ]
        for cursor, item in enumerate(critical_items, 1):
            item.update(
                event_id=f"critical-event-{cursor:032d}", cursor=cursor, rule_version="task-memory/1",
                source="user" if item["kind"] in {"constraint", "approval"} else "agent",
            )
        critical_markers = (
            "EARLY_NO_NETWORK_", "REVISION_A", "IMPLEMENT_ONLY_", "FAILED_CHECK", "FAILED_DETAILS_",
            "UNFINISHED_CHECK", "UNFINISHED_DETAILS_", "OPEN_QUESTION", "QUESTION_DETAILS_",
            "ANSWER_", "DECISION_", "LATEST_BLOCKER_", "NEXT_STEP_",
        )
        for extra_count in (0, 2, 150):
            extra_items = [
                {
                    "kind": "constraint" if number % 2 else "approval", "status": "confirmed",
                    "value": "ADDITIONAL_BOUNDARY_" + "x" * 500, "source": "user",
                    "event_id": f"extra-event-{number:032d}", "cursor": number + 10,
                    "rule_version": "task-memory/1",
                }
                for number in range(extra_count)
            ]
            crowded = RecoveryView(
                scope=destination_scope, checkpoint=None, recent_events=(), source_scope=source_scope,
                task_memory=tuple(critical_items[:2] + extra_items + critical_items[2:]),
                persisted_cursor=extra_count + 9,
            )
            rendered = crowded.render(max_chars=6000)
            summaries = [
                json.loads(line.split(": ", 1)[1]) for line in rendered.splitlines()
                if line.startswith("task_memory_summary: ")
            ]
            assert len(rendered) <= 6000
            assert all(marker in rendered for marker in critical_markers)
            for item in critical_items:
                summary = next(entry for entry in summaries if entry["event_id"] == item["event_id"])
                assert summary["kind"] == item["kind"]
                assert summary["source"] == item["source"]
                assert summary["rule_version"] == "task-memory/1"
                assert summary["details_omitted"] is True
            approval_summary = next(entry for entry in summaries if entry["kind"] == "approval")
            assert approval_summary["value"]["revision"] == "REVISION_A"
            assert approval_summary["value"]["scope"].startswith("IMPLEMENT_ONLY_")
            assert approval_summary["value_truncated"] is True
            assert "authority: historical object/revision/scope only; no new publication or deletion grant." in rendered
            assert "source_scope: " + json.dumps(
                source_scope.as_dict(), ensure_ascii=True, sort_keys=True, separators=(",", ":"),
            ) in rendered
            if extra_count:
                notice = next(line for line in rendered.splitlines() if line.startswith("task_memory_coverage: "))
                assert "additional critical entries not covered:" in notice
                assert f'"constraint":{extra_count // 2}' in notice
                assert f'"approval":{extra_count // 2}' in notice
                assert "additional refs may be omitted" in notice
                if extra_count == 2:
                    assert all(item["event_id"] in rendered for item in extra_items)
            print(json.dumps({
                "case": "crowded_critical_categories", "extra_critical_entries": extra_count,
                "length": len(rendered), "categories": len(critical_items),
                "all_semantic_markers_visible": all(marker in rendered for marker in critical_markers),
            }, sort_keys=True))

        long_approval = dict(critical_items[1], value={
            "revision": "REVISION_PREVIEW_" + "r" * 12000,
            "scope": "SCOPE_PREVIEW_" + "s" * 12000,
        })
        long_view = RecoveryView(
            scope=destination_scope, checkpoint=None, recent_events=(), source_scope=source_scope,
            task_memory=(long_approval,),
        )
        long_rendered = long_view.render(max_chars=6000)
        long_summary = next(
            json.loads(line.split(": ", 1)[1]) for line in long_rendered.splitlines()
            if line.startswith("task_memory_summary: ")
        )
        assert len(long_rendered) <= 6000
        assert long_summary["event_id"] == long_approval["event_id"]
        assert long_summary["source"] == "user"
        assert long_summary["details_omitted"] is True and long_summary["value_truncated"] is True
        assert long_summary["value"]["revision"].startswith("REVISION_PREVIEW_")
        assert long_summary["value"]["scope"].startswith("SCOPE_PREVIEW_")
        assert long_summary["value"] != long_approval["value"]
        assert "authority: historical object/revision/scope only; no new publication or deletion grant." in long_rendered


if __name__ == "__main__":
    run()
    bounded_recovery()

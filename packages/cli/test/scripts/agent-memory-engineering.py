"""Focused checks for the local v0.3 engineering executor."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

from agent_memory.adapters import CodexTrellisAdapter
from agent_memory.executor import ClaimConflict, EngineeringExecutor, ExecutorError
from agent_memory.store import EventScope, MemoryStore


def run() -> None:
    with TemporaryDirectory(prefix="agent-memory-engineering-") as directory:
        scope = EventScope("project", "worktree", "task", "session", "agent-a", "run")
        executor = EngineeringExecutor(
            CodexTrellisAdapter(MemoryStore(Path(directory)), scope)
        )

        try:
            executor.transition("approved", data={"scope": "v1"}, idempotency_key="approve")
        except ExecutorError:
            pass
        else:
            raise AssertionError("approval without a plan must be rejected")

        identity = {
            "plan_revision": "fixture-v1",
            "plan_digest": "engineering-fixture-plan-digest",
            "scope": "project/worktree/task",
        }
        executor.record("plan", {"goal": "ship", **identity}, idempotency_key="plan")
        executor.transition("approved", data={
            **identity,
            "approved_by": "synthetic fixture user",
            "approval_source": "synthetic scoped local-change authorization",
        }, idempotency_key="approve")
        executor.transition("claimed", data={"agent_id": "agent-a"}, idempotency_key="claim")
        duplicate = executor.transition("claimed", data={"agent_id": "agent-a"}, idempotency_key="claim")
        assert duplicate.status == "duplicate"
        executor.transition("implementing", data={"files": ["app.py"]}, idempotency_key="implementation")
        interrupted = executor.transition("interrupted", data={"reason": "process exit"}, idempotency_key="interrupt")
        assert executor.recovery()["first_allowed_action"].startswith("resume")
        executor.resume(idempotency_key="resume", data={
            "continuation_intent": "continue",
            "source_scope": scope.as_dict(),
            "source_event_id": interrupted.event_id,
        })
        verification = executor.transition("verifying", data={"command": "pytest"}, idempotency_key="verify-start")
        try:
            executor.transition("reviewed", data={"review": "early"}, idempotency_key="review-early")
        except ExecutorError:
            pass
        else:
            raise AssertionError("review without terminal verification must be rejected")
        executor.record(
            "verification_result",
            {
                "verification_id": verification.event_id,
                "result": "passed",
                "command": "pytest",
                "exit_code": 0,
            },
            idempotency_key="verify-result",
        )
        terminal = executor._latest(executor._task_records(), "verification_result")
        assert terminal is not None and terminal["event_id"]
        spec = executor.record("spec_review", {
            "verification_result_id": terminal["event_id"],
            "result": "passed",
            "source": "synthetic fixture spec review",
        }, idempotency_key="spec-review")
        reviewed = executor.transition("reviewed", data={
            "spec_review_id": spec.event_id,
            "reviewer": "agent-a",
        }, idempotency_key="review")
        accepted = executor.transition("accepted", data={
            "result": "passed",
            "review_event_id": reviewed.event_id,
            "requirements": ["goal"],
            "accepted_by": "synthetic fixture user",
            "acceptance_source": "synthetic fixture acceptance",
        }, idempotency_key="accept")
        executor.transition("delivered", data={
            "acceptance_event_id": accepted.event_id,
            "artifact": "app.py",
            "delivery": "synthetic local delivery",
        }, idempotency_key="deliver")
        executor.handoff("complete", idempotency_key="complete")
        assert executor.status().state == "delivered"
        assert executor.recovery()["first_allowed_action"] == "none"

        other_scope = EventScope("project", "worktree", "task", "session-2", "agent-b", "run-2")
        other = EngineeringExecutor(CodexTrellisAdapter(MemoryStore(Path(directory)), other_scope))
        other.record("plan", {"goal": "same name"}, idempotency_key="other-plan")
        try:
            other.handoff("claim", idempotency_key="other-claim")
        except ClaimConflict:
            pass
        else:
            raise AssertionError("claim conflict must be explicit")


if __name__ == "__main__":
    run()

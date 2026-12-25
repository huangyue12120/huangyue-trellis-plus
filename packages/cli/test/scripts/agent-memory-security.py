"""Independent negative regressions for the local engineering boundary."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

from agent_memory.adapters import CodexTrellisAdapter
from agent_memory.executor import EngineeringExecutor, ExecutorError
from agent_memory.store import EventScope, MemoryStore


def _executor(store: MemoryStore, **changes: str) -> EngineeringExecutor:
    fields = {
        "project_id": "security-project",
        "worktree_id": "security-worktree",
        "task_id": "security-task",
        "session_id": "session-one",
        "agent_id": "owner",
        "run_id": "run-one",
    }
    fields.update(changes)
    return EngineeringExecutor(CodexTrellisAdapter(store, EventScope.from_mapping(fields)))


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _seed(executor: EngineeringExecutor, root: Path, stage: str) -> dict[str, Any]:
    (root / ".trellis").mkdir()
    (root / ".trellis/current-task").write_text(
        ".trellis/tasks/security-task\n", encoding="utf-8"
    )
    (root / "task.json").write_text('{"task":"security-task"}\n', encoding="utf-8")
    (root / "plan.md").write_text("synthetic approved local scope\n", encoding="utf-8")
    (root / "app.py").write_text("print('local fixture')\n", encoding="utf-8")
    plan = {
        "plan_revision": "revision-one",
        "plan_digest": _digest(root / "plan.md"),
        "scope": "security-project/security-worktree/security-task",
        "dependencies": [],
        "workspace_root": str(root),
        "authoritative_inputs": {
            ".trellis/current-task": _digest(root / ".trellis/current-task"),
            "task.json": _digest(root / "task.json"),
            "plan.md": _digest(root / "plan.md"),
        },
    }
    facts: dict[str, Any] = {"plan": plan}
    facts["plan_receipt"] = executor.record("plan", plan, idempotency_key="plan")
    if stage == "planned":
        assert executor.recovery()["state"] == stage
        return facts
    approval = {
        "approved_by": "synthetic user",
        "approval_source": "security fixture transcript",
        "plan_revision": plan["plan_revision"],
        "plan_digest": plan["plan_digest"],
        "scope": plan["scope"],
    }
    facts["approval"] = approval
    facts["approval_receipt"] = executor.transition(
        "approved", data=approval, idempotency_key="approval"
    )
    if stage == "approved":
        assert executor.recovery()["state"] == stage
        return facts
    executor.transition("claimed", data={"agent_id": "owner"}, idempotency_key="claim")
    if stage == "claimed":
        assert executor.recovery()["state"] == stage
        return facts
    executor.transition(
        "implementing", data={"files": ["app.py"]}, idempotency_key="implementation"
    )
    if stage == "implementing":
        assert executor.recovery()["state"] == stage
        return facts
    verification = {
        "command": [sys.executable, "app.py"],
        "workspace_root": str(root),
        "workspace_inputs": {"app.py": _digest(root / "app.py")},
    }
    facts["verification"] = verification
    facts["start"] = executor.transition(
        "verifying", data=verification, idempotency_key="verification-start"
    )
    if stage == "verifying":
        assert executor.recovery()["state"] == stage
        return facts
    if stage == "interrupted":
        facts["interrupt"] = executor.transition(
            "interrupted", data={"reason": "controlled exit"}, idempotency_key="interrupt"
        )
        assert executor.recovery()["state"] == stage
        return facts
    terminal = {
        "verification_id": facts["start"].event_id,
        "command": verification["command"],
        "exit_code": 0,
        "result": "passed",
    }
    facts["terminal"] = terminal
    facts["result"] = executor.record(
        "verification_result", terminal, idempotency_key="verification-result"
    )
    if stage == "verified":
        assert executor.recovery()["state"] == "verifying"
        return facts
    facts["spec"] = executor.record(
        "spec_review",
        {
            "verification_result_id": facts["result"].event_id,
            "result": "passed",
            "source": "synthetic specification review",
        },
        idempotency_key="spec-review",
    )
    facts["review"] = executor.transition(
        "reviewed",
        data={"spec_review_id": facts["spec"].event_id, "reviewer": "synthetic reviewer"},
        idempotency_key="reviewed",
    )
    if stage == "reviewed":
        assert executor.recovery()["state"] == stage
        return facts
    facts["acceptance"] = executor.transition(
        "accepted",
        data={
            "review_event_id": facts["review"].event_id,
            "requirements": ["local fixture behavior"],
            "result": "passed",
            "accepted_by": "synthetic user",
            "acceptance_source": "synthetic requirement acceptance",
        },
        idempotency_key="accepted",
    )
    assert stage == "accepted"
    assert executor.recovery()["state"] == stage
    return facts


def _reject(
    executor: EngineeringExecutor,
    action: Callable[[], Any],
    expected: str,
) -> dict[str, Any]:
    before = [event.to_record() for event in executor.adapter.store.read_events()]
    recovery_before = executor.recovery()
    rejection = None
    result = None
    try:
        receipt = action()
        result = receipt.to_record() if hasattr(receipt, "to_record") else receipt
    except (ExecutorError, ValueError) as error:
        rejection = str(error)
    after = [event.to_record() for event in executor.adapter.store.read_events()]
    recovery_after = executor.recovery()
    return {
        "passed": (
            rejection is not None
            and expected in rejection
            and before == after
            and recovery_before == recovery_after
        ),
        "expected_reason": expected,
        "rejection": rejection,
        "result": result,
        "before_count": len(before),
        "after_count": len(after),
        "state_before": recovery_before["state"],
        "state_after": recovery_after["state"],
        "ledger_before": before,
        "ledger_after": after,
        "recovery_before": recovery_before,
        "recovery_after": recovery_after,
        "ledger_unchanged": before == after,
        "recovery_unchanged": recovery_before == recovery_after,
    }


def _cli(
    executor: EngineeringExecutor,
    root: Path,
    command: list[str],
    data: dict[str, Any],
    expected: str,
) -> dict[str, Any]:
    scope_path = root / "scope.json"
    scope_path.write_text(json.dumps(executor.scope.as_dict()), encoding="utf-8")
    argv = [
        sys.executable,
        "-m",
        "agent_memory",
        "--store",
        str(executor.adapter.store.root),
        "--scope",
        str(scope_path),
        *command,
    ]
    before = [event.to_record() for event in executor.adapter.store.read_events()]
    recovery_before = executor.recovery()
    process = subprocess.run(
        argv,
        input=json.dumps(data),
        text=True,
        capture_output=True,
        timeout=10,
        check=False,
    )
    after = [event.to_record() for event in executor.adapter.store.read_events()]
    recovery_after = executor.recovery()
    return {
        "passed": (
            process.returncode != 0
            and expected in process.stderr
            and before == after
            and recovery_before == recovery_after
        ),
        "argv": argv,
        "input": data,
        "exit_code": process.returncode,
        "stdout": process.stdout,
        "stderr": process.stderr,
        "expected_reason": expected,
        "before_count": len(before),
        "after_count": len(after),
        "ledger_before": before,
        "ledger_after": after,
        "recovery_before": recovery_before,
        "recovery_after": recovery_after,
        "ledger_unchanged": before == after,
        "recovery_unchanged": recovery_before == recovery_after,
    }


def _probe(
    name: str,
    stage: str,
    action: Callable[[EngineeringExecutor, Path, dict[str, Any]], dict[str, Any]],
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="agent-memory-security-") as directory:
        root = Path(directory)
        executor = _executor(MemoryStore(root / "store"))
        try:
            facts = _seed(executor, root, stage) if stage != "empty" else {}
            outcome = action(executor, root, facts)
            return {"id": name, "valid_precondition": stage, **outcome}
        except Exception as error:
            return {
                "id": name,
                "passed": False,
                "valid_precondition": stage,
                "harness_error": f"{type(error).__name__}: {error}",
            }


def _dependency(executor: EngineeringExecutor, root: Path, facts: dict[str, Any]) -> dict[str, Any]:
    plan = {**facts["plan"], "dependencies": ["missing-task"]}
    executor.record("plan", plan, idempotency_key="dependency-plan")
    approval = {
        "approved_by": "synthetic user",
        "approval_source": "security fixture transcript",
        "plan_revision": plan["plan_revision"],
        "plan_digest": plan["plan_digest"],
        "scope": plan["scope"],
    }
    executor.transition("approved", data=approval, idempotency_key="dependency-approval")
    assert executor.recovery()["state"] == "approved"
    return _reject(
        executor,
        lambda: executor.handoff("claim", idempotency_key="dependency-claim"),
        "dependencies are not complete",
    )


def _new_plan(executor: EngineeringExecutor, root: Path, facts: dict[str, Any]) -> dict[str, Any]:
    executor.record("plan", facts["plan"], idempotency_key="plan-rerecorded")
    return _reject(
        executor,
        lambda: executor.handoff("claim", idempotency_key="stale-approval-claim"),
        "current plan changed after approval",
    )


def _changed_authority(
    executor: EngineeringExecutor, root: Path, facts: dict[str, Any]
) -> dict[str, Any]:
    (root / "plan.md").write_text("new unapproved scope\n", encoding="utf-8")
    restarted = _executor(executor.adapter.store, session_id="session-two", run_id="run-two")
    return _reject(
        restarted,
        lambda: restarted.resume(
            data={
                "source_scope": executor.scope.as_dict(),
                "source_event_id": facts["interrupt"].event_id,
            },
            idempotency_key="changed-authority-resume",
        ),
        "authoritative inputs changed",
    )


def _changed_workspace(
    executor: EngineeringExecutor, root: Path, facts: dict[str, Any]
) -> dict[str, Any]:
    (root / "app.py").write_text("raise SystemExit(1)\n", encoding="utf-8")
    return _reject(
        executor,
        lambda: executor.transition(
            "reviewed",
            data={"reviewer": "fixture", "spec_review_id": "stale-review"},
            idempotency_key="changed-workspace-review",
        ),
        "workspace inputs changed",
    )


def _failed_review(
    executor: EngineeringExecutor, root: Path, facts: dict[str, Any], result: str
) -> dict[str, Any]:
    review = executor.record(
        "spec_review",
        {
            "verification_result_id": facts["result"].event_id,
            "result": result,
            "source": "synthetic negative specification review",
        },
        idempotency_key=f"spec-{result}",
    )
    return _reject(
        executor,
        lambda: executor.transition(
            "reviewed",
            data={"spec_review_id": review.event_id, "reviewer": "fixture"},
            idempotency_key=f"review-{result}",
        ),
        "spec review is not passed",
    )


def _stale_start(
    executor: EngineeringExecutor, root: Path, facts: dict[str, Any]
) -> dict[str, Any]:
    interrupted = executor.transition(
        "interrupted", data={"reason": "rerun verification"}, idempotency_key="stale-interrupt"
    )
    executor.resume(
        data={
            "source_scope": executor.scope.as_dict(),
            "source_event_id": interrupted.event_id,
        },
        idempotency_key="stale-resume",
    )
    executor.transition(
        "verifying", data=facts["verification"], idempotency_key="new-verification-start"
    )
    assert executor.recovery()["state"] == "verifying"
    return _reject(
        executor,
        lambda: executor.record(
            "verification_result",
            {
                "verification_id": facts["start"].event_id,
                "command": facts["verification"]["command"],
                "result": "passed",
                "exit_code": 0,
            },
            idempotency_key="old-start-result",
        ),
        "verification must reference latest start",
    )


def _acceptance_data(review_event_id: str | None) -> dict[str, Any]:
    return {
        "review_event_id": review_event_id,
        "result": "passed",
        "requirements": ["local fixture behavior"],
        "accepted_by": "synthetic user",
        "acceptance_source": "synthetic requirement acceptance",
    }


def _approve_dependencies(executor: EngineeringExecutor, dependencies: list[str]) -> None:
    labels = {
        "plan_revision": "synthetic-v1",
        "plan_digest": "synthetic-content",
        "scope": "/".join(
            (executor.scope.project_id, executor.scope.worktree_id, executor.scope.task_id)
        ),
    }
    executor.record(
        "plan", {**labels, "dependencies": dependencies}, idempotency_key="ind-plan"
    )
    executor.transition(
        "approved",
        data={
            **labels,
            "approved_by": "synthetic user",
            "approval_source": "independent synthetic probe",
        },
        idempotency_key="ind-approval",
    )


def _completed_dependency(
    executor: EngineeringExecutor,
    root: Path,
    facts: dict[str, Any],
    changed_file: str,
) -> dict[str, Any]:
    delivered = executor.transition(
        "delivered",
        data={
            "acceptance_event_id": facts["acceptance"].event_id,
            "artifact": "app.py",
            "delivery": "synthetic local delivery",
        },
        idempotency_key="positive-delivered",
    )
    (root / changed_file).write_text(
        "print('dependent implementation')\n"
        if changed_file == "app.py"
        else ".trellis/tasks/dependent-task\n",
        encoding="utf-8",
    )
    ledger_before = [
        event.to_record() for event in executor.adapter.store.read_events(executor.scope)
    ]
    recovery_before = executor.recovery()
    claims = []
    for handoff in (False, True):
        dependent = _executor(
            executor.adapter.store,
            task_id="dependent-handoff" if handoff else "dependent-transition",
            agent_id="dependent-agent",
            run_id="dependent-run",
        )
        _approve_dependencies(dependent, [executor.scope.task_id])
        claim = (
            dependent.handoff("claim", idempotency_key="positive-claim")
            if handoff
            else dependent.transition(
                "claimed", data={}, idempotency_key="positive-claim"
            )
        )
        claims.append(
            {
                "handoff": handoff,
                "receipt": claim.to_record(),
                "recovery": dependent.recovery(),
            }
        )
    ledger_after = [
        event.to_record() for event in executor.adapter.store.read_events(executor.scope)
    ]
    recovery_after = executor.recovery()
    return {
        "passed": (
            all(
                claim["receipt"]["status"] == "persisted"
                and claim["receipt"]["state"] == "claimed"
                and claim["recovery"]["state"] == "claimed"
                for claim in claims
            )
            and ledger_before == ledger_after
            and recovery_before == recovery_after
        ),
        "changed_file": changed_file,
        "delivered": delivered.to_record(),
        "claims": claims,
        "dependency_ledger_before": ledger_before,
        "dependency_ledger_after": ledger_after,
        "dependency_recovery_before": recovery_before,
        "dependency_recovery_after": recovery_after,
    }


def _forged_dependency(
    executor: EngineeringExecutor, root: Path, facts: dict[str, Any]
) -> dict[str, Any]:
    dependency = _executor(executor.adapter.store, task_id="dependency")
    accepted = dependency.record(
        "acceptance", {"result": "passed"}, idempotency_key="forged-acceptance"
    )
    dependency.record(
        "delivery",
        {"acceptance_event_id": accepted.event_id},
        idempotency_key="forged-delivery",
    )
    _approve_dependencies(executor, ["dependency"])
    return {
        "dependency_recovery": dependency.recovery(),
        **_reject(
            executor,
            lambda: executor.transition("claimed", data={}, idempotency_key="ind-claim"),
            "dependencies are not complete",
        ),
    }


def _observation_acceptance(
    executor: EngineeringExecutor, root: Path, facts: dict[str, Any]
) -> dict[str, Any]:
    observation = executor.record(
        "acceptance",
        _acceptance_data(facts["review"].event_id),
        idempotency_key="acceptance-observation",
    )
    return _reject(
        executor,
        lambda: executor.transition(
            "delivered",
            data={
                "acceptance_event_id": observation.event_id,
                "artifact": "synthetic local artifact",
                "delivery": "synthetic local delivery",
            },
            idempotency_key="observation-delivery",
        ),
        "delivery must reference current acceptance",
    )


def _invalidated_dependency(
    executor: EngineeringExecutor, root: Path, facts: dict[str, Any], evidence: str
) -> dict[str, Any]:
    executor.transition(
        "delivered",
        data={
            "acceptance_event_id": facts["acceptance"].event_id,
            "artifact": "synthetic local artifact",
            "delivery": "synthetic local delivery",
        },
        idempotency_key="ind-delivered",
    )
    data = (
        facts["verification"]
        if evidence == "verification_started"
        else {
            "verification_result_id": facts["result"].event_id,
            "result": "failed",
            "source": "synthetic invalidating specification review",
        }
    )
    executor.record(evidence, data, idempotency_key="invalidate-dependency")
    dependent = _executor(executor.adapter.store, task_id="dependent-task")
    _approve_dependencies(dependent, [executor.scope.task_id])
    return {
        "dependency_recovery": executor.recovery(),
        **_reject(
            dependent,
            lambda: dependent.handoff("claim", idempotency_key="ind-dependent-claim"),
            "dependencies are not complete",
        ),
    }


def _unfinished_acceptance(
    executor: EngineeringExecutor, root: Path, facts: dict[str, Any], original_reference: bool
) -> dict[str, Any]:
    start = executor.record(
        "verification_started",
        facts["verification"],
        idempotency_key="ind-new-start",
    )
    reference = facts["review"].event_id if original_reference else start.event_id
    return {
        "prior_review_event_id": facts["review"].event_id,
        "new_start_event_id": start.event_id,
        "attempted_review_reference": reference,
        **_reject(
            executor,
            lambda: executor.transition(
                "accepted", data=_acceptance_data(reference), idempotency_key="ind-accept"
            ),
            "verification",
        ),
    }


def _failed_acceptance(
    executor: EngineeringExecutor,
    root: Path,
    facts: dict[str, Any],
    result: str,
    original_reference: bool,
) -> dict[str, Any]:
    review = executor.record(
        "spec_review",
        {
            "verification_result_id": facts["result"].event_id,
            "result": result,
            "source": "independent synthetic negative review",
        },
        idempotency_key="ind-negative-review",
    )
    reference = facts["review"].event_id if original_reference else review.event_id
    return {
        "prior_review_event_id": facts["review"].event_id,
        "negative_review_event_id": review.event_id,
        "attempted_review_reference": reference,
        **_reject(
            executor,
            lambda: executor.transition(
                "accepted", data=_acceptance_data(reference), idempotency_key="ind-accept"
            ),
            "spec review is not passed",
        ),
    }


def _resume_retry(
    executor: EngineeringExecutor, root: Path, facts: dict[str, Any], handoff: bool
) -> dict[str, Any]:
    data = {
        "source_scope": executor.scope.as_dict(),
        "source_event_id": facts["interrupt"].event_id,
    }
    first = (
        executor.handoff("resume", data=data, idempotency_key="ind-resume")
        if handoff
        else executor.resume(data=data, idempotency_key="ind-resume")
    ).to_record()
    before = [event.to_record() for event in executor.adapter.store.read_events()]
    recovery_before = executor.recovery()
    program = """
import json
import sys
from agent_memory.adapters import CodexTrellisAdapter
from agent_memory.executor import EngineeringExecutor, ExecutorError
from agent_memory.store import EventScope, MemoryStore
request = json.loads(sys.argv[1])
executor = EngineeringExecutor(CodexTrellisAdapter(
    MemoryStore(request["store"]), EventScope.from_mapping(request["scope"])))
try:
    receipt = (executor.handoff("resume", data=request["data"], idempotency_key="ind-resume")
               if request["handoff"] else executor.resume(
                   data=request["data"], idempotency_key="ind-resume"))
    print(json.dumps({"result": receipt.to_record(), "error": None}))
except ExecutorError as error:
    print(json.dumps({"result": None, "error": str(error)}))
"""
    retries = []
    for request_data in (data, {**data, "continuation_intent": "different request"}):
        request = {
            "store": str(executor.adapter.store.root),
            "scope": executor.scope.as_dict(),
            "data": request_data,
            "handoff": handoff,
        }
        argv = [sys.executable, "-c", program, json.dumps(request)]
        process = subprocess.run(
            argv, text=True, capture_output=True, timeout=20, check=False
        )
        retries.append(
            {
                "argv": argv,
                "cwd": str(Path.cwd()),
                "request": request,
                "exit_code": process.returncode,
                "stdout": process.stdout,
                "stderr": process.stderr,
                "response": json.loads(process.stdout) if process.returncode == 0 else None,
                "ledger_after": [
                    event.to_record() for event in executor.adapter.store.read_events()
                ],
                "recovery_after": executor.recovery(),
            }
        )
    duplicate = retries[0]["response"]
    conflict = retries[1]["response"]
    result = duplicate["result"] if duplicate else None
    after = [event.to_record() for event in executor.adapter.store.read_events()]
    recovery_after = executor.recovery()
    return {
        "passed": (
            result is not None
            and result["status"] == "duplicate"
            and result["event_id"] == first["event_id"]
            and result["cursor"] == first["cursor"]
            and conflict is not None
            and conflict["result"] is None
            and "different engineering action" in (conflict["error"] or "")
            and all(
                retry["exit_code"] == 0
                and retry["ledger_after"] == before
                and retry["recovery_after"] == recovery_before
                for retry in retries
            )
        ),
        "first_result": first,
        "fresh_process_retries": retries,
        "ledger_before": before,
        "ledger_after": after,
        "recovery_before": recovery_before,
        "recovery_after": recovery_after,
        "ledger_unchanged": before == after,
        "recovery_unchanged": recovery_before == recovery_after,
    }


def run(evidence_dir: Path | None = None) -> dict[str, Any]:
    probes = [
        *[
            _probe(
                "POS-completed-dependency-" + label,
                "accepted",
                lambda executor, root, facts, changed_file=changed_file: _completed_dependency(
                    executor, root, facts, changed_file
                ),
            )
            for label, changed_file in (
                ("workspace-changed", "app.py"),
                ("current-pointer-changed", ".trellis/current-task"),
            )
        ],
        _probe("IND-01-forged-dependency", "empty", _forged_dependency),
        _probe("IND-01-observation-acceptance", "accepted", _observation_acceptance),
        *[
            _probe(
                f"IND-01-invalidated-dependency-{evidence}",
                "accepted",
                lambda executor, root, facts, evidence=evidence: _invalidated_dependency(
                    executor, root, facts, evidence
                ),
            )
            for evidence in ("verification_started", "spec_review")
        ],
        *[
            _probe(
                "IND-02-unfinished-verification-acceptance"
                + ("-original-reference" if original else ""),
                "reviewed",
                lambda executor, root, facts, original=original: _unfinished_acceptance(
                    executor, root, facts, original
                ),
            )
            for original in (False, True)
        ],
        *[
            _probe(
                f"IND-03-{result}-review-acceptance"
                + ("-original-reference" if original else ""),
                "reviewed",
                lambda executor, root, facts, result=result, original=original: _failed_acceptance(
                    executor, root, facts, result, original
                ),
            )
            for result in ("failed", "unknown")
            for original in (False, True)
        ],
        *[
            _probe(
                "IND-04-resume-retry-fresh-process" + ("-handoff" if handoff else ""),
                "interrupted",
                lambda executor, root, facts, handoff=handoff: _resume_retry(
                    executor, root, facts, handoff
                ),
            )
            for handoff in (False, True)
        ],
        _probe(
            "NEG-01-record-state",
            "empty",
            lambda executor, root, facts: _reject(
                executor,
                lambda: executor.record(
                    "implementation", {}, state="delivered", idempotency_key="record-state"
                ),
                "record cannot change engineering state",
            ),
        ),
        _probe(
            "NEG-02-data-flattening",
            "empty",
            lambda executor, root, facts: _reject(
                executor,
                lambda: executor.record(
                    "requirement", {"state": "delivered"}, idempotency_key="nested-state"
                ),
                "reserved engineering field: state",
            ),
        ),
        _probe(
            "NEG-03-unbound-approval",
            "planned",
            lambda executor, root, facts: _reject(
                executor,
                lambda: executor.transition("approved", data={}, idempotency_key="no-authority"),
                "approved_by",
            ),
        ),
        _probe("NEG-04-handoff-dependency", "planned", _dependency),
        _probe(
            "NEG-05-nonclaimant",
            "claimed",
            lambda executor, root, facts: _reject(
                _executor(executor.adapter.store, agent_id="outsider", run_id="outsider"),
                lambda: _executor(
                    executor.adapter.store, agent_id="outsider", run_id="outsider"
                ).transition("implementing", data={"files": ["app.py"]}, idempotency_key="outsider"),
                "task is owned by another execution",
            ),
        ),
        _probe(
            "NEG-06-wrong-source",
            "interrupted",
            lambda executor, root, facts: _reject(
                executor,
                lambda: executor.resume(
                    data={
                        "source_scope": {
                            **executor.scope.as_dict(),
                            "project_id": "foreign-project",
                        },
                        "source_event_id": facts["interrupt"].event_id,
                    },
                    idempotency_key="foreign-source",
                ),
                "resume source scope does not match interrupted execution",
            ),
        ),
        _probe(
            "NEG-07-missing-terminal-fields",
            "verifying",
            lambda executor, root, facts: _reject(
                executor,
                lambda: executor.record(
                    "verification_result", {"result": "passed"}, idempotency_key="bare-pass"
                ),
                "verification must reference latest start",
            ),
        ),
        _probe(
            "NEG-08-failed-spec-review",
            "verified",
            lambda executor, root, facts: _failed_review(executor, root, facts, "failed"),
        ),
        _probe(
            "NEG-09-cli-record-state",
            "empty",
            lambda executor, root, facts: _cli(
                executor,
                root,
                [
                    "engineering-record",
                    "--evidence-type", "implementation",
                    "--key", "cli-state",
                    "--state", "delivered",
                ],
                {},
                "record cannot change engineering state",
            ),
        ),
        _probe("SEC-plan-replay-invalidates-approval", "approved", _new_plan),
        _probe(
            "SEC-approval-plan-mismatch",
            "planned",
            lambda executor, root, facts: _reject(
                executor,
                lambda: executor.transition(
                    "approved",
                    data={
                        "approved_by": "synthetic user",
                        "approval_source": "synthetic transcript",
                        "plan_revision": facts["plan"]["plan_revision"],
                        "plan_digest": "different-content",
                        "scope": facts["plan"]["scope"],
                    },
                    idempotency_key="wrong-plan",
                ),
                "approval does not match current plan",
            ),
        ),
        _probe(
            "SEC-same-agent-other-run",
            "claimed",
            lambda executor, root, facts: _reject(
                executor,
                lambda: _executor(executor.adapter.store, run_id="other-run").transition(
                    "implementing", data={"files": ["app.py"]}, idempotency_key="other-run"
                ),
                "task is owned by another execution",
            ),
        ),
        _probe("SEC-resume-authority-bytes", "interrupted", _changed_authority),
        _probe("SEC-workspace-changed-after-pass", "verified", _changed_workspace),
        _probe(
            "SEC-unknown-spec-review",
            "verified",
            lambda executor, root, facts: _failed_review(executor, root, facts, "unknown"),
        ),
        _probe("SEC-latest-verification-start", "verifying", _stale_start),
        _probe(
            "SEC-terminal-command-mismatch",
            "verifying",
            lambda executor, root, facts: _reject(
                executor,
                lambda: executor.record(
                    "verification_result",
                    {
                        "verification_id": facts["start"].event_id,
                        "command": "different-check",
                        "result": "passed",
                        "exit_code": 0,
                    },
                    idempotency_key="wrong-command",
                ),
                "verification command does not match latest start",
            ),
        ),
        _probe(
            "SEC-terminal-bool-exit",
            "verifying",
            lambda executor, root, facts: _reject(
                executor,
                lambda: executor.record(
                    "verification_result",
                    {
                        "verification_id": facts["start"].event_id,
                        "command": facts["verification"]["command"],
                        "result": "passed",
                        "exit_code": False,
                    },
                    idempotency_key="boolean-exit",
                ),
                "passed verification requires exit_code 0",
            ),
        ),
        _probe(
            "SEC-acceptance-not-bare-transition",
            "reviewed",
            lambda executor, root, facts: _reject(
                executor,
                lambda: executor.transition("accepted", data={}, idempotency_key="bare-accept"),
                "acceptance requires result passed",
            ),
        ),
        _probe(
            "SEC-delivery-not-bare-transition",
            "accepted",
            lambda executor, root, facts: _reject(
                executor,
                lambda: executor.transition("delivered", data={}, idempotency_key="bare-deliver"),
                "delivery must reference current acceptance",
            ),
        ),
        _probe(
            "SEC-handoff-resume-not-bypass",
            "interrupted",
            lambda executor, root, facts: _reject(
                executor,
                lambda: executor.handoff("resume", data={}, idempotency_key="bare-resume"),
                "resume source scope and source event are required",
            ),
        ),
        _probe(
            "SEC-cli-approval-missing-source",
            "planned",
            lambda executor, root, facts: _cli(
                executor,
                root,
                ["engineering-transition", "--target-state", "approved", "--key", "cli-approval"],
                {},
                "approved_by",
            ),
        ),
        _probe(
            "SEC-cli-resume-missing-source",
            "interrupted",
            lambda executor, root, facts: _cli(
                executor,
                root,
                ["engineering-resume", "--key", "cli-resume"],
                {"continuation_intent": "继续", "checked_workspace": True},
                "resume source scope and source event are required",
            ),
        ),
    ]
    for field in ("event_id", "event_scope", "cursor", "evidence_type", "handoff_action"):
        probes.append(
            _probe(
                f"SEC-reserved-{field}",
                "empty",
                lambda executor, root, facts, field=field: _reject(
                    executor,
                    lambda: executor.record(
                        "requirement", {field: "forged"}, idempotency_key=f"reserved-{field}"
                    ),
                    f"reserved engineering field: {field}",
                ),
            )
        )
    import agent_memory.executor

    runtime = Path(agent_memory.executor.__file__).resolve()
    report = {
        "runtime": str(runtime),
        "runtime_digest": _digest(runtime),
        "pythonpath": os.environ.get("PYTHONPATH"),
        "synthetic_inputs": True,
        "probes": probes,
        "passed": sum(probe["passed"] for probe in probes),
        "total": len(probes),
    }
    if evidence_dir is not None:
        evidence_dir.mkdir(parents=True, exist_ok=False)
        (evidence_dir / "security-results.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence-dir", type=Path)
    arguments = parser.parse_args()
    result = run(arguments.evidence_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result["passed"] == result["total"] else 1)

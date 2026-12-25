"""Deterministic local multi-process handoff and raw restart evidence for v0.3."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any

import agent_memory.executor as executor_module
from agent_memory.adapters import CodexTrellisAdapter
from agent_memory.executor import ClaimConflict, EngineeringExecutor, ExecutorError
from agent_memory.store import EventScope, MemoryStore, StoreError


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _scope(
    *,
    project_id: str,
    worktree_id: str,
    task_id: str,
    session_id: str,
    agent_id: str,
    run_id: str,
) -> EventScope:
    return EventScope(project_id, worktree_id, task_id, session_id, agent_id, run_id)


def _executor(store: MemoryStore, scope: EventScope) -> EngineeringExecutor:
    return EngineeringExecutor(CodexTrellisAdapter(store, scope))


def _assert(
    directory: Path,
    identifier: str,
    condition: bool,
    *,
    observed: Any,
    expected: Any,
    evidence: list[str] | None = None,
) -> None:
    record = {
        "assertion_id": identifier,
        "status": "passed" if condition else "failed",
        "child_criteria": ["AC4", "AC6"],
        "parent_criteria": ["AC6", "AC8"],
        "observed": observed,
        "expected": expected,
        "evidence": evidence or [],
    }
    _write_json(directory / "assertions" / f"{identifier}.json", record)
    if not condition:
        raise AssertionError(record)


def _command(argv: list[str], cwd: Path, directory: Path) -> dict[str, Any]:
    started = time.monotonic()
    record: dict[str, Any] = {
        "argv": argv,
        "cwd": str(cwd),
        "pythonpath": os.environ.get("PYTHONPATH"),
        "timeout_seconds": 10,
    }
    try:
        result = subprocess.run(
            argv, cwd=cwd, capture_output=True, text=True, check=False, timeout=10
        )
        record.update(
            exit_code=result.returncode, stdout=result.stdout, stderr=result.stderr
        )
    except subprocess.TimeoutExpired as error:
        record.update(
            exit_code=None, stdout=str(error.stdout), stderr=str(error.stderr), timed_out=True
        )
        raise
    finally:
        record["elapsed_seconds"] = time.monotonic() - started
        _write_json(
            directory / "commands" / f"{os.getpid()}-{time.time_ns()}.json", record
        )
    if record["exit_code"]:
        raise AssertionError(record)
    return record


def _ledger(store: MemoryStore) -> list[dict[str, Any]]:
    return [event.to_record() for event in store.read_events()]


def _reject(
    directory: Path, identifier: str, store: MemoryStore, action: Any
) -> None:
    before = _ledger(store)
    try:
        action()
    except (ExecutorError, StoreError) as error:
        reason = f"{type(error).__name__}: {error}"
    else:
        reason = None
    after = _ledger(store)
    _write_json(
        directory / "rejections" / f"{identifier}.json",
        {"reason": reason, "before": before, "after": after},
    )
    _assert(
        directory, identifier, reason is not None and before == after,
        observed={"reason": reason, "unchanged": before == after},
        expected={"rejected": True, "ledger_unchanged": True},
        evidence=[f"rejections/{identifier}.json"],
    )


def _seed_plan(
    executor: EngineeringExecutor,
    *,
    key_prefix: str,
    workspace: Path,
    dependencies: list[str] | None = None,
) -> dict[str, Any]:
    task_path = Path(".trellis/tasks") / executor.scope.task_id
    authority = [
        ".trellis/current-task",
        ".trellis/current-task.json",
        str(task_path / "task.json"),
        str(task_path / "prd.md"),
        str(task_path / "plan.json"),
    ]
    plan = {
        "goal": f"synthetic {key_prefix}",
        "plan_revision": f"{key_prefix}-revision",
        "plan_digest": _digest(workspace / task_path / "plan.json"),
        "scope": f"{executor.scope.project_id}/{executor.scope.worktree_id}/{executor.scope.task_id}",
        "workspace_root": str(workspace),
        "authoritative_inputs": {name: _digest(workspace / name) for name in authority},
        "dependencies": dependencies or [],
        "parallel": ["worktree-a", "worktree-b"],
    }
    plan_result = executor.record("plan", plan, idempotency_key=f"{key_prefix}:plan")
    approval = {
        "approved_by": "synthetic user",
        "approval_source": "synthetic explicit fixture approval",
        "plan_revision": plan["plan_revision"],
        "plan_digest": plan["plan_digest"],
        "scope": plan["scope"],
    }
    key = f"{key_prefix}:approval"
    receipt = executor.transition("approved", data=approval, idempotency_key=key)
    return {
        "scope": executor.scope.as_dict(), "plan": plan,
        "plan_receipt": plan_result.to_record(),
        "approval": {"key": key, "data": approval, "receipt": receipt.to_record()},
    }


def _complete_task(
    executor: EngineeringExecutor,
    key_prefix: str,
    workspace: Path,
    directory: Path,
) -> dict[str, Any]:
    command = [sys.executable, "verify.py"]
    started = executor.transition(
        "verifying",
        data={
            "command": command,
            "workspace_root": str(workspace),
            "workspace_inputs": {"artifact.txt": _digest(workspace / "artifact.txt")},
        },
        idempotency_key=f"{key_prefix}:verify-start",
    )
    outcome = _command(command, workspace, directory)
    terminal = executor.record(
        "verification_result",
        {
            "verification_id": started.event_id, "command": command,
            "result": "passed", "exit_code": outcome["exit_code"],
        },
        idempotency_key=f"{key_prefix}:verify-result",
    )
    task = _read_json(workspace / ".trellis/current-task.json")
    actual = (workspace / "artifact.txt").read_text(encoding="utf-8")
    _assert(
        directory, f"{key_prefix}-specification-content",
        actual == task["expected_artifact"],
        observed=actual, expected=task["expected_artifact"],
    )
    review = executor.record(
        "spec_review",
        {
            "verification_result_id": terminal.event_id, "result": "passed",
            "source": "synthetic reviewer checked artifact bytes against task specification",
        },
        idempotency_key=f"{key_prefix}:spec-review",
    )
    reviewed = executor.transition(
        "reviewed",
        data={"spec_review_id": review.event_id, "reviewer": "synthetic reviewer"},
        idempotency_key=f"{key_prefix}:reviewed",
    )
    accepted = executor.transition(
        "accepted",
        data={
            "review_event_id": reviewed.event_id,
            "requirements": [f"{key_prefix}: isolated artifact and real command"],
            "result": "passed", "accepted_by": "synthetic acceptance reviewer",
            "acceptance_source": "synthetic local handoff requirements",
        },
        idempotency_key=f"{key_prefix}:accepted",
    )
    delivery_data = {
        "acceptance_event_id": accepted.event_id, "artifact": "artifact.txt",
        "delivery": "local worktree only; no push, commit or publication",
    }
    delivery_key = f"{key_prefix}:delivered"
    delivered = executor.transition(
        "delivered", data=delivery_data, idempotency_key=delivery_key
    )
    complete_key = f"{key_prefix}:complete"
    completed = executor.handoff("complete", idempotency_key=complete_key)
    result = {
        "scope": executor.scope.as_dict(), "pid": os.getpid(),
        "verification_start": started.to_record(),
        "verification_result": terminal.to_record(), "command": outcome,
        "spec_review": review.to_record(), "reviewed": reviewed.to_record(),
        "accepted": accepted.to_record(),
        "delivery": {
            "key": delivery_key, "data": delivery_data, "receipt": delivered.to_record()
        },
        "complete": {"key": complete_key, "data": {}, "receipt": completed.to_record()},
        "recovery": executor.recovery(),
    }
    _write_json(directory / "completed.json", result)
    return result


def _prepare_git_worktrees(root: Path, directory: Path) -> tuple[Path, Path]:
    repository = root / "repository"
    repository.mkdir()
    _command(["git", "init", "-q"], repository, directory)
    _command(["git", "config", "user.email", "fixture@example.invalid"], repository, directory)
    _command(["git", "config", "user.name", "v03 fixture"], repository, directory)
    (repository / "README.md").write_text("synthetic worktree base\n", encoding="utf-8")
    _command(["git", "add", "README.md"], repository, directory)
    _command(["git", "commit", "-qm", "base"], repository, directory)
    worktrees = (root / "worktree-a", root / "worktree-b")
    for worktree in worktrees:
        _command(["git", "worktree", "add", "-q", str(worktree)], repository, directory)
    return worktrees


def _prepare_workspace(
    workspace: Path,
    *,
    project_id: str,
    task_id: str,
    label: str,
    store_path: Path,
    directory: Path,
) -> dict[str, Any]:
    task_path = workspace / ".trellis/tasks" / task_id
    task_path.mkdir(parents=True, exist_ok=True)
    task = {
        "id": task_id, "name": "similar local handoff task",
        "project_id": project_id, "worktree_id": str(workspace),
        "label": label, "status": "in_progress",
        "expected_artifact": f"synthetic isolated artifact: {label}\n", "synthetic": True,
    }
    _write_json(task_path / "task.json", task)
    (task_path / "prd.md").write_text(
        f"Synthetic task: artifact must contain only {label}; local delivery only.\n",
        encoding="utf-8",
    )
    _write_json(task_path / "plan.json", {"revision": 1, "artifact": "artifact.txt", "label": label})
    (workspace / ".trellis/current-task").write_text(
        str(task_path.relative_to(workspace)) + "\n", encoding="utf-8"
    )
    _write_json(workspace / ".trellis/current-task.json", task)
    _write_json(
        task_path / "fixture.json",
        {
            "store_path": str(store_path), "directory": str(directory),
            "synthetic": True, "continuation_intent": "继续",
        },
    )
    (workspace / "verify.py").write_text(
        "import json\n"
        "import os\n"
        "import sys\n"
        "import time\n"
        "from pathlib import Path\n"
        "if '--wait-for-release' in sys.argv:\n"
        "    Path('.trellis/verification-entered.json').write_text(json.dumps({'pid': os.getpid()}))\n"
        "    while not Path('.trellis/verification-release').exists():\n"
        "        time.sleep(0.01)\n"
        "task = json.loads(Path('.trellis/current-task.json').read_text(encoding='utf-8'))\n"
        "actual = Path('artifact.txt').read_text(encoding='utf-8')\n"
        "assert actual == task['expected_artifact'], (actual, task['expected_artifact'])\n"
        "print('verified isolated artifact: ' + task['label'])\n",
        encoding="utf-8",
    )
    return task


def _workspace_context(workspace: Path) -> tuple[dict[str, Any], dict[str, Any], Path]:
    active = (workspace / ".trellis/current-task").read_text(encoding="utf-8").strip()
    task_path = workspace / active
    if not task_path.resolve().is_relative_to(workspace.resolve()):
        raise AssertionError("fixture task path escaped workspace")
    return (
        _read_json(task_path / "task.json"),
        _read_json(task_path / "fixture.json"),
        task_path,
    )


def _execution_scope(task: dict[str, Any], phase: str) -> EventScope:
    label = task["label"]
    return _scope(
        project_id=task["project_id"], worktree_id=task["worktree_id"], task_id=task["id"],
        session_id=f"{label}-{phase}-session", agent_id=f"{label}-{phase}-agent",
        run_id=f"{label}-{phase}-run",
    )


def _wait_file(path: Path, *, timeout: float = 10) -> None:
    deadline = time.monotonic() + timeout
    while not path.is_file():
        if time.monotonic() > deadline:
            raise TimeoutError(f"timed out waiting for {path}")
        time.sleep(0.01)


def _claim_worker(workspace: Path) -> dict[str, Any]:
    request = _read_json(workspace)
    scope = EventScope.from_mapping(request["scope"])
    _write_json(Path(request["ready"]), {"pid": os.getpid(), "scope": scope.as_dict()})
    _wait_file(Path(request["release"]))
    executor = _executor(MemoryStore(request["store_path"]), scope)
    try:
        receipt = executor.handoff(
            "claim", data={"barrier": "both independent processes reported ready"},
            idempotency_key=f"claim:{scope.agent_id}",
        )
        return {"status": "persisted", "scope": scope.as_dict(), "receipt": receipt.to_record()}
    except (ClaimConflict, ExecutorError) as error:
        return {"status": "conflict", "scope": scope.as_dict(), "reason": str(error)}


def _start_worker(workspace: Path) -> dict[str, Any]:
    task, control, task_path = _workspace_context(workspace)
    directory = Path(control["directory"])
    store = MemoryStore(control["store_path"])
    scope = _execution_scope(task, "original")
    executor = _executor(store, scope)
    initial = _seed_plan(executor, key_prefix=task["label"], workspace=workspace)
    _write_json(directory / "plan-ready.json", initial)
    _wait_file(directory / "continue-plan.json")
    executor.handoff("claim", idempotency_key=f"{task['label']}:claim")
    (workspace / "artifact.txt").write_text(task["expected_artifact"], encoding="utf-8")
    implementation = executor.transition(
        "implementing",
        data={"files": ["artifact.txt"], "source": "synthetic isolated worker edit"},
        idempotency_key=f"{task['label']}:implementing",
    )
    _write_json(
        directory / "implementation-ready.json",
        {"pid": os.getpid(), "implementation": implementation.to_record()},
    )
    _wait_file(directory / "continue-verification.json")
    command = [sys.executable, "verify.py", "--wait-for-release"]
    verification = executor.transition(
        "verifying",
        data={
            "command": command, "workspace_root": str(workspace),
            "workspace_inputs": {"artifact.txt": _digest(workspace / "artifact.txt")},
        },
        idempotency_key=f"{task['label']}:unfinished-verification",
    )
    entered = workspace / ".trellis/verification-entered.json"
    if entered.exists():
        entered.unlink()
    with (directory / "pending-verification.stdout").open("w", encoding="utf-8") as stdout, (
        directory / "pending-verification.stderr"
    ).open("w", encoding="utf-8") as stderr:
        verification_process = subprocess.Popen(
            command, cwd=workspace, stdout=stdout, stderr=stderr
        )
    _wait_file(entered)
    interrupted = executor.transition(
        "interrupted",
        data={"reason": "synthetic stop while a real verification subprocess is pending"},
        idempotency_key=f"{task['label']}:interrupt",
    )
    checkpoint = executor.adapter.sync_checkpoint(
        active=({"task_id": task["id"]},),
        verification={"result": "unknown", "verification_id": verification.event_id},
    )
    source = {
        "source_scope": scope.as_dict(), "source_event_id": interrupted.event_id,
        "verification_start": verification.to_record(),
        "verification_command": {
            "argv": command, "cwd": str(workspace), "pid": verification_process.pid,
            "process_group": os.getpgrp(), "exit_code": None,
            "stdout": str(directory / "pending-verification.stdout"),
            "stderr": str(directory / "pending-verification.stderr"),
        },
        "implementation": implementation.to_record(),
        "interruption": interrupted.to_record(), "initial": initial,
        "checkpoint": checkpoint.to_record(), "pid": os.getpid(),
    }
    _write_json(task_path / "handoff.json", source)
    _write_json(directory / "initial.json", source)
    print(json.dumps({"phase": "ready-for-kill", "pid": os.getpid()}), flush=True)
    _write_json(directory / "ready.json", {"pid": os.getpid(), "source": source})
    verification_process.wait()
    raise AssertionError("pending verification exited before the controlled process-group kill")


def _resume_worker(workspace: Path) -> dict[str, Any]:
    task, control, task_path = _workspace_context(workspace)
    directory = Path(control["directory"])
    store = MemoryStore(control["store_path"])
    source = _read_json(task_path / "handoff.json")
    scope = _execution_scope(task, "resumed")
    executor = _executor(store, scope)
    before = executor.recovery()
    _write_json(directory / "before-resume.json", before)
    _assert(
        directory, f"{task['label']}-unfinished-verification",
        before["state"] == "interrupted"
        and not any(
            record.get("evidence_type") == "verification_result"
            for record in before["records"]
        ),
        observed=before, expected="interrupted task; verification start has no terminal",
        evidence=["before-resume.json", "initial.json"],
    )
    _reject(
        directory, f"{task['label']}-missing-source", store,
        lambda: executor.resume(
            idempotency_key=f"{task['label']}:missing-source",
            data={"continuation_intent": control["continuation_intent"]},
        ),
    )
    bad_scope = dict(source["source_scope"], worktree_id=str(workspace.parent / "foreign"))
    _reject(
        directory, f"{task['label']}-foreign-source", store,
        lambda: executor.resume(
            idempotency_key=f"{task['label']}:foreign-source",
            data={"source_scope": bad_scope, "source_event_id": source["source_event_id"]},
        ),
    )
    _reject(
        directory, f"{task['label']}-stale-source", store,
        lambda: executor.resume(
            idempotency_key=f"{task['label']}:stale-source",
            data={
                "source_scope": source["source_scope"],
                "source_event_id": source["verification_start"]["event_id"],
            },
        ),
    )
    resumed = executor.resume(
        idempotency_key=f"{task['label']}:resume",
        data={
            "continuation_intent": control["continuation_intent"],
            "source_scope": source["source_scope"],
            "source_event_id": source["source_event_id"],
        },
    )
    _assert(
        directory, f"{task['label']}-fresh-process-attribution",
        os.getpid() != source["pid"]
        and all(
            scope.as_dict()[field] != source["source_scope"][field]
            for field in ("session_id", "agent_id", "run_id")
        )
        and resumed.state == "implementing",
        observed={
            "original_pid": source["pid"], "resumed_pid": os.getpid(),
            "source_scope": source["source_scope"], "scope": scope.as_dict(),
            "resume": resumed.to_record(),
        },
        expected="different PID/session/agent/run; explicitly bound task; implementing only",
        evidence=["initial.json", "before-resume.json"],
    )
    _reject(
        directory, f"{task['label']}-no-review-before-rerun", store,
        lambda: executor.transition(
            "reviewed", data={"reviewer": "synthetic bypass attempt"},
            idempotency_key=f"{task['label']}:premature-review",
        ),
    )
    result = _complete_task(executor, task["label"], workspace, directory)
    result["source"] = source
    result["resume"] = resumed.to_record()
    result["after_checkpoint"] = executor.adapter.sync_checkpoint().to_record()
    result["before_checkpoint"] = store.load_checkpoint(
        EventScope.from_mapping(source["source_scope"])
    ).to_record()
    _write_json(task_path / "replay.json", result)
    _write_json(directory / "after-resume.json", result)
    return result


def _replay_worker(workspace: Path) -> dict[str, Any]:
    task, control, task_path = _workspace_context(workspace)
    directory = Path(control["directory"])
    store = MemoryStore(control["store_path"])
    replay = _read_json(task_path / "replay.json")
    scope = EventScope.from_mapping(replay["scope"])
    executor = _executor(store, scope)
    before = _ledger(store)
    duplicates: dict[str, Any] = {}
    for name in ("delivery", "complete"):
        request = replay[name]
        if name == "delivery":
            receipt = executor.transition(
                "delivered", data=request["data"], idempotency_key=request["key"]
            )
        else:
            receipt = executor.handoff(
                "complete", data=request["data"], idempotency_key=request["key"]
            )
        duplicates[name] = receipt.to_record()
        original = request["receipt"]
        _assert(
            directory, f"{task['label']}-restart-duplicate-{name}",
            receipt.status == "duplicate" and receipt.event_id == original["event_id"]
            and receipt.cursor == original["cursor"] and os.getpid() != replay["pid"],
            observed={"receipt": receipt.to_record(), "pid": os.getpid()},
            expected={"status": "duplicate", "receipt": original, "new_process": True},
            evidence=["after-resume.json", "replay-worker.json"],
        )
    original = replay["source"]["initial"]
    approval = original["approval"]
    approved = _executor(store, EventScope.from_mapping(original["scope"])).transition(
        "approved", data=approval["data"], idempotency_key=approval["key"]
    )
    duplicates["approval"] = approved.to_record()
    _assert(
        directory, f"{task['label']}-restart-duplicate-approval",
        approved.status == "duplicate" and approved.event_id == approval["receipt"]["event_id"]
        and approved.cursor == approval["receipt"]["cursor"],
        observed=approved.to_record(), expected=approval["receipt"],
        evidence=["initial.json", "replay-worker.json"],
    )
    _assert(
        directory, f"{task['label']}-duplicates-no-append",
        before == _ledger(store),
        observed={"before_count": len(before), "after_count": len(_ledger(store))},
        expected="full ledger unchanged, including approval/delivery/complete counts",
    )
    _reject(
        directory, f"{task['label']}-conflicting-delivery-retry", store,
        lambda: executor.transition(
            "delivered",
            data=dict(replay["delivery"]["data"], artifact="foreign-artifact.txt"),
            idempotency_key=replay["delivery"]["key"],
        ),
    )
    result = {"pid": os.getpid(), "duplicates": duplicates, "ledger_unchanged": before == _ledger(store)}
    _write_json(directory / "replay-worker.json", result)
    return result


def _worker_main(action: str, workspace: Path) -> int:
    try:
        result = {
            "start": _start_worker, "resume": _resume_worker,
            "replay": _replay_worker, "claim": _claim_worker,
        }[action](workspace)
        print(json.dumps({"pid": os.getpid(), "result": result}, ensure_ascii=False), flush=True)
        return 0
    except Exception:
        traceback.print_exc()
        return 1


def _launch(
    action: str, workspace: Path, directory: Path
) -> tuple[subprocess.Popen[Any], dict[str, Any]]:
    directory.mkdir(parents=True, exist_ok=True)
    argv = [
        sys.executable, str(Path(__file__).resolve()),
        "--worker", action, "--workspace", str(workspace),
    ]
    root = next(
        parent for parent in directory.parents
        if (parent / "runtime-snapshot/agent_memory").is_dir()
    )
    environment = dict(os.environ, PYTHONPATH=str(root / "runtime-snapshot"))
    stdout_path, stderr_path = directory / "stdout.log", directory / "stderr.log"
    cwd = workspace if workspace.is_dir() else workspace.parent
    with stdout_path.open("w", encoding="utf-8") as stdout, stderr_path.open(
        "w", encoding="utf-8"
    ) as stderr:
        process = subprocess.Popen(
            argv, cwd=cwd, stdout=stdout, stderr=stderr,
            start_new_session=True, env=environment,
        )
    record = {
        "argv": argv, "cwd": str(cwd), "pid": process.pid, "parent_pid": os.getpid(),
        "pythonpath": environment["PYTHONPATH"], "process_group": process.pid,
        "stdout": str(stdout_path), "stderr": str(stderr_path), "exit_code": None,
        "started_at_ns": time.time_ns(),
    }
    _write_json(directory / "process.json", record)
    return process, record


def _join(
    process: subprocess.Popen[Any],
    record: dict[str, Any],
    directory: Path,
    *,
    killed: bool = False,
) -> dict[str, Any]:
    try:
        exit_code = process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        exit_code = process.wait(timeout=5)
        record["timed_out"] = True
    record.update(exit_code=exit_code, finished_at_ns=time.time_ns())
    record["stdout_text"] = Path(record["stdout"]).read_text(encoding="utf-8")
    record["stderr_text"] = Path(record["stderr"]).read_text(encoding="utf-8")
    _write_json(directory / "process.json", record)
    expected = -signal.SIGKILL if killed else 0
    if exit_code != expected or record["stderr_text"]:
        raise AssertionError(record)
    return record


def _one_shot(action: str, workspace: Path, directory: Path) -> dict[str, Any]:
    process, record = _launch(action, workspace, directory)
    return _join(process, record, directory)


def _claims(store: MemoryStore, worktree: Path, directory: Path) -> None:
    for repetition in range(3):
        label, task_id = f"race-{repetition}", f"claim-task-{repetition}"
        race_dir = directory / label
        race_dir.mkdir(parents=True)
        _prepare_workspace(
            worktree, project_id="handoff-project", task_id=task_id,
            label=label, store_path=store.root, directory=race_dir,
        )
        seed = _scope(
            project_id="handoff-project", worktree_id=str(worktree), task_id=task_id,
            session_id=f"{label}-seed", agent_id=f"{label}-seed", run_id=f"{label}-seed",
        )
        _seed_plan(_executor(store, seed), key_prefix=label, workspace=worktree)
        workers: list[tuple[subprocess.Popen[Any], dict[str, Any], Path]] = []
        release = race_dir / "release.json"
        try:
            for index in (1, 2):
                scope = _scope(
                    project_id=seed.project_id, worktree_id=seed.worktree_id,
                    task_id=seed.task_id, session_id=f"{label}-worker-{index}",
                    agent_id=f"{label}-worker-{index}", run_id=f"{label}-run-{index}",
                )
                request = race_dir / f"request-{index}.json"
                _write_json(
                    request,
                    {
                        "scope": scope.as_dict(), "store_path": str(store.root),
                        "ready": str(race_dir / f"ready-{index}.json"), "release": str(release),
                    },
                )
                worker_dir = race_dir / f"worker-{index}"
                process, record = _launch("claim", request, worker_dir)
                workers.append((process, record, worker_dir))
            for index in (1, 2):
                _wait_file(race_dir / f"ready-{index}.json")
            _write_json(release, {"both_ready": True, "at_ns": time.time_ns()})
            results = []
            for process, record, worker_dir in workers:
                output = _join(process, record, worker_dir)
                results.append(json.loads(output["stdout_text"])["result"])
            claims = [
                event for event in store.read_events()
                if event.scope.task_id == task_id
                and event.payload.get("engineering", {}).get("handoff_action") == "claim"
            ]
            _write_json(race_dir / "results.json", results)
            _assert(
                directory, f"{label}-single-claim",
                sorted(result["status"] for result in results) == ["conflict", "persisted"]
                and len(claims) == 1,
                observed={"results": results, "durable_claim_count": len(claims)},
                expected={"persisted": 1, "conflict": 1, "durable_claim_count": 1},
                evidence=[f"{label}/results.json", f"{label}/release.json"],
            )
        finally:
            for process, record, worker_dir in workers:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait(timeout=5)
                    record.update(exit_code=process.returncode, cleanup_killed=True)
                    _write_json(worker_dir / "process.json", record)


def _isolation(
    store: MemoryStore, scope: EventScope, directory: Path, identifier: str
) -> None:
    recovered = _executor(store, scope).recovery()
    foreign = [
        record for record in recovered["records"]
        if any(
            record.get("event_scope", {}).get(field) != scope.as_dict()[field]
            for field in ("project_id", "worktree_id", "task_id")
        )
    ]
    _write_json(directory / f"{identifier}-recovery.json", recovered)
    _assert(
        directory, identifier, not foreign,
        observed={"foreign_records": foreign, "scope": scope.as_dict()},
        expected="task recovery contains no foreign project/worktree/task evidence",
        evidence=[f"{identifier}-recovery.json"],
    )


def _schedule(
    worktrees: tuple[Path, Path],
    store: MemoryStore,
    *,
    reverse: bool,
    directory: Path,
) -> None:
    schedule = "reverse" if reverse else "forward"
    directory.mkdir(parents=True)
    pending: list[tuple[subprocess.Popen[Any], dict[str, Any], Path]] = []
    tasks: list[dict[str, Any]] = []
    for worktree, suffix in zip(worktrees, ("a", "b")):
        label = f"{schedule}-{suffix}"
        task_dir = directory / label
        task_dir.mkdir()
        tasks.append(_prepare_workspace(
            worktree, project_id="handoff-project", task_id=f"similar-task-{schedule}",
            label=label, store_path=store.root, directory=task_dir,
        ))
    task_scopes = [_execution_scope(task, "original") for task in tasks]
    order = (1, 0) if reverse else (0, 1)
    _write_json(
        directory / "schedule.json",
        {
            "scenario": schedule, "seed": 0,
            "write_schedule": [
                "plan-a", "plan-b", "implementation-a", "implementation-b",
                "verification-a", "verification-b",
            ],
            "kill_order": ["a", "b"],
            "resume_order": [tasks[index]["label"] for index in order], "synthetic": True,
        },
    )
    try:
        for worktree, task in zip(worktrees, tasks):
            worker_dir = directory / task["label"] / "original-process"
            process, record = _launch("start", worktree, worker_dir)
            pending.append((process, record, worker_dir))
            _wait_file(directory / task["label"] / "plan-ready.json")
        for index, task in enumerate(tasks):
            task_dir = directory / task["label"]
            _write_json(
                task_dir / "continue-plan.json",
                {"synthetic_schedule_release": "plan", "order": index},
            )
            _wait_file(task_dir / "implementation-ready.json")
        for index, task in enumerate(tasks):
            task_dir = directory / task["label"]
            _write_json(
                task_dir / "continue-verification.json",
                {"synthetic_schedule_release": "verification", "order": index},
            )
            _wait_file(task_dir / "ready.json")
        relevant_events = [
            event for event in store.read_events()
            if event.scope.task_id == f"similar-task-{schedule}"
            and event.scope.project_id == "handoff-project"
        ]
        compressed = []
        for event in relevant_events:
            if not compressed or compressed[-1] != event.scope.worktree_id:
                compressed.append(event.scope.worktree_id)
        _write_json(
            directory / "interleaved-ledger.json",
            [event.to_record() for event in relevant_events],
        )
        _assert(
            directory, f"{schedule}-deterministic-interleaving",
            compressed == [
                str(worktrees[0]), str(worktrees[1]), str(worktrees[0]),
                str(worktrees[1]), str(worktrees[0]), str(worktrees[1]),
            ],
            observed={
                "compressed_scope_order": compressed,
                "event_count": len(relevant_events),
            },
            expected="actual durable write scopes alternate A/B/A/B/A/B at explicit phase barriers",
            evidence=["interleaved-ledger.json", "schedule.json"],
        )
        _assert(
            directory, f"{schedule}-two-live-executors",
            all(process.poll() is None for process, _, _ in pending)
            and len({process.pid for process, _, _ in pending}) == 2,
            observed={"pids": [process.pid for process, _, _ in pending]},
            expected="two independent live workers with outstanding verification",
        )
        for process, record, worker_dir in pending:
            record["kill"] = {"signal": "SIGKILL", "at_ns": time.time_ns()}
            os.killpg(process.pid, signal.SIGKILL)
            _join(process, record, worker_dir, killed=True)
        _assert(
            directory, f"{schedule}-real-process-kills",
            all(process.returncode == -signal.SIGKILL for process, _, _ in pending),
            observed=[record for _, record, _ in pending],
            expected="executor PIDs/process groups terminated by SIGKILL before a terminal",
            evidence=[f"{task['label']}/original-process/process.json" for task in tasks],
        )
        observed_order = []
        for index in order:
            task, other_scope = tasks[index], task_scopes[1 - index]
            other_before = store.load_checkpoint(other_scope).to_record()
            other_events = [event.to_record() for event in store.read_events(other_scope)]
            source_before = store.load_checkpoint(task_scopes[index]).to_record()
            process_record = _one_shot(
                "resume", worktrees[index], directory / task["label"] / "resume-process"
            )
            observed_order.append({"label": task["label"], "pid": process_record["pid"]})
            other_after = store.load_checkpoint(other_scope).to_record()
            source_after = store.load_checkpoint(task_scopes[index]).to_record()
            _assert(
                directory, f"{task['label']}-unrelated-cursor-unchanged",
                other_before == other_after
                and other_events == [event.to_record() for event in store.read_events(other_scope)]
                and source_before == source_after,
                observed={
                    "other_before": other_before, "other_after": other_after,
                    "source_before": source_before, "source_after": source_after,
                },
                expected="resume does not move source or other worktree checkpoint/cursor",
                evidence=[f"{task['label']}/after-resume.json"],
            )
            _one_shot("replay", worktrees[index], directory / task["label"] / "replay-process")
            _isolation(
                store, _execution_scope(task, "resumed"),
                directory, f"{task['label']}-isolated-recovery",
            )
        _write_json(directory / "observed-order.json", {"order": observed_order})
        _assert(
            directory, f"{schedule}-actual-takeover-order",
            [entry["label"] for entry in observed_order] == [
                tasks[index]["label"] for index in order
            ],
            observed=observed_order,
            expected=[tasks[index]["label"] for index in order],
            evidence=["schedule.json", "observed-order.json"],
        )
    finally:
        for process, record, worker_dir in pending:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=5)
                record.update(exit_code=process.returncode, cleanup_killed=True)
                _write_json(worker_dir / "process.json", record)


def _dependencies(store: MemoryStore, workspace: Path, directory: Path) -> None:
    directory.mkdir()
    ordered_task = _prepare_workspace(
        workspace, project_id="handoff-project", task_id="ordered-task",
        label="ordered-task", store_path=store.root, directory=directory,
    )
    dependency_task = _prepare_workspace(
        workspace, project_id="handoff-project", task_id="dependency-task",
        label="dependency-task", store_path=store.root, directory=directory,
    )
    (workspace / ".trellis/current-task").write_text(
        ".trellis/tasks/ordered-task\n", encoding="utf-8"
    )
    _write_json(workspace / ".trellis/current-task.json", ordered_task)
    dependent_scope = _execution_scope(ordered_task, "original")
    dependent = _executor(store, dependent_scope)
    _seed_plan(
        dependent, key_prefix="ordered-task", workspace=workspace,
        dependencies=["dependency-task"],
    )
    _reject(
        directory, "dependency-missing-blocks-claim", store,
        lambda: dependent.handoff("claim", idempotency_key="ordered-task:claim"),
    )
    (workspace / ".trellis/current-task").write_text(
        ".trellis/tasks/dependency-task\n", encoding="utf-8"
    )
    _write_json(workspace / ".trellis/current-task.json", dependency_task)
    dependency = _executor(store, _execution_scope(dependency_task, "original"))
    _seed_plan(dependency, key_prefix="dependency-task", workspace=workspace)
    dependency.handoff("claim", idempotency_key="dependency-task:claim")
    (workspace / "artifact.txt").write_text(dependency_task["expected_artifact"], encoding="utf-8")
    dependency.transition(
        "implementing", data={"files": ["artifact.txt"]},
        idempotency_key="dependency-task:implementing",
    )
    _complete_task(dependency, "dependency-task", workspace, directory / "dependency")
    (workspace / ".trellis/current-task").write_text(
        ".trellis/tasks/ordered-task\n", encoding="utf-8"
    )
    _write_json(workspace / ".trellis/current-task.json", ordered_task)
    claimed = dependent.handoff("claim", idempotency_key="ordered-task:claim")
    _assert(
        directory, "dependency-explicit-retry-after-completion",
        claimed.status == "persisted" and claimed.state == "claimed",
        observed=claimed.to_record(),
        expected="rejected key becomes valid only on an explicit retry after completion",
        evidence=["rejections/dependency-missing-blocks-claim.json"],
    )


def _ordering(store: MemoryStore, worktree: Path, directory: Path) -> None:
    directory.mkdir()
    scope = _scope(
        project_id="handoff-project", worktree_id=str(worktree), task_id="ordering-control",
        session_id="ordering-session", agent_id="ordering-agent", run_id="ordering-run",
    )
    adapter = CodexTrellisAdapter(store, scope)
    first = adapter.capture_receipt(
        source="manual", kind="ordering_probe", payload={"synthetic": True, "source": 30},
        idempotency_key="source-30", sequence=30,
    )
    checkpoint = adapter.sync_checkpoint()
    receipts = [first.to_record()]
    for sequence in (10, 20):
        receipt = adapter.capture_receipt(
            source="manual", kind="ordering_probe",
            payload={"synthetic": True, "source": sequence},
            idempotency_key=f"source-{sequence}", sequence=sequence,
        )
        receipts.append(receipt.to_record())
    outstanding = store.read_events(
        scope, after_cursor=checkpoint.last_persisted_event_cursor
    )
    recovered = store.read_events(scope)
    _write_json(
        directory / "ordering.json",
        {
            "receipts": receipts, "before_checkpoint": checkpoint.to_record(),
            "events": [event.to_record() for event in recovered],
            "outstanding": [event.to_record() for event in outstanding],
            "after_checkpoint": adapter.sync_checkpoint().to_record(),
        },
    )
    _assert(
        directory, "source-order-not-arrival-cursor",
        [event.sequence for event in recovered] == [30, 10, 20]
        and [event.sequence for event in outstanding] == [10, 20]
        and [event.store_sequence for event in recovered] == sorted(
            event.store_sequence for event in recovered
        ),
        observed={
            "source_sequences": [event.sequence for event in recovered],
            "outstanding_sequences": [event.sequence for event in outstanding],
            "cursors": [event.store_sequence for event in recovered],
        },
        expected="arrival cursors increase; late lower source sequences remain consumable",
        evidence=["ordering.json"],
    )
    _reject(
        directory, "conflicting-source-retry", store,
        lambda: adapter.capture_receipt(
            source="manual", kind="ordering_probe", payload={"source": "changed"},
            idempotency_key="source-20", sequence=20,
        ),
    )


def _runtime_snapshot(root: Path, directory: Path) -> dict[str, Any]:
    runtime = Path(executor_module.__file__).resolve().parent
    destination = root / "runtime-snapshot" / "agent_memory"
    destination.mkdir(parents=True)
    runtime_files = {}
    for source in sorted(runtime.glob("*.py")):
        shutil.copy2(source, destination / source.name)
        runtime_files[source.name] = _digest(source)
    shutil.copy2(Path(__file__).resolve(), root / "runtime-snapshot" / Path(__file__).name)
    repository = Path(__file__).resolve().parents[4]
    result = {
        "python": sys.version, "executable": sys.executable,
        "platform": platform.platform(), "pid": os.getpid(),
        "argv": [sys.executable, *sys.argv], "cwd": str(Path.cwd()),
        "pythonpath": os.environ.get("PYTHONPATH"),
        "runtime_path": str(runtime), "runtime_files": runtime_files,
        "fixture_sha256": _digest(Path(__file__).resolve()),
        "head": _command(["git", "rev-parse", "HEAD"], repository, directory),
        "branch": _command(["git", "branch", "--show-current"], repository, directory),
        "dirty_tree": _command(["git", "status", "--porcelain"], repository, directory),
        "synthetic": True,
        "limits": [
            "controlled local L2 only; no host/installation/cross-version validation",
            "process kill is not a power-loss or filesystem durability proof",
        ],
    }
    _write_json(directory / "runtime.json", result)
    return result


def _export(root: Path, destination: Path, result: dict[str, Any]) -> None:
    shutil.copytree(root, destination / "raw", symlinks=True)
    assertions = [
        _read_json(path)
        for path in sorted((destination / "raw").rglob("assertions/*.json"))
    ]
    _write_json(destination / "assertion-matrix.json", assertions)
    _write_json(destination / "result.json", result)
    (destination / "README.md").write_text(
        "# Synthetic controlled handoff evidence\n\n"
        "Local L2 only, not real-host acceptance. Failed runs are retained.\n"
        "Verify raw files against manifest.json before interpreting assertions.\n"
        "raw/ retains runtime/fixture snapshots, the disposable Git repository,\n"
        "both worktrees, task/plan/handoff files, ledger/checkpoints, commands,\n"
        "process exits/stdout/stderr and before/after observations.\n"
        "Original absolute temp paths map to the same relative paths under raw/.\n"
        "Git worktree .git pointers are raw evidence, not relocated live registrations.\n",
        encoding="utf-8",
    )
    manifest = {
        str(path.relative_to(destination)): {
            "sha256": _digest(path), "bytes": path.stat().st_size
        }
        for path in sorted(destination.rglob("*"))
        if path.is_file() and not path.is_symlink()
    }
    _write_json(destination / "manifest.json", manifest)


def run(evidence_dir: Path | None = None) -> dict[str, Any]:
    destination = None
    if evidence_dir is not None:
        evidence_dir.mkdir(parents=True, exist_ok=True)
        destination = evidence_dir / f"handoff-{time.time_ns()}-{os.getpid()}"
        destination.mkdir()
    result: dict[str, Any] = {
        "fixture": "v0.3-controlled-handoff", "status": "failed",
        "synthetic": True, "evidence_level": "L2 local controlled processes",
    }
    if destination is not None:
        result["evidence_dir"] = str(destination)
    with tempfile.TemporaryDirectory(prefix="agent-memory-handoff-") as temporary:
        root = Path(temporary)
        directory = root / "observations"
        directory.mkdir()
        try:
            _runtime_snapshot(root, directory)
            worktrees = _prepare_git_worktrees(root, directory)
            store = MemoryStore(root / "store")
            _claims(store, worktrees[0], directory / "claim-races")
            _schedule(worktrees, store, reverse=False, directory=directory / "forward")
            _schedule(worktrees, store, reverse=True, directory=directory / "reverse")
            _dependencies(store, worktrees[0], directory / "dependencies")
            _ordering(store, worktrees[1], directory / "ordering")
            foreign_scope = _scope(
                project_id="foreign-project", worktree_id=str(worktrees[0]),
                task_id="similar-task-reverse", session_id="foreign-session",
                agent_id="foreign-agent", run_id="foreign-run",
            )
            _executor(store, foreign_scope).record(
                "plan", {"goal": "foreign constraints must stay foreign"},
                idempotency_key="foreign-plan",
            )
            for worktree, suffix in zip(worktrees, ("a", "b")):
                task = _read_json(worktree / ".trellis/tasks/similar-task-reverse/task.json")
                _isolation(
                    store, _execution_scope(task, "resumed"), directory,
                    f"foreign-project-{suffix}-isolated",
                )
            result.update(status="passed", cases=[
                "three synchronized independent-process claim races",
                "forward and actually reversed two-worktree takeovers",
                "SIGKILL before terminal verification and fresh-process consumption",
                "restart-stable approval/delivery/complete receipts without append",
                "missing/foreign/stale source rejection without append",
                "explicit dependency retry and lower source-sequence catch-up",
                "other worktree/source checkpoint and cursor isolation",
                "foreign-project collision control",
            ])
        except Exception as error:
            result["error"] = f"{type(error).__name__}: {error}"
            (directory / "failure-traceback.log").write_text(
                traceback.format_exc(), encoding="utf-8"
            )
            raise
        finally:
            if (root / "repository").exists():
                for worktree in (root / "worktree-a", root / "worktree-b"):
                    if worktree.exists():
                        try:
                            _command(["git", "diff", "--binary"], worktree, directory)
                            _command(["git", "status", "--porcelain"], worktree, directory)
                        except Exception as error:
                            _write_json(directory / "diff-error.json", {"error": str(error)})
            if destination is not None:
                _export(root, destination, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence-dir", type=Path)
    parser.add_argument("--worker", choices=("start", "resume", "replay", "claim"))
    parser.add_argument("--workspace", type=Path)
    args = parser.parse_args()
    if args.worker:
        if args.workspace is None:
            parser.error("--worker requires --workspace")
        return _worker_main(args.worker, args.workspace.resolve())
    try:
        print(json.dumps(run(args.evidence_dir), ensure_ascii=False, sort_keys=True))
        return 0
    except Exception as error:
        print(f"agent-memory-handoff: {type(error).__name__}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

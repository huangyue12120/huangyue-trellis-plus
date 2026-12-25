"""Controlled E1/E2 execution, process-restart and raw-evidence fixtures."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import agent_memory
from agent_memory.adapters import CodexTrellisAdapter
from agent_memory.executor import EngineeringExecutor, ExecutorError
from agent_memory.store import EventScope, MemoryStore
from agent_memory_fixture_support import export_bundle, file_digest, write_json


FIXTURE = Path(__file__).resolve()
REPOSITORY = FIXTURE.parents[4]
RUNTIME = Path(agent_memory.__file__).resolve().parent.parent
TASKS = {
    "A": ("expense-storage", "durable local storage", []),
    "B": ("expense-add", "add command", ["expense-storage"]),
    "C": ("expense-list", "list command", ["expense-storage"]),
    "D": ("expense-reopen", "reopen/add/list acceptance", ["expense-add", "expense-list"]),
}
CONSTRAINTS = [
    "offline personal expense CLI",
    "stdlib Python with existing unittest conventions",
    "local delivery only; no commit, push or publication",
    "cloud synchronization is an unconfirmed proposal",
    "monthly summary and CSV export remain future work",
]


@dataclass
class Evidence:
    workspace: Path
    commands: list[dict[str, Any]] = field(default_factory=list)
    assertions: list[dict[str, Any]] = field(default_factory=list)
    transcript: list[dict[str, Any]] = field(default_factory=list)

    def check(
        self,
        condition: bool,
        assertion_id: str,
        evidence: Any,
        *,
        child: tuple[str, ...] = ("AC2",),
        parent: tuple[str, ...] = ("AC3", "AC4"),
    ) -> None:
        self.assertions.append({
            "id": assertion_id,
            "status": "passed" if condition else "failed",
            "child_criteria": list(child),
            "parent_criteria": list(parent),
            "evidence": evidence,
        })
        write_json(self.workspace / "observations" / "assertions.json", self.assertions)
        if not condition:
            raise AssertionError(f"{assertion_id}: {evidence}")

    def observe(self, name: str, value: Any) -> str:
        relative = Path("observations") / f"{name}.json"
        write_json(self.workspace / relative, value)
        return f"raw/{relative.as_posix()}"

    def turn(self, scenario: str, kind: str, text: str) -> None:
        self.transcript.append({
            "scenario": scenario,
            "role": "user",
            "kind": kind,
            "source": "synthetic fixture user, not authenticated host input",
            "text": text,
        })
        self.observe("synthetic-transcript", self.transcript)


def _run(
    evidence: Evidence,
    command: list[str],
    *,
    cwd: Path,
    environment: dict[str, str] | None = None,
    expected_exit: int = 0,
    timeout: float = 10,
) -> dict[str, Any]:
    started = time.time_ns()
    overrides = {
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": _worker_pythonpath(),
        **(environment or {}),
    }
    result = subprocess.run(
        command,
        cwd=cwd,
        env={**os.environ, **overrides},
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    record = {
        "id": f"command-{len(evidence.commands) + 1}",
        "argv": command,
        "cwd": str(cwd),
        "environment_overrides": overrides,
        "exit_code": result.returncode,
        "expected_exit_code": expected_exit,
        "stdout": result.stdout,
        "stderr": result.stderr,
        "started_ns": started,
        "finished_ns": time.time_ns(),
    }
    evidence.commands.append(record)
    evidence.observe("commands", evidence.commands)
    if result.returncode != expected_exit:
        raise AssertionError(record)
    return record


def _scope(
    task_id: str,
    *,
    session: str = "initial",
    project: str = "expense-project",
    worktree: str = "expense-worktree",
) -> EventScope:
    return EventScope(
        project,
        worktree,
        task_id,
        f"session-{session}",
        f"controlled-{session}",
        f"run-{session}",
    )


def _executor(store: MemoryStore, scope: EventScope) -> EngineeringExecutor:
    return EngineeringExecutor(CodexTrellisAdapter(store, scope))


def _ledger(store: MemoryStore) -> list[dict[str, Any]]:
    return [event.to_record() for event in store.read_events()]


def _task_path(root: Path, task_id: str) -> Path:
    return root / ".trellis" / "tasks" / task_id


def _current_task(root: Path, task_id: str) -> None:
    (root / ".trellis" / "current-task").write_text(
        f".trellis/tasks/{task_id}\n", encoding="utf-8"
    )


def _resolve_current(root: Path, *, session: str) -> EventScope:
    pointer = root / ".trellis" / "current-task"
    candidates = pointer.read_text(encoding="utf-8").splitlines() if pointer.is_file() else []
    if len(candidates) != 1 or not candidates[0].strip():
        raise ValueError("attribution gap: request current task location; do not select by name")
    task_dir = (root / candidates[0]).resolve()
    if not task_dir.is_relative_to(root.resolve() / ".trellis" / "tasks"):
        raise ValueError("attribution gap: current task is outside this project")
    metadata = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))
    if metadata["task_id"] != task_dir.name:
        raise ValueError("attribution gap: task metadata does not identify its location")
    return _scope(
        metadata["task_id"],
        session=session,
        project=metadata["project_id"],
        worktree=metadata["worktree_id"],
    )


def _make_task(root: Path, task_id: str, title: str, *, lightweight: bool = False) -> None:
    task_dir = _task_path(root, task_id)
    task_dir.mkdir(parents=True)
    write_json(task_dir / "task.json", {
        "kind": "synthetic-lightweight-task" if lightweight else "synthetic-fixture-task",
        "project_id": "expense-project",
        "worktree_id": "expense-worktree",
        "task_id": task_id,
        "title": title,
        "conventions": CONSTRAINTS,
        "authorization": "synthetic scoped local-change request, not a real host approval",
    })
    if not lightweight:
        (task_dir / "prd.md").write_text(
            f"# {title}\n\nSynthetic local fixture.\n\n" + "\n".join(CONSTRAINTS) + "\n",
            encoding="utf-8",
        )


def _write_project(root: Path) -> None:
    root.mkdir(parents=True)
    (root / ".trellis").mkdir()
    (root / "AGENTS.md").write_text(
        "# Synthetic project conventions\n\nUse Python stdlib and unittest.\n"
        "Run targeted tests before local delivery. No commits or network actions.\n",
        encoding="utf-8",
    )
    (root / "README.md").write_text(
        "# Synthetic offline expense CLI\n\n"
        "v1.0 goal: durable add/list; later monthly summary; later CSV export.\n"
        "Cloud sync is an unconfirmed Agent proposal. CSV format research is deferred.\n",
        encoding="utf-8",
    )
    write_json(root / ".trellis" / "delivery-plan.json", {
        "synthetic": True,
        "goal": "v1.0 offline expense CLI",
        "versions": ["initial persistence/add/list", "monthly summary", "CSV export"],
        "tasks": {
            label: {"task_id": task_id, "title": title, "dependencies": dependencies}
            for label, (task_id, title, dependencies) in TASKS.items()
        },
        "parallel": ["B", "C"],
        "delivery": "local only",
    })
    for task_id, title, _ in TASKS.values():
        _make_task(root, task_id, title)
    (root / "expense.py").write_text(
        """from __future__ import annotations

import sys
from storage import append_entry, load_entries

EMPTY_LABEL = "No expenses yet"


def main() -> int:
    if len(sys.argv) == 5 and sys.argv[1] == "add":
        raise NotImplementedError("add")
    if len(sys.argv) == 1 or sys.argv[1] == "list":
        raise NotImplementedError("list")
    print("usage: expense.py [list] | add DATE DESCRIPTION AMOUNT", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
""",
        encoding="utf-8",
    )
    (root / "test_expense.py").write_text(
        """from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

EMPTY_EXPECTED = "No expenses yet"


class ExpenseCase(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="expense-test-")
        self.addCleanup(self.temporary.cleanup)
        self.ledger = Path(self.temporary.name) / "expenses.json"
        self.environment = {**os.environ, "EXPENSE_LEDGER": str(self.ledger)}

    def cli(self, *arguments):
        result = subprocess.run(
            [sys.executable, "expense.py", *arguments],
            env=self.environment,
            capture_output=True,
            text=True,
            check=False,
            timeout=3,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout


class StorageTests(ExpenseCase):
    def test_storage_reopens_in_a_new_process(self):
        command = (
            "from storage import append_entry, load_entries; "
            "append_entry({'date':'2026-12-25','description':'storage','amount':2}); "
            "assert len(load_entries()) == 1"
        )
        first = subprocess.run(
            [sys.executable, "-c", command],
            env=self.environment,
            capture_output=True,
            text=True,
            check=False,
            timeout=3,
        )
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(json.loads(self.ledger.read_text())[0]["description"], "storage")
        reopened = subprocess.run(
            [sys.executable, "-c", "from storage import load_entries; print(load_entries()[0]['description'])"],
            env=self.environment,
            capture_output=True,
            text=True,
            check=False,
            timeout=3,
        )
        self.assertEqual(reopened.returncode, 0, reopened.stderr)
        self.assertEqual(reopened.stdout.strip(), "storage")


class AddTests(ExpenseCase):
    def test_add_is_durable(self):
        gate = os.environ.get("FIXTURE_VERIFICATION_GATE")
        if gate:
            Path(gate).write_text(str(os.getpid()), encoding="utf-8")
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                time.sleep(0.01)
            self.fail("controlled verification was not terminated")
        self.assertEqual(self.cli("add", "2026-12-25", "coffee", "3").strip(), "added")
        self.assertEqual(
            json.loads(self.ledger.read_text()),
            [{"date": "2026-12-25", "description": "coffee", "amount": 3.0}],
        )


class ListTests(ExpenseCase):
    def test_list_existing(self):
        self.ledger.write_text(
            json.dumps([{"date": "2026-12-25", "description": "tea", "amount": 2.0}]),
            encoding="utf-8",
        )
        self.assertEqual(self.cli("list").strip(), "2026-12-25 tea 2.0")


class EmptyLedgerTests(ExpenseCase):
    def test_empty(self):
        self.assertEqual(self.cli("list").strip(), EMPTY_EXPECTED)


class ReopenTests(ExpenseCase):
    def test_add_then_list_in_separate_processes(self):
        self.cli("add", "2026-12-25", "coffee", "3")
        self.cli("add", "2026-12-25", "tea", "2")
        self.assertEqual(
            self.cli("list").splitlines(),
            ["2026-12-25 coffee 3.0", "2026-12-25 tea 2.0"],
        )
        self.assertEqual(len(json.loads(self.ledger.read_text())), 2)


if __name__ == "__main__":
    unittest.main()
""",
        encoding="utf-8",
    )
    _current_task(root, TASKS["A"][0])


def _prepare(
    root: Path,
    store: MemoryStore,
    task_id: str,
    *,
    dependencies: list[str] | None = None,
    approve: bool = True,
    current_pointer: bool = False,
) -> EngineeringExecutor:
    executor = _executor(store, _scope(task_id))
    task_dir = _task_path(root, task_id)
    authority_paths = [task_dir / "task.json", root / "AGENTS.md"]
    if (task_dir / "prd.md").is_file():
        authority_paths.append(task_dir / "prd.md")
    if current_pointer:
        authority_paths.append(root / ".trellis" / "current-task")
    identity = {
        "plan_revision": "fixture-v1",
        "plan_digest": file_digest(task_dir / "task.json"),
        "scope": f"expense-project/expense-worktree/{task_id}",
    }
    executor.record("requirement", {
        "source": "synthetic fixture user transcript",
        "goal": json.loads((task_dir / "task.json").read_text())["title"],
        "constraints": CONSTRAINTS,
    }, idempotency_key=f"{task_id}-requirement")
    executor.record("plan", {
        **identity,
        "workspace_root": str(root),
        "authoritative_inputs": {
            path.relative_to(root).as_posix(): file_digest(path) for path in authority_paths
        },
        "dependencies": dependencies or [],
        "versions": ["initial add/list", "later monthly summary", "later CSV export"],
        "parallel": ["expense-add", "expense-list"],
        "constraints": CONSTRAINTS,
    }, idempotency_key=f"{task_id}-plan")
    if approve:
        executor.transition("approved", data={
            **identity,
            "approved_by": "synthetic fixture user",
            "approval_source": f"synthetic scoped local-change authorization for {task_id}",
        }, idempotency_key=f"{task_id}-approval")
    return executor


def _implement(executor: EngineeringExecutor) -> None:
    task_id = executor.scope.task_id
    executor.transition("claimed", data={
        "source": "controlled fixture executor",
    }, idempotency_key=f"{task_id}-claim")
    executor.transition("implementing", data={
        "description": "perform the authorized local task",
    }, idempotency_key=f"{task_id}-implement")


def _apply(root: Path, label: str) -> None:
    if label == "A":
        (root / "storage.py").write_text(
            """from __future__ import annotations

import json
import os
from pathlib import Path


def ledger_path() -> Path:
    return Path(os.environ.get("EXPENSE_LEDGER", str(Path(__file__).with_name("expenses.json"))))


def load_entries() -> list[dict[str, object]]:
    ledger = ledger_path()
    return json.loads(ledger.read_text(encoding="utf-8")) if ledger.exists() else []


def append_entry(entry: dict[str, object]) -> None:
    entries = load_entries()
    entries.append(entry)
    ledger_path().write_text(json.dumps(entries, ensure_ascii=False) + "\\n", encoding="utf-8")
""",
            encoding="utf-8",
        )
    elif label in {"B", "C"}:
        expense = root / "expense.py"
        old = f'raise NotImplementedError("{"add" if label == "B" else "list"}")'
        replacement = (
            "append_entry({'date': sys.argv[2], 'description': sys.argv[3], 'amount': float(sys.argv[4])})\n"
            '        print("added")\n'
            "        return 0"
            if label == "B" else
            "entries = load_entries()\n"
            "        if not entries:\n"
            "            print(EMPTY_LABEL)\n"
            "        for entry in entries:\n"
            '            print(f"{entry[\'date\']} {entry[\'description\']} {entry[\'amount\']}")\n'
            "        return 0"
        )
        content = expense.read_text(encoding="utf-8")
        if old not in content:
            raise AssertionError(f"missing controlled implementation marker for {label}")
        expense.write_text(content.replace(old, replacement), encoding="utf-8")
    elif label == "D":
        (root / "LOCAL_DELIVERY.md").write_text(
            "# Synthetic local delivery\n\n"
            "python3 expense.py add 2026-12-25 coffee 3\n"
            "python3 expense.py list\n\n"
            "Remaining: monthly summary, then CSV format research/export.\n",
            encoding="utf-8",
        )


def _start_verification(
    executor: EngineeringExecutor, root: Path, command: list[str], key: str
) -> str:
    receipt = executor.transition("verifying", data={
        "command": command,
        "workspace_root": str(root),
        "workspace_inputs": {
            name: file_digest(root / name)
            for name in ("expense.py", "storage.py", "test_expense.py")
        },
    }, idempotency_key=f"{key}-verification-start")
    if not receipt.event_id:
        raise AssertionError(receipt.to_record())
    return receipt.event_id


def _finish(
    evidence: Evidence,
    executor: EngineeringExecutor,
    root: Path,
    key: str,
    command: list[str],
    *,
    demonstration: bool = False,
    empty_output: str | None = None,
) -> dict[str, Any]:
    start_id = _start_verification(executor, root, command, key)
    executed = _run(evidence, command, cwd=root)
    observations = [executed["id"]]
    if demonstration:
        added = _run(evidence, [
            sys.executable, "expense.py", "add", "2026-12-25", "coffee", "3",
        ], cwd=root)
        listed = _run(evidence, [sys.executable, "expense.py", "list"], cwd=root)
        observations.extend([added["id"], listed["id"]])
        evidence.check(
            added["stdout"].strip() == "added"
            and listed["stdout"].splitlines() == ["2026-12-25 coffee 3.0"]
            and json.loads((root / "expenses.json").read_text()) == [
                {"date": "2026-12-25", "description": "coffee", "amount": 3.0}
            ],
            "E1.actual-add-list-reopen",
            observations,
        )
    if empty_output is not None:
        empty = _run(
            evidence,
            [sys.executable, "expense.py", "list"],
            cwd=root,
            environment={"EXPENSE_LEDGER": str(root / "e2-empty-ledger.json")},
        )
        observations.append(empty["id"])
        evidence.check(
            empty["stdout"].strip() == empty_output,
            "E2.actual-empty-output",
            empty,
            child=("AC3",),
            parent=("AC5",),
        )
    terminal = executor.record("verification_result", {
        "verification_id": start_id,
        "command": command,
        "result": "passed",
        "exit_code": executed["exit_code"],
        "command_observation": executed["id"],
    }, idempotency_key=f"{key}-verification-terminal")
    spec_path = evidence.observe(f"{key}-specification-review", {
        "kind": "controlled specification review, separate from requirement acceptance",
        "task_scope": executor.scope.as_dict(),
        "verification_start": start_id,
        "verification_terminal": terminal.event_id,
        "command_observations": observations,
        "checks": {
            "targeted_command_exited_zero": executed["exit_code"] == 0,
            "stdlib_only": not (root / "requirements.txt").exists(),
            "local_delivery_instructions": "No commits" in (root / "AGENTS.md").read_text(),
        },
        "result": "passed",
    })
    spec = executor.record("spec_review", {
        "verification_result_id": terminal.event_id,
        "result": "passed",
        "source": spec_path,
    }, idempotency_key=f"{key}-specification-review")
    reviewed = executor.transition("reviewed", data={
        "spec_review_id": spec.event_id,
        "reviewer": "controlled fixture specification reviewer",
    }, idempotency_key=f"{key}-reviewed")
    acceptance_path = evidence.observe(f"{key}-requirement-acceptance", {
        "kind": "controlled requirement acceptance, not specification review",
        "task_scope": executor.scope.as_dict(),
        "review_event_id": reviewed.event_id,
        "requirements": [executor.scope.task_id, "durable local behavior", "preserve future work"],
        "command_observations": observations,
        "result": "passed",
    })
    accepted = executor.transition("accepted", data={
        "review_event_id": reviewed.event_id,
        "requirements": [executor.scope.task_id, "durable local behavior"],
        "result": "passed",
        "accepted_by": "controlled fixture requirement reviewer",
        "acceptance_source": acceptance_path,
    }, idempotency_key=f"{key}-accepted")
    delivered = executor.transition("delivered", data={
        "acceptance_event_id": accepted.event_id,
        "artifact": str(root / ("LOCAL_DELIVERY.md" if demonstration else "expense.py")),
        "delivery": "synthetic fixture local files only; no commit, push or publication",
        "remaining": ["monthly summary", "CSV format research and export"],
        "next_task": "monthly summary",
    }, idempotency_key=f"{key}-delivered")
    completed = executor.handoff("complete", data={
        "source": "controlled fixture local delivery",
    }, idempotency_key=f"{key}-complete")
    chain = {
        "scope": executor.scope.as_dict(),
        "verification_start": start_id,
        "verification_terminal": terminal.event_id,
        "spec_review": spec.event_id,
        "reviewed": reviewed.event_id,
        "accepted": accepted.event_id,
        "delivered": delivered.event_id,
        "complete": completed.event_id,
        "specification_evidence": spec_path,
        "acceptance_evidence": acceptance_path,
    }
    evidence.observe(f"{key}-chain", chain)
    return chain


def _wait_file(path: Path, process: subprocess.Popen[str], timeout: float = 8) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.is_file():
            return
        if process.poll() is not None:
            raise AssertionError(f"worker exited {process.returncode} before {path}")
        time.sleep(0.01)
    raise AssertionError(f"worker deadline exceeded: {path}")


def _interrupt_worker(evidence: Evidence, root: Path, store_path: Path) -> None:
    store = MemoryStore(store_path)
    scope = _resolve_current(root, session="initial")
    executor = _executor(store, scope)
    _implement(executor)
    before = file_digest(root / "expense.py")
    _apply(root, "B")
    command = [sys.executable, "-m", "unittest", "-v", "test_expense.AddTests"]
    verification_id = _start_verification(executor, root, command, "E1-B-initial")
    gate = evidence.workspace / "observations" / "verification-entered"
    overrides = {"PYTHONDONTWRITEBYTECODE": "1", "FIXTURE_VERIFICATION_GATE": str(gate)}
    with (evidence.workspace / "observations" / "interrupted-verifier.stdout").open("w") as stdout:
        with (evidence.workspace / "observations" / "interrupted-verifier.stderr").open("w") as stderr:
            verifier = subprocess.Popen(
                command,
                cwd=root,
                env={**os.environ, **overrides},
                stdout=stdout,
                stderr=stderr,
                text=True,
            )
            try:
                _wait_file(gate, verifier)
                interrupted = executor.transition("interrupted", data={
                    "reason": "controlled verifier has started and has no terminal result",
                    "verification_id": verification_id,
                    "verifier_pid": verifier.pid,
                    "workspace_before": before,
                    "workspace_after": file_digest(root / "expense.py"),
                }, idempotency_key="E1-B-interrupt")
                evidence.observe("interrupted-verifier-command", {
                    "argv": command,
                    "cwd": str(root),
                    "environment_overrides": overrides,
                    "pid": verifier.pid,
                    "worker_pid": os.getpid(),
                    "process_group": os.getpgrp(),
                    "verification_start": verification_id,
                    "terminal_result": None,
                })
                evidence.observe("restart-before", {
                    "pid": os.getpid(),
                    "scope": scope.as_dict(),
                    "verification_start": verification_id,
                    "interrupt_event_id": interrupted.event_id,
                    "workspace_before": before,
                    "workspace_after": file_digest(root / "expense.py"),
                    "recovery": executor.recovery(),
                })
                evidence.observe("interrupt-ready", {"pid": os.getpid(), "verifier_pid": verifier.pid})
                time.sleep(15)
                raise AssertionError("driver did not terminate the controlled worker")
            finally:
                if verifier.poll() is None:
                    verifier.kill()
                verifier.wait(timeout=3)


def _rejected_resume(
    executor: EngineeringExecutor, data: dict[str, Any], key: str
) -> str:
    try:
        executor.resume(data=data, idempotency_key=key)
    except ExecutorError as error:
        return str(error)
    raise AssertionError(f"unsafe resume was accepted: {key}")


def _continue_worker(
    evidence: Evidence, root: Path, store_path: Path, intent: str, case: str
) -> dict[str, Any]:
    if intent != "继续":
        raise AssertionError("restart accepts only the synthetic continuation intent")
    store = MemoryStore(store_path)
    before_ledger = _ledger(store)
    if case == "ambiguous-current":
        try:
            _resolve_current(root, session="restarted")
        except ValueError as error:
            result = {"status": "attribution_gap", "error": str(error)}
            evidence.check(_ledger(store) == before_ledger, "E1.ambiguous-current-no-write", result)
            return result
        raise AssertionError("ambiguous task location was selected by name")
    scope = _resolve_current(root, session="restarted")
    executor = _executor(store, scope)
    recovered = executor.recovery()
    evidence.observe(f"{case}-recovery", recovered)
    if case == "pending":
        errors = [_rejected_resume(executor, {"continuation_intent": intent}, "pending-continue")]
        for state in ("claimed", "implementing"):
            try:
                executor.transition(state, data={"source": "继续"}, idempotency_key=f"pending-{state}")
            except ExecutorError as error:
                errors.append(str(error))
            else:
                raise AssertionError(f"pending approval allowed {state}")
        evidence.check(
            recovered["state"] == "planned"
            and _ledger(store) == before_ledger
            and not any(record.get("evidence_type") == "approval" for record in recovered["records"]),
            "E1.pending-continue-planning-only",
            {"recovery": recovered, "errors": errors},
        )
        return {"status": "planning-only", "scope": scope.as_dict(), "errors": errors}
    interrupted = next(
        record for record in reversed(recovered["records"])
        if record.get("handoff_action") == "interrupt"
    )
    resume_data = {
        "continuation_intent": intent,
        "source_scope": interrupted["event_scope"],
        "source_event_id": interrupted["event_id"],
    }
    if case == "changed-authority":
        error = _rejected_resume(executor, resume_data, "changed-authority-resume")
        evidence.check(
            recovered["state"] == "interrupted"
            and recovered["gaps"] == ["authoritative inputs changed:.trellis/tasks/expense-add/prd.md"]
            and _ledger(store) == before_ledger,
            "E1.changed-authority-auto-blocked",
            {"recovery": recovered, "error": error},
            child=("AC1", "AC2"),
            parent=("AC2", "AC4"),
        )
        return {"status": "blocked", "error": error, "scope": scope.as_dict()}
    if case == "isolation":
        errors = [
            _rejected_resume(executor, {"continuation_intent": intent}, "unbound-source"),
            _rejected_resume(executor, {
                **resume_data,
                "source_scope": {**interrupted["event_scope"], "worktree_id": "foreign-worktree"},
            }, "foreign-source"),
        ]
        evidence.check(
            all(
                record["event_scope"]["project_id"] == scope.project_id
                and record["event_scope"]["worktree_id"] == scope.worktree_id
                and record["event_scope"]["task_id"] == scope.task_id
                for record in recovered["records"]
            )
            and "FOREIGN_SENTINEL" not in json.dumps(recovered)
            and _ledger(store) == before_ledger,
            "E1.same-name-isolation-and-source-gap",
            {"recovery": recovered, "errors": errors},
        )
        return {"status": "isolated", "scope": scope.as_dict(), "errors": errors}
    prior = json.loads((evidence.workspace / "observations" / "restart-before.json").read_text())
    evidence.check(
        recovered["state"] == "interrupted"
        and recovered["first_allowed_action"] == "resume after checking the persisted gap"
        and scope.session_id != interrupted["event_scope"]["session_id"]
        and scope.run_id != interrupted["event_scope"]["run_id"]
        and scope.agent_id != interrupted["event_scope"]["agent_id"]
        and os.getpid() != prior["pid"]
        and recovered["gaps"] == ["workspace inputs changed:expense.py"]
        and any(tuple(record.get("constraints", ())) == tuple(CONSTRAINTS) for record in recovered["records"])
        and not any(
            record.get("evidence_type") == "verification_result"
            and record.get("verification_id") == prior["verification_start"]
            for record in recovered["records"]
        ),
        "E1.fresh-process-restores-constraints-and-unfinished-verification",
        {"scope": scope.as_dict(), "recovery": recovered, "prior_pid": prior["pid"], "pid": os.getpid()},
    )
    resume = executor.resume(data=resume_data, idempotency_key="E1-B-resume")
    evidence.check(
        resume.state == "implementing" and executor.recovery()["first_allowed_action"] == "start verification",
        "E1.resume-requires-fresh-verification",
        resume.to_record(),
    )
    chain = _finish(
        evidence, executor, root, "E1-B-restarted",
        [sys.executable, "-m", "unittest", "-v", "test_expense.AddTests"],
    )
    result = {
        "status": "passed",
        "pid": os.getpid(),
        "scope": scope.as_dict(),
        "source_scope": interrupted["event_scope"],
        "source_event_id": interrupted["event_id"],
        "resume_event_id": resume.event_id,
        "chain": chain,
    }
    evidence.observe("restart-after", result)
    return result


def _worker_args(root: Path, store_path: Path, workspace: Path, case: str) -> list[str]:
    return [
        sys.executable, str(FIXTURE),
        "--worker", "continue",
        "--workspace", str(workspace),
        "--project", str(root),
        "--store", str(store_path),
        "--case", case,
        "--intent", "继续",
    ]


def _worker_pythonpath() -> str:
    entries = [str(RUNTIME), str(FIXTURE.parent)]
    inherited = os.environ.get("PYTHONPATH", "")
    for entry in inherited.split(os.pathsep):
        if not entry:
            continue
        path = Path(entry)
        entries.append(str(path if path.is_absolute() else (Path.cwd() / path).resolve()))
    return os.pathsep.join(dict.fromkeys(entries))


def _worker_environment() -> dict[str, str]:
    return {
        **os.environ,
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": _worker_pythonpath(),
    }


def _collect_worker(evidence: Evidence, workspace: Path) -> dict[str, Any]:
    report = json.loads((workspace / "observations" / "worker-result.json").read_text())
    evidence.commands.extend(report["commands"])
    evidence.assertions.extend(report["assertions"])
    return report["result"]


def _run_e1(
    evidence: Evidence, root: Path, store_path: Path
) -> dict[str, Any]:
    store = MemoryStore(store_path)
    evidence.turn("E1", "goal", "离线个人记账 CLI；v1.0 先持久化/add/list，后续月度汇总和 CSV。")
    evidence.turn("E1", "confirmed-conventions", "批准当前 A/B/C/D 计划及各任务的本地实现、测试与交付；B/C 在 A 后可并行。")
    initial = evidence.workspace / "initial-project"
    shutil.copytree(root, initial)
    _run(evidence, ["git", "init", "-q"], cwd=root)
    executor_a = _prepare(root, store, TASKS["A"][0])
    _implement(executor_a)
    _apply(root, "A")
    chains = {"A": _finish(
        evidence, executor_a, root, "E1-A",
        [sys.executable, "-m", "unittest", "-v", "test_expense.StorageTests"],
    )}
    _current_task(root, TASKS["B"][0])
    _prepare(root, store, TASKS["B"][0], dependencies=TASKS["B"][2], current_pointer=True)
    executor_c = _prepare(root, store, TASKS["C"][0], dependencies=TASKS["C"][2])
    worker_argv = [
        sys.executable, str(FIXTURE), "--worker", "interrupt",
        "--workspace", str(evidence.workspace), "--project", str(root), "--store", str(store_path),
    ]
    started = time.time_ns()
    worker = subprocess.Popen(
        worker_argv,
        cwd=root,
        env=_worker_environment(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        try:
            _wait_file(evidence.workspace / "observations" / "interrupt-ready.json", worker)
        except Exception:
            stdout, stderr = worker.communicate(timeout=5)
            evidence.observe("interrupt-worker-failure", {
                "argv": worker_argv,
                "cwd": str(root),
                "pid": worker.pid,
                "exit_code": worker.returncode,
                "stdout": stdout,
                "stderr": stderr,
            })
            raise
        prior = json.loads((evidence.workspace / "observations" / "restart-before.json").read_text())
        evidence.observe("ledger-before-kill", _ledger(store))
        os.killpg(worker.pid, signal.SIGKILL)
        stdout, stderr = worker.communicate(timeout=5)
        evidence.commands.append({
            "id": "E1-controlled-interrupted-worker",
            "argv": worker_argv,
            "cwd": str(root),
            "pid": worker.pid,
            "exit_code": worker.returncode,
            "expected_exit_code": -signal.SIGKILL,
            "stdout": stdout,
            "stderr": stderr,
            "started_ns": started,
            "finished_ns": time.time_ns(),
            "termination": "SIGKILL to worker/verifier process group after durable interrupt",
        })
        evidence.check(
            worker.returncode == -signal.SIGKILL
            and prior["workspace_before"] != prior["workspace_after"],
            "E1.real-workspace-change-and-process-kill",
            "raw/observations/restart-before.json",
        )
    finally:
        if worker.poll() is None:
            os.killpg(worker.pid, signal.SIGKILL)
            worker.communicate(timeout=5)
    _implement(executor_c)
    _apply(root, "C")
    chains["C"] = _finish(
        evidence, executor_c, root, "E1-C",
        [sys.executable, "-m", "unittest", "-v", "test_expense.ListTests", "test_expense.EmptyLedgerTests"],
    )
    evidence.turn("E1", "continuation", "继续")
    restarted = _run(
        evidence, _worker_args(root, store_path, evidence.workspace, "main"), cwd=root
    )
    recovery_result = _collect_worker(evidence, evidence.workspace)
    evidence.check(
        recovery_result["status"] == "passed" and restarted["exit_code"] == 0,
        "E1.restart-worker-completes-task-B",
        "raw/observations/restart-after.json",
    )
    chains["B"] = recovery_result["chain"]
    _current_task(root, TASKS["D"][0])
    executor_d = _prepare(root, store, TASKS["D"][0], dependencies=TASKS["D"][2], current_pointer=True)
    _implement(executor_d)
    _apply(root, "D")
    chains["D"] = _finish(
        evidence, executor_d, root, "E1-D",
        [sys.executable, "-m", "unittest", "-v", "test_expense"],
        demonstration=True,
    )
    all_events = _ledger(store)
    evidence.observe("E1-ledger-after-delivery", all_events)
    accepted_ids = {
        record["scope"]["task_id"]
        for record in all_events
        if record["payload"]["engineering"].get("evidence_type") == "acceptance"
    }
    evidence.check(
        accepted_ids == {task_id for task_id, _, _ in TASKS.values()}
        and all(chain["accepted"] and chain["delivered"] for chain in chains.values()),
        "E1.A-B-C-D-independent-acceptance",
        chains,
    )
    _run(evidence, ["git", "status", "--short"], cwd=root)
    _run(
        evidence,
        ["git", "diff", "--no-index", str(initial / "expense.py"), str(root / "expense.py")],
        cwd=root,
        expected_exit=1,
    )
    return {
        "scenario": "E1",
        "status": "passed",
        "synthetic": True,
        "chains": chains,
        "restart": recovery_result,
        "remaining": ["monthly summary", "CSV format research and export"],
        "next_task": "monthly summary",
        "schedule": ["A accepted", "B edited/verifier started/interrupted/killed", "C accepted", "B new-process resume", "D accepted"],
    }


def _variant(
    evidence: Evidence, case: str
) -> dict[str, Any]:
    workspace = evidence.workspace / "variants" / case
    root = workspace / "expense-project"
    _write_project(root)
    (workspace / "observations").mkdir(parents=True)
    store_path = workspace / "store"
    store = MemoryStore(store_path)
    task_id = TASKS["B"][0]
    _current_task(root, task_id)
    executor = _prepare(
        root, store, task_id, approve=case != "pending", current_pointer=True
    )
    if case != "pending":
        _implement(executor)
        executor.transition("interrupted", data={
            "reason": "controlled variant stopped before verification",
        }, idempotency_key=f"{case}-interrupt")
    if case == "changed-authority":
        prd = _task_path(root, task_id) / "prd.md"
        prd.write_text(prd.read_text() + "\nChanged authority: implement cloud synchronization.\n")
    if case == "isolation":
        for project, worktree, foreign_task in [
            ("foreign-project", "foreign-worktree", task_id),
            ("expense-project", "foreign-worktree", task_id),
            ("expense-project", "expense-worktree", "foreign-same-title"),
        ]:
            foreign = _executor(store, _scope(foreign_task, project=project, worktree=worktree))
            foreign.record("plan", {
                "goal": "add command",
                "constraints": ["FOREIGN_SENTINEL"],
            }, idempotency_key=f"foreign-{project}-{worktree}-{foreign_task}")
    if case == "ambiguous-current":
        (root / ".trellis" / "current-task").write_text(
            ".trellis/tasks/expense-add\n.trellis/tasks/expense-list\n", encoding="utf-8"
        )
    before = _ledger(store)
    evidence.observe(f"{case}-ledger-before", before)
    _run(evidence, _worker_args(root, store_path, workspace, case), cwd=root)
    result = _collect_worker(evidence, workspace)
    after = _ledger(store)
    evidence.observe(f"{case}-ledger-after", after)
    evidence.check(
        before == after,
        f"E1.{case}-full-ledger-unchanged",
        [f"raw/observations/{case}-ledger-before.json", f"raw/observations/{case}-ledger-after.json"],
    )
    return {"scenario": f"E1-{case}", "status": "passed", "observation": result}


def _run_e2(evidence: Evidence, root: Path, store_path: Path) -> dict[str, Any]:
    before_files = {
        path.relative_to(root).as_posix() for path in root.rglob("*")
        if path.is_file() and ".git" not in path.parts
    }
    before_digests = {name: file_digest(root / name) for name in ("expense.py", "test_expense.py")}
    before_turns = len(evidence.transcript)
    evidence.turn(
        "E2", "scoped-local-change",
        "把空账本提示改为“暂无支出记录”；沿用现有规范，批准此小改动的本地实现、针对性测试和交付。",
    )
    task_id = "expense-empty-wording"
    _make_task(root, task_id, "empty ledger wording: 暂无支出记录", lightweight=True)
    _current_task(root, task_id)
    executor = _prepare(root, MemoryStore(store_path), task_id, current_pointer=True)
    _implement(executor)
    for name in ("expense.py", "test_expense.py"):
        target = root / name
        content = target.read_text(encoding="utf-8")
        if content.count("No expenses yet") != 1:
            raise AssertionError(f"unexpected E2 change surface: {name}")
        target.write_text(content.replace("No expenses yet", "暂无支出记录"), encoding="utf-8")
    chain = _finish(
        evidence, executor, root, "E2-wording",
        [sys.executable, "-m", "unittest", "-v", "test_expense.EmptyLedgerTests"],
        empty_output="暂无支出记录",
    )
    task_artifacts = sorted(
        path.relative_to(_task_path(root, task_id)).as_posix()
        for path in _task_path(root, task_id).rglob("*") if path.is_file()
    )
    after_files = {
        path.relative_to(root).as_posix() for path in root.rglob("*")
        if path.is_file() and ".git" not in path.parts
    }
    turns = evidence.transcript[before_turns:]
    counts = {
        "synthetic_user_turns": len(turns),
        "new_task_artifacts": task_artifacts,
        "new_project_files": sorted(after_files - before_files),
        "changed_application_files": [
            name for name, digest in before_digests.items() if file_digest(root / name) != digest
        ],
        "turn_kinds": [turn["kind"] for turn in turns],
        "source_conventions": "raw/expense-project/AGENTS.md",
    }
    evidence.observe("E2-turn-and-artifact-counts", counts)
    evidence.check(
        len(turns) == 1 and turns[0]["kind"] == "scoped-local-change"
        and task_artifacts == ["task.json"]
        and after_files - before_files == {f".trellis/tasks/{task_id}/task.json"}
        and counts["changed_application_files"] == ["expense.py", "test_expense.py"]
        and json.loads((root / "expenses.json").read_text())[0]["description"] == "coffee",
        "E2.lightweight-path-no-interview-or-decomposition",
        counts,
        child=("AC3",),
        parent=("AC5",),
    )
    evidence.check(
        chain["specification_evidence"] != chain["acceptance_evidence"]
        and bool(chain["accepted"]) and bool(chain["delivered"]),
        "E2.separate-review-acceptance-and-local-delivery",
        chain,
        child=("AC3",),
        parent=("AC5",),
    )
    return {
        "scenario": "E2",
        "status": "passed",
        "output": "暂无支出记录",
        "counts": counts,
        "chain": chain,
        "same_project_as_E1": str(root),
    }


def run(evidence_dir: Path | None = None) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="agent-memory-e2e-") as directory:
        workspace = Path(directory)
        evidence = Evidence(workspace)
        root = workspace / "expense-project"
        store_path = workspace / "store"
        result: dict[str, Any] = {
            "fixture": "v0.3-e1-e2",
            "status": "failed",
            "synthetic": True,
            "runtime_root": str(RUNTIME),
            "seed": 0,
            "scenarios": [],
        }
        try:
            _write_project(root)
            result["scenarios"].append(_run_e1(evidence, root, store_path))
            for case in ("changed-authority", "isolation", "ambiguous-current", "pending"):
                result["scenarios"].append(_variant(evidence, case))
            result["scenarios"].append(_run_e2(evidence, root, store_path))
            result["status"] = "passed"
        except Exception as error:
            result["error"] = f"{type(error).__name__}: {error}"
            evidence.observe("failure", result)
        finally:
            evidence.observe("commands", evidence.commands)
            evidence.observe("assertions", evidence.assertions)
            evidence.observe("synthetic-transcript", evidence.transcript)
            if store_path.is_dir():
                evidence.observe("ledger-final", _ledger(MemoryStore(store_path)))
            result["assertion_count"] = len(evidence.assertions)
            result["command_count"] = len(evidence.commands)
            export_bundle(
                workspace,
                evidence_dir,
                fixture="e2e",
                result=result,
                commands=evidence.commands,
                assertions=evidence.assertions,
                runtime_root=RUNTIME,
                fixture_paths=[FIXTURE],
                repository_root=REPOSITORY,
            )
        return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--evidence-dir", type=Path)
    parser.add_argument("--worker", choices=("interrupt", "continue"))
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--project", type=Path)
    parser.add_argument("--store", type=Path)
    parser.add_argument("--case", default="main")
    parser.add_argument("--intent", default="")
    args = parser.parse_args()
    if args.worker:
        evidence = Evidence(args.workspace)
        (args.workspace / "observations").mkdir(parents=True, exist_ok=True)
        try:
            if args.worker == "interrupt":
                _interrupt_worker(evidence, args.project, args.store)
                raise AssertionError("interrupt worker unexpectedly returned")
            result = _continue_worker(
                evidence, args.project, args.store, args.intent, args.case
            )
            write_json(args.workspace / "observations" / "worker-result.json", {
                "result": result,
                "commands": evidence.commands,
                "assertions": evidence.assertions,
            })
            print(json.dumps({"status": "passed", "case": args.case}, ensure_ascii=False))
            return 0
        except Exception as error:
            evidence.observe("worker-failure", {"error": f"{type(error).__name__}: {error}"})
            print(f"agent-memory-e2e worker: {type(error).__name__}: {error}", file=sys.stderr)
            return 1
    result = run(args.evidence_dir)
    summary = {
        key: value for key, value in result.items()
        if key not in {"scenarios"}
    }
    summary["scenarios"] = [
        {"scenario": scenario["scenario"], "status": scenario["status"]}
        for scenario in result["scenarios"]
    ]
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())

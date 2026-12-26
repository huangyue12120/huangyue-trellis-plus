"""Independent L1/L2 oracle for opt-in verification evidence.

Usage:
    PYTHONPATH=.trellis/scripts python3 agent-memory-verification.py --evidence-dir DIR
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

import agent_memory
from agent_memory import VerificationError, VerificationLedger, collect_inputs
from agent_memory.adapters import CodexTrellisAdapter
from agent_memory.store import EventScope, MemoryStore
from agent_memory_fixture_support import export_bundle, write_json


FIXTURE = Path(__file__).resolve()
MATRIX = FIXTURE.parent / "fixtures/agent-memory-verification-cases.json"
REPOSITORY = FIXTURE.parents[4]
RUNTIME = Path(agent_memory.__file__).resolve().parent.parent
SECRET = "private-fixture-environment-value"
APP = '''from __future__ import annotations
import argparse
import json
from pathlib import Path
parser = argparse.ArgumentParser()
parser.add_argument("--title", required=True)
parser.add_argument("--output", required=True)
arguments = parser.parse_args()
if not arguments.title.strip():
    parser.error("title must not be empty")
Path(arguments.output).write_text(
    json.dumps({"title": arguments.title, "saved": True}) + "\\n", encoding="utf-8"
)
print("saved:" + arguments.title)
'''
CHECKER = '''import json
import sys
print(json.dumps(sys.argv[1] == "hello"))
'''


class Evidence:
    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace
        self.commands: list[dict[str, Any]] = []
        self.assertions: list[dict[str, Any]] = []
        self.observations = workspace / "observations"
        self.observations.mkdir()

    def expect(self, name: str, actual: Any, expected: Any) -> None:
        assertion = {"name": name, "expected": expected, "actual": actual,
                     "passed": actual == expected}
        self.assertions.append(assertion)
        assert assertion["passed"], json.dumps(assertion, sort_keys=True, default=str)

    def observe(self, name: str, value: Any) -> None:
        write_json(self.observations / f"{name}.json", value)

    def run(self, command: list[str], cwd: Path, *, data: Any = None) -> dict[str, Any]:
        environment = os.environ.copy()
        existing_pythonpath = environment.get("PYTHONPATH")
        environment["PYTHONPATH"] = (
            str(RUNTIME)
            if not existing_pythonpath
            else str(RUNTIME) + os.pathsep + existing_pythonpath
        )
        result = subprocess.run(
            command, cwd=cwd, input=None if data is None else json.dumps(data),
            capture_output=True, text=True, timeout=15, check=False, env=environment,
        )
        observation = {
            "argv": command, "cwd": str(cwd), "input": data,
            "exit_code": result.returncode, "stdout": result.stdout, "stderr": result.stderr,
        }
        self.commands.append(observation)
        return observation


def scope(**changes: str) -> EventScope:
    fields = {
        "project_id": "verification-project", "worktree_id": "verification-worktree",
        "task_id": "verification-task", "session_id": "session-one",
        "agent_id": "agent-one", "run_id": "run-one",
    }
    fields.update(changes)
    return EventScope.from_mapping(fields)


def ledger_at(path: Path, source: EventScope | None = None) -> VerificationLedger:
    return VerificationLedger(CodexTrellisAdapter(MemoryStore(path), source or scope()))


def project(root: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    root.mkdir(parents=True)
    (root / "app.py").write_text(APP, encoding="utf-8")
    (root / "checker.py").write_text(CHECKER, encoding="utf-8")
    (root / "dependency.lock").write_text("dependency=1\n", encoding="utf-8")
    (root / "config.json").write_text('{"enabled":true}\n', encoding="utf-8")
    (root / "working.patch").write_text("explicit clean diff\n", encoding="utf-8")
    (root / "alternate").mkdir()
    (root / "evidence").mkdir()
    command = [sys.executable, "app.py", "--title", "hello",
               "--output", "evidence/notes.json"]
    inputs = {
        "schema_version": 1, "root": str(root), "cwd": ".", "command": command,
        "sources": ["app.py", "checker.py"], "uncommitted": ["working.patch"],
        "dependency_locks": ["dependency.lock"], "configuration": ["config.json"],
        "environment": {"FIXTURE_SECRET": SECRET},
        "toolchain": {"python": sys.version, "checker": "fixture-1"},
        "test_scope": ["save-note"], "workspace_state": {"revision": "fixture-one", "diff": "clean"},
        "impact": "known",
    }
    plan = {
        "schema_version": 1, "version": "plan-one", "checker_version": "checker-one",
        "requirements": [{"id": "R-save", "user_entry": "note-cli save --title hello",
                          "checks": ["save-note"]}],
        "checks": [{
            "id": "save-note", "command": command,
            "assertions": [
                {"id": "stdout", "artifact": "stdout.txt", "kind": "observable",
                 "expected": "saved:hello\n"},
                {"id": "saved-title", "artifact": "notes.json", "kind": "side_effect",
                 "format": "json", "pointer": "/title", "expected": "hello"},
                {"id": "saved-flag", "artifact": "notes.json", "kind": "side_effect",
                 "format": "json", "pointer": "/saved", "expected": True},
            ],
        }],
        "controls": [
            {"id": "positive", "artifact": "positive.json", "format": "json", "expected": True},
            {"id": "negative", "artifact": "negative.json", "format": "json", "expected": False},
        ],
        "uncovered": [],
    }
    return inputs, plan


def execute(evidence: Evidence, root: Path, inputs: dict[str, Any]) -> int:
    result = evidence.run(inputs["command"], root)
    (root / "evidence/stdout.txt").write_text(result["stdout"], encoding="utf-8")
    (root / "evidence/stderr.txt").write_text(result["stderr"], encoding="utf-8")
    write_json(root / "evidence/process.json", result)
    for value, artifact in (("hello", "positive.json"), ("counterexample", "negative.json")):
        control = evidence.run([sys.executable, "checker.py", value], root)
        evidence.expect(f"{root.name}:{artifact}:exit", control["exit_code"], 0)
        (root / "evidence" / artifact).write_text(control["stdout"], encoding="utf-8")
    return result["exit_code"]


def terminal_data(root: Path, verification_id: str, start_id: str, *,
                  result: str = "passed", exit_code: int | None = 0) -> dict[str, Any]:
    return {
        "schema_version": 1, "verification_id": verification_id,
        "start_event_id": start_id, "result": result, "exit_code": exit_code,
        "evidence_root": str(root / "evidence"),
        "artifacts": ["stdout.txt", "notes.json", "positive.json", "negative.json"],
    }


def seed(evidence: Evidence, name: str, *,
         plan_change: Callable[[dict[str, Any]], None] | None = None,
         checker: str | None = None, terminal: bool = True,
         terminal_result: str = "passed") -> dict[str, Any]:
    root = evidence.workspace / name
    inputs, plan = project(root)
    if checker is not None:
        (root / "checker.py").write_text(checker, encoding="utf-8")
    if plan_change is not None:
        plan_change(plan)
    store_path = root / "store"
    ledger = ledger_at(store_path)
    verification_id = f"verification-{name}"
    start_data = {"schema_version": 1, "verification_id": verification_id,
                  "inputs": inputs, "plan": plan}
    start = ledger.start(start_data, idempotency_key=f"{name}-start")
    exit_code = execute(evidence, root, inputs)
    evidence.expect(f"{name}:real-entry-exit", exit_code, 0)
    end_data = terminal_data(
        root, verification_id, start.event_id, result=terminal_result,
        exit_code=0 if terminal_result == "passed" else None,
    )
    end = ledger.terminal(end_data, idempotency_key=f"{name}-terminal") if terminal else None
    evidence.observe(f"{name}-input", {"inputs": inputs, "plan": plan,
                                     "start": start.to_record(),
                                     "terminal": None if end is None else end.to_record()})
    return {
        "root": root, "inputs": inputs, "plan": plan, "ledger": ledger,
        "store": store_path, "verification_id": verification_id,
        "start": start, "start_data": start_data, "terminal": end, "terminal_data": end_data,
    }


def assess(case: dict[str, Any], **options: Any) -> dict[str, Any]:
    return case["ledger"].assess(case["verification_id"], case["inputs"], case["plan"], **options)


def boundary(evidence: Evidence, name: str, result: dict[str, Any]) -> None:
    evidence.expect(f"{name}:final-rerun", result["final_acceptance_rerun_required"], True)
    evidence.expect(f"{name}:not-accepted", result["acceptance"], "not_granted")


def matrix(evidence: Evidence) -> dict[str, Any]:
    labels = json.loads(MATRIX.read_text(encoding="utf-8"))["cases"]
    results = []
    for label in labels:
        name = label["id"]
        case = seed(evidence, name, terminal=name != "interrupted-start")
        root, inputs, plan = case["root"], case["inputs"], case["plan"]
        if name == "source-bytes":
            (root / "app.py").write_text(APP + "\nprint('changed')\n", encoding="utf-8")
        elif name == "source-set":
            (root / "extra.py").write_text("extra = True\n", encoding="utf-8")
            inputs["sources"].append("extra.py")
        elif name == "uncommitted-state":
            (root / "working.patch").write_text("changed diff\n", encoding="utf-8")
            inputs["workspace_state"]["diff"] = "changed"
        elif name == "dependency-lock":
            (root / "dependency.lock").write_text("dependency=2\n", encoding="utf-8")
        elif name == "configuration":
            (root / "config.json").write_text('{"enabled":false}\n', encoding="utf-8")
        elif name == "command":
            inputs["command"] = [*inputs["command"], "--changed"]
        elif name == "working-directory":
            inputs["cwd"] = "alternate"
        elif name == "environment":
            inputs["environment"]["FIXTURE_SECRET"] = "changed-private-fixture-value"
        elif name == "toolchain":
            inputs["toolchain"]["python"] = "different-python"
        elif name == "test-scope":
            inputs["test_scope"].append("additional-check")
        elif name == "checker-version":
            plan["checker_version"] = "checker-two"
        elif name == "plan-version":
            plan["version"] = "plan-two"
        elif name == "coverage-change":
            plan["requirements"].append({"id": "R-new", "user_entry": "another-entry",
                                         "checks": ["save-note"]})
        elif name == "combined-change":
            inputs["environment"]["MODE"] = "changed"
            plan["checker_version"] = "checker-two"
            (root / "config.json").write_text("{}\n", encoding="utf-8")
        elif name == "missing-source":
            (root / "app.py").unlink()
        elif name in {"missing-source-category", "missing-dependency-category",
                      "missing-configuration-category", "missing-environment"}:
            field = {
                "missing-source-category": "sources",
                "missing-dependency-category": "dependency_locks",
                "missing-configuration-category": "configuration",
                "missing-environment": "environment",
            }[name]
            del inputs[field]
        elif name == "unknown-impact":
            inputs["impact"] = "unknown"
        elif name == "deleted-evidence":
            (root / "evidence/notes.json").unlink()
        elif name == "tampered-evidence":
            (root / "evidence/notes.json").write_text('{"title":"tampered"}\n', encoding="utf-8")
        elif name == "future-input-schema":
            inputs["schema_version"] = 999
        actual = assess(case)
        if name == "unchanged-second-query":
            evidence.expect("unchanged-second-query:stable", assess(case), actual)
        evidence.observe(f"{name}-assessment", actual)
        evidence.expect(f"{name}:classification", actual["applicability"]["status"], label["expected"])
        boundary(evidence, name, actual)
        if label["expected"] == "stale":
            evidence.expect(f"{name}:field-reasons", bool(actual["differences"]), True)
        if label["expected"] == "unknown":
            evidence.expect(f"{name}:unknown-gaps", bool(actual["gaps"]), True)
        results.append({
            **label, "actual": actual["applicability"]["status"],
            "advice_requires_rerun": actual["applicability"]["status"] != "reusable_candidate",
            "final_acceptance_rerun_required": actual["final_acceptance_rerun_required"],
        })
    false_skips = sum(item["necessary_rerun"] and not item["advice_requires_rerun"] for item in results)
    unnecessary = sum(not item["necessary_rerun"] and item["advice_requires_rerun"] for item in results)
    candidates = sum(not item["advice_requires_rerun"] for item in results)
    comparison = {
        "label_source": "preregistered fixture labels, not the production classifier",
        "case_count": len(results), "always_rerun_baseline": len(results),
        "necessary_reruns": sum(item["necessary_rerun"] for item in results),
        "advised_reruns": len(results) - candidates, "candidate_repeated_checks_saved": candidates,
        "incorrect_necessary_skips": false_skips, "unnecessary_rerun_advice": unnecessary,
        "final_acceptance_runs_skipped": 0,
        "limitation": "Synthetic advice comparison only; no automatic skip or real-host productivity claim.",
    }
    evidence.expect("matrix:incorrect-necessary-skips", false_skips, 0)
    evidence.expect("matrix:unnecessary-rerun-advice", unnecessary, 0)
    evidence.expect("matrix:candidates", candidates, 2)
    return {"scenario": "input-matrix", "status": "passed", "cases": results, "comparison": comparison}


def coverage(evidence: Evidence) -> dict[str, Any]:
    cases: list[dict[str, Any]] = []
    baseline = seed(evidence, "coverage-complete")
    actual = assess(baseline)
    evidence.expect("coverage-complete:status", actual["coverage"]["status"], "complete")
    boundary(evidence, "coverage-complete", actual)
    cases.append({"case": "complete", "assessment": actual})

    def missing_requirement(plan: dict[str, Any]) -> None:
        plan["requirements"].append({"id": "R-uncovered", "user_entry": "export-note",
                                     "checks": []})
        plan["uncovered"] = ["R-uncovered"]

    def wrong_assertion(plan: dict[str, Any]) -> None:
        plan["checks"][0]["assertions"][0]["expected"] = "a wrong assertion\n"

    variants = [
        ("coverage-missing-requirement", missing_requirement, None),
        ("coverage-wrong-assertion", wrong_assertion, None),
        ("coverage-constant-checker", None, "import json\nprint(json.dumps(True))\n"),
        ("coverage-interrupted", None, None),
    ]
    for name, plan_change, checker in variants:
        case = seed(evidence, name, plan_change=plan_change, checker=checker,
                    terminal_result="interrupted" if name.endswith("interrupted") else "passed")
        actual = assess(case)
        evidence.observe(f"{name}-assessment", actual)
        evidence.expect(f"{name}:not-complete", actual["coverage"]["status"] != "complete", True)
        evidence.expect(f"{name}:gaps", bool(actual["coverage"]["gaps"]), True)
        boundary(evidence, name, actual)
        cases.append({"case": name, "assessment": actual})
    return {"scenario": "coverage-negative-controls", "status": "passed", "cases": cases}


def reject(evidence: Evidence, name: str, case: dict[str, Any],
           action: Callable[[], Any]) -> None:
    store = MemoryStore(case["store"])
    before = [event.to_record() for event in store.read_events()]
    message = None
    try:
        action()
    except (VerificationError, ValueError) as error:
        message = f"{type(error).__name__}: {error}"
    evidence.expect(f"{name}:rejected", message is not None, True)
    evidence.expect(f"{name}:no-ledger-mutation",
                    [event.to_record() for event in store.read_events()], before)
    evidence.observe(name, {"rejection": message, "ledger_before": before})


def cli(evidence: Evidence, case: dict[str, Any], operation: str, data: dict[str, Any],
        *, key: str | None = None, source: EventScope | None = None) -> dict[str, Any]:
    scope_path = case["root"] / "cli-scope.json"
    write_json(scope_path, (source or scope()).as_dict())
    command = [sys.executable, "-m", "agent_memory", "--store", str(case["store"]),
               "--scope", str(scope_path), operation, "--input", "-"]
    if key is not None:
        command.extend(["--key", key])
    result = evidence.run(command, case["root"], data=data)
    evidence.expect(f"{operation}:exit", result["exit_code"], 0)
    evidence.expect(f"{operation}:stderr", result["stderr"], "")
    return json.loads(result["stdout"])


def lifecycle(evidence: Evidence) -> dict[str, Any]:
    case = seed(evidence, "lifecycle")
    ledger, inputs, plan = case["ledger"], case["inputs"], case["plan"]
    result = cli(evidence, case, "verification-assess", {
        "verification_id": case["verification_id"], "inputs": inputs, "plan": plan,
    })
    evidence.expect("cli-assess:candidate", result["applicability"]["status"], "reusable_candidate")
    original_ids = (case["start"].event_id, case["terminal"].event_id)
    (case["root"] / "app.py").unlink()
    (case["root"] / "evidence/notes.json").unlink()
    retry_start = cli(evidence, case, "verification-start", case["start_data"], key="lifecycle-start")
    retry_terminal = cli(evidence, case, "verification-terminal", case["terminal_data"],
                         key="lifecycle-terminal")
    evidence.expect("restart-start:original", retry_start["event_id"], original_ids[0])
    evidence.expect("restart-terminal:original", retry_terminal["event_id"], original_ids[1])
    evidence.expect("restart-start:duplicate", retry_start["status"], "duplicate")
    evidence.expect("restart-terminal:duplicate", retry_terminal["status"], "duplicate")
    conflict = copy.deepcopy(case["start_data"])
    conflict["inputs"]["command"] = ["different"]
    reject(evidence, "start-conflicting-retry", case,
           lambda: ledger.start(conflict, idempotency_key="lifecycle-start"))
    reject(evidence, "start-competing-identity", case,
           lambda: ledger.start(case["start_data"], idempotency_key="different-key"))
    conflict = copy.deepcopy(case["terminal_data"])
    conflict.update(result="failed", exit_code=1)
    reject(evidence, "terminal-conflicting-retry", case,
           lambda: ledger.terminal(conflict, idempotency_key="lifecycle-terminal"))
    reject(evidence, "terminal-competing-identity", case,
           lambda: ledger.terminal(conflict, idempotency_key="different-terminal-key"))

    intact = seed(evidence, "scope")
    source_scope = scope()
    for field in source_scope.as_dict():
        other_scope = scope(**{field: "other-" + field})
        other = ledger_at(intact["store"], other_scope)
        actual = other.assess(intact["verification_id"], intact["inputs"], intact["plan"])
        evidence.expect(f"isolation:{field}", actual["applicability"]["status"], "unknown")
        if field in {"project_id", "worktree_id", "task_id"}:
            reject(evidence, f"explicit-source-rejected-{field}", intact,
                   lambda: other.assess(intact["verification_id"], intact["inputs"], intact["plan"],
                                        source_scope=source_scope))
        else:
            selected = other.assess(intact["verification_id"], intact["inputs"], intact["plan"],
                                    source_scope=source_scope)
            evidence.expect(f"explicit-source:{field}", selected["applicability"]["status"],
                            "reusable_candidate")
            evidence.expect(f"explicit-source:{field}:provenance", selected["source_scope"],
                            source_scope.as_dict())
    selected = cli(evidence, intact, "verification-assess", {
        "verification_id": intact["verification_id"], "inputs": intact["inputs"],
        "plan": intact["plan"], "source_scope": source_scope.as_dict(),
    }, source=scope(session_id="other-session"))
    evidence.expect("cli:explicit-source", selected["source_scope"], source_scope.as_dict())

    pending = seed(evidence, "malformed", terminal=False)
    for name, updates in (
        ("wrong-start", {"start_event_id": "nonexistent"}),
        ("future-terminal", {"schema_version": 999}),
        ("passed-nonzero", {"result": "passed", "exit_code": 1}),
        ("failed-zero", {"result": "failed", "exit_code": 0}),
        ("boolean-exit", {"exit_code": False}),
        ("reserved-scope", {"scope": scope(task_id="forged").as_dict()}),
    ):
        data = {**pending["terminal_data"], **updates}
        reject(evidence, f"terminal-{name}", pending,
               lambda: pending["ledger"].terminal(data, idempotency_key=name))
    serialized = json.dumps([event.to_record() for event in MemoryStore(intact["store"]).read_events()])
    evidence.expect("fingerprint:secret-not-in-ledger", SECRET in serialized, False)
    before = collect_inputs(intact["inputs"], intact["plan"])
    reordered = copy.deepcopy(intact["inputs"])
    reordered["sources"].reverse()
    evidence.expect("fingerprint:order-independent", collect_inputs(reordered, intact["plan"]), before)
    empty = copy.deepcopy(intact["inputs"])
    empty.update(dependency_locks=[], configuration=[], environment={})
    evidence.expect("fingerprint:explicit-empty-not-missing", collect_inputs(empty, intact["plan"])["gaps"], [])
    return {"scenario": "lifecycle-restart-isolation", "status": "passed",
            "original_start": original_ids[0], "original_terminal": original_ids[1]}


def path_safety(evidence: Evidence) -> dict[str, Any]:
    case = seed(evidence, "paths")
    inputs, plan, root = case["inputs"], case["plan"], case["root"]
    outside = evidence.workspace / "outside.txt"
    outside.write_text("must not be read\n", encoding="utf-8")
    (root / "external-link").symlink_to(outside)
    for name, path in (("traversal", "../outside.txt"), ("absolute", str(outside)),
                       ("symlink", "external-link"), ("directory", "alternate"),
                       ("missing", "no-such-file"), ("nul", "bad\x00path")):
        changed = {**inputs, "sources": [path]}
        actual = collect_inputs(changed, plan)
        evidence.expect(f"path-{name}:gaps", bool(actual["gaps"]), True)
        assessment = case["ledger"].assess(case["verification_id"], changed, plan)
        evidence.expect(f"path-{name}:unknown", assessment["applicability"]["status"], "unknown")
    pending = seed(evidence, "artifact-paths", terminal=False)
    for name, path in (("traversal", "../app.py"), ("absolute", str(outside)),
                       ("nul", "bad\x00path")):
        data = {**pending["terminal_data"], "artifacts": [path]}
        reject(evidence, f"artifact-path-{name}", pending,
               lambda: pending["ledger"].terminal(data, idempotency_key=name))
    return {"scenario": "contained-file-inputs", "status": "passed"}


def failure_reevaluation(evidence: Evidence) -> dict[str, Any]:
    case = seed(evidence, "failure-premises", terminal=False)
    root, inputs, plan = case["root"], case["inputs"], case["plan"]
    failed_data = {**case["terminal_data"], "result": "failed", "exit_code": 2}
    failure = case["ledger"].terminal(failed_data, idempotency_key="failed-terminal")
    premises = {"valid_title": False, "checker_version": "checker-one"}
    record = {
        "schema_version": 1, "approach_id": "save-empty-title",
        "verification_id": case["verification_id"], "premises": premises,
        "reason": "An empty title is rejected; preserve the failed attempt.",
    }
    receipt = cli(evidence, case, "verification-failure", record, key="failed-approach")
    outcomes = []
    for name, current, expected in (
        ("unchanged", premises, "keep_failure"),
        ("changed", {**premises, "valid_title": True}, "reevaluation_candidate"),
        ("missing", {"checker_version": "checker-one"}, "unknown"),
        ("null", {**premises, "valid_title": None}, "unknown"),
    ):
        result = cli(evidence, case, "verification-reevaluate", {
            "approach_id": record["approach_id"], "premises": current,
        })
        evidence.expect(f"failure-{name}:status", result["status"], expected)
        boundary(evidence, f"failure-{name}", result)
        evidence.observe(f"failure-{name}", result)
        outcomes.append(result)
    retry = cli(evidence, case, "verification-failure", record, key="failed-approach")
    evidence.expect("failure-retry:original", retry["event_id"], receipt["event_id"])
    reject(evidence, "failure-conflicting-retry", case, lambda: case["ledger"].record_failure(
        {**record, "reason": "different reason"}, idempotency_key="failed-approach"))
    evidence.expect("historical-failure:preserved", assess(case)["terminal_result"], "failed")
    fresh = {
        "schema_version": 1, "verification_id": "fresh-success-after-premise-repair",
        "inputs": inputs, "plan": plan,
    }
    start = case["ledger"].start(fresh, idempotency_key="fresh-start")
    success_exit = execute(evidence, root, inputs)
    evidence.expect("fresh-success:real-exit", success_exit, 0)
    terminal = case["ledger"].terminal(
        terminal_data(root, fresh["verification_id"], start.event_id),
        idempotency_key="fresh-terminal",
    )
    evidence.expect("fresh-success:separate-terminal", terminal.event_id != failure.event_id, True)
    evidence.expect("fresh-success:coverage",
                    case["ledger"].assess(fresh["verification_id"], inputs, plan)["coverage"]["status"],
                    "complete")
    evidence.expect("fresh-success:old-failure-remains", assess(case)["terminal_result"], "failed")
    return {"scenario": "failed-approach-reevaluation", "status": "passed", "assessments": outcomes}


def verify_export(bundle: Path, workspace: Path) -> dict[str, Any]:
    assert not workspace.exists(), "temporary project was not cleaned"
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    for entry in manifest["files"]:
        path = bundle / entry["path"]
        assert path.is_relative_to(bundle)
        assert hashlib.sha256(path.read_bytes()).hexdigest() == entry["sha256"], entry["path"]
    ledger_files = list((bundle / "raw").rglob("events.jsonl"))
    assert ledger_files, "exported ledger was lost"
    for path in ledger_files:
        for line in path.read_text(encoding="utf-8").splitlines():
            json.loads(line)
    return {"project_cleaned": True, "manifest_entries_verified": len(manifest["files"]),
            "exported_ledgers_readable": len(ledger_files)}


def run(evidence_dir: Path | None) -> dict[str, Any]:
    bundle = None
    with tempfile.TemporaryDirectory(prefix="agent-memory-verification-") as directory:
        workspace = Path(directory)
        evidence = Evidence(workspace)
        result: dict[str, Any] = {
            "fixture": "v0.4-verification", "status": "failed", "synthetic": True,
            "runtime_root": str(RUNTIME), "scenarios": [],
        }
        try:
            for scenario in (matrix, coverage, lifecycle, path_safety, failure_reevaluation):
                result["scenarios"].append(scenario(evidence))
            result["status"] = "passed"
        except Exception as error:
            result["error"] = f"{type(error).__name__}: {error}"
            evidence.observe("failure", result)
        finally:
            result["assertion_count"] = len(evidence.assertions)
            result["command_count"] = len(evidence.commands)
            bundle = export_bundle(
                workspace, evidence_dir, fixture="verification", result=result,
                commands=evidence.commands, assertions=evidence.assertions, runtime_root=RUNTIME,
                fixture_paths=[FIXTURE, MATRIX], repository_root=REPOSITORY,
            )
    if bundle is not None:
        try:
            result["export_verification"] = verify_export(bundle, workspace)
        except Exception as error:
            result["status"] = "failed"
            result["export_error"] = f"{type(error).__name__}: {error}"
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", type=Path)
    args = parser.parse_args()
    result = run(args.evidence_dir)
    summary = {key: value for key, value in result.items() if key != "scenarios"}
    summary["scenarios"] = [
        {"scenario": item["scenario"], "status": item["status"]}
        for item in result["scenarios"]
    ]
    print(json.dumps(summary, sort_keys=True))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())

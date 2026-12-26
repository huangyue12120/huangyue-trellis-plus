"""Synthetic public-CLI acceptance for project memory, governance, R7 and R9.

The projects, sources, reviews and authorizations in this fixture are disposable
test data, not approval of real memory or proof of real-host behavior.

Usage:
    PYTHONPATH=.trellis/scripts python3 agent-memory-project.py --evidence-dir DIR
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
from typing import Any

import agent_memory
from agent_memory.adapters import CodexTrellisAdapter
from agent_memory.contracts import Coverage, SourceRef
from agent_memory.store import EventScope, MemoryStore
from agent_memory_fixture_support import export_bundle, write_json

FIXTURE = Path(__file__).resolve()
MATRIX = FIXTURE.parent / "fixtures/agent-memory-project-cases.json"
REPOSITORY = FIXTURE.parents[4]
RUNTIME = Path(agent_memory.__file__).resolve().parent.parent
NETWORK_GUARD = '''import os
import socket
from pathlib import Path
def deny_network(*arguments, **keywords):
    Path(os.environ["FIXTURE_NETWORK_ATTEMPTS"]).write_text("attempted\\n", encoding="utf-8")
    raise OSError("the synthetic fixture is offline")
socket.create_connection = deny_network
socket.socket.connect = deny_network
socket.socket.connect_ex = deny_network
'''


class Evidence:
    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace
        self.commands: list[dict[str, Any]] = []
        self.assertions: list[dict[str, Any]] = []
        self.observations = workspace / "observations"
        self.observations.mkdir()
        self.guard = workspace / "offline-runtime"
        self.guard.mkdir()
        (self.guard / "sitecustomize.py").write_text(NETWORK_GUARD, encoding="utf-8")
        self.network_attempts = workspace / "network-attempts.txt"

    def expect(self, name: str, actual: Any, expected: Any) -> None:
        assertion = {
            "name": name, "actual": actual, "expected": expected, "passed": actual == expected,
        }
        self.assertions.append(assertion)
        assert assertion["passed"], json.dumps(assertion, sort_keys=True, default=str)

    def observe(self, name: str, value: Any) -> None:
        write_json(self.observations / f"{name}.json", value)

    def invoke(self, command: list[str], *, cwd: Path, data: Any = None) -> dict[str, Any]:
        environment = os.environ.copy()
        environment["PYTHONPATH"] = os.pathsep.join((str(self.guard), str(RUNTIME)))
        environment["FIXTURE_NETWORK_ATTEMPTS"] = str(self.network_attempts)
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        try:
            result = subprocess.run(
                command, cwd=cwd, input=None if data is None else json.dumps(data),
                capture_output=True, text=True, timeout=20, check=False, env=environment,
            )
            observation = {
                "argv": command, "cwd": str(cwd), "input": data,
                "input_sha256": digest(data),
                "exit_code": result.returncode, "stdout": result.stdout, "stderr": result.stderr,
            }
        except subprocess.TimeoutExpired as error:
            observation = {
                "argv": command, "cwd": str(cwd), "input": data, "exit_code": None,
                "input_sha256": digest(data),
                "stdout": str(error.stdout or ""), "stderr": str(error.stderr or ""),
                "timeout_seconds": 20,
            }
            self.commands.append(observation)
            raise
        self.commands.append(observation)
        return observation

    def cli(self, case: dict[str, Any], command: str, data: Any = None, *,
            key: str | None = None, flags: tuple[str, ...] = (),
            source: dict[str, str] | None = None, reject: bool = False,
            text: bool = False) -> Any:
        fields = source or case["scope"]
        scope_path = case["root"] / ("scope-" + digest(fields) + ".json")
        write_json(scope_path, fields)
        arguments = [
            sys.executable, "-m", "agent_memory", "--store", str(case["store"]),
            "--scope", str(scope_path), command,
        ]
        if key is not None:
            arguments.extend(("--key", key))
        if command.startswith(("project-", "disclosure-", "deliberation-", "intent-", "correction-")):
            arguments.extend(("--worktree-root", str(case["root"])))
        arguments.extend(flags)
        before = ledger_digest(case)
        outcome = self.invoke(arguments, cwd=case["root"], data=data)
        label = f"{case['name']}:{command}:{key or len(self.commands)}"
        self.expect(label + ":exit", outcome["exit_code"] != 0 if reject else outcome["exit_code"],
                    True if reject else 0)
        if reject:
            self.expect(label + ":no-ledger-mutation", ledger_digest(case), before)
            return outcome
        self.expect(label + ":stderr", outcome["stderr"], "")
        if not text:
            return json.loads(outcome["stdout"])
        try:
            value = json.loads(outcome["stdout"])
        except json.JSONDecodeError:
            return outcome["stdout"]
        if isinstance(value, dict):
            for field in ("rendered", "markdown"):
                if isinstance(value.get(field), str):
                    return value[field]
        return outcome["stdout"]


def digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode()
    ).hexdigest()


def scope(**changes: str) -> dict[str, str]:
    fields = {
        "project_id": "fixture-project", "worktree_id": "fixture-worktree",
        "task_id": "task-one", "session_id": "session-one",
        "agent_id": "agent-one", "run_id": "run-one",
    }
    fields.update(changes)
    return fields


def ledger_records(case: dict[str, Any]) -> list[dict[str, Any]]:
    path = case["store"] / "events.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.is_file() else []


def ledger_digest(case: dict[str, Any]) -> str:
    return digest(ledger_records(case))


def new_case(evidence: Evidence, name: str) -> dict[str, Any]:
    root = evidence.workspace / name
    root.mkdir()
    task = root / ".trellis/tasks/task-one"
    task.mkdir(parents=True)
    write_json(task / "task.json", {"id": "task-one", "status": "in_progress"})
    (task / "prd.md").write_text("# Synthetic requirement\nKeep local source evidence exact.\n", encoding="utf-8")
    (task / "design.md").write_text("# Synthetic design\nReview and implementation remain separate.\n", encoding="utf-8")
    return {
        "name": name, "root": root, "store": root / "memory-store",
        "scope": scope(), "task": task,
    }


def capture(evidence: Evidence, case: dict[str, Any], key: str, text: str, *,
            role: str = "user", source: dict[str, str] | None = None,
            extra: dict[str, Any] | None = None) -> dict[str, Any]:
    return evidence.cli(
        case, "capture", {"role": role, "text": text, **(extra or {})},
        key=key, flags=("--kind", "user_prompt" if role == "user" else "agent_observation"),
        source=source,
    )


def original(evidence: Evidence, case: dict[str, Any], key: str, prompt: Any, *,
             source: dict[str, str] | None = None, kind: str = "user_message",
             parent_agent_id: str | None = None,
             coverage: dict[str, Any] | None = None) -> dict[str, Any]:
    fields = source or case["scope"]
    scope_path = case["root"] / ("source-scope-" + digest(fields) + ".json")
    write_json(scope_path, fields)
    data = {
        "key": key, "prompt": prompt if isinstance(prompt, str) else json.dumps(prompt),
        "kind": kind, "parent_agent_id": parent_agent_id,
        "coverage": coverage or {"original_available": True},
    }
    outcome = evidence.invoke(
        [sys.executable, str(FIXTURE), "--capture-source", str(case["store"]),
         "--source-scope", str(scope_path)],
        cwd=case["root"], data=data,
    )
    evidence.expect(f"{case['name']}:original:{key}:exit", outcome["exit_code"], 0)
    evidence.expect(f"{case['name']}:original:{key}:stderr", outcome["stderr"], "")
    return json.loads(outcome["stdout"])


def document_refs(case: dict[str, Any]) -> list[dict[str, str]]:
    return [
        {"path": path.relative_to(case["root"]).as_posix(),
         "digest": hashlib.sha256(path.read_bytes()).hexdigest()}
        for path in (case["task"] / "prd.md", case["task"] / "design.md")
    ]


def candidate_data(case: dict[str, Any], matrix: dict[str, Any], source: dict[str, Any], *,
                   candidate_id: str = "candidate-one", example: int = 0,
                   topic: str | None = None, decision: str | None = None) -> dict[str, Any]:
    selected = copy.deepcopy(matrix["dsh_examples"][example])
    note = {
        name: selected[name] for name in (
            "title", "problem", "decision", "alternatives", "benefits", "costs",
            "verification", "implementation_evidence", "gaps",
        )
    }
    if "no_alternatives_reason" in selected:
        note["no_alternatives_reason"] = selected["no_alternatives_reason"]
    if decision is not None:
        note["decision"] = decision
    return {
        "candidate_id": candidate_id, "topic": topic or candidate_id,
        "source_event_ids": [source["event_id"]], "document_refs": document_refs(case),
        "applicability": selected["applicability"], "dsh": note,
    }


def identity(candidate: dict[str, Any]) -> dict[str, Any]:
    return {name: candidate[name] for name in ("candidate_id", "revision", "digest")}


def review_data(evidence: Evidence, case: dict[str, Any], candidate: dict[str, Any], *,
                action: str = "approve", key: str = "human-approval",
                replacement: dict[str, Any] | None = None) -> dict[str, Any]:
    review = {
        **identity(candidate), "action": action, "scope": candidate["scope"],
        "reviewer": "synthetic-human",
    }
    if replacement is not None:
        review["replacement"] = identity(replacement)
    human = original(evidence, case, key, {"project_memory_review": review})
    return {
        **identity(candidate), "action": action, "human_event_id": human["event_id"],
        **({"replacement": identity(replacement)} if replacement is not None else {}),
    }


def retrieve(evidence: Evidence, case: dict[str, Any], candidate: dict[str, Any], *,
             source: dict[str, str] | None = None,
             conditions: list[str] | None = None) -> dict[str, Any]:
    return evidence.cli(
        case, "project-retrieve",
        {"topic": candidate["topic"], "conditions": (
            candidate["applicability"]["conditions"] if conditions is None else conditions
        )},
        source=source,
    )


def state(evidence: Evidence, case: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    return evidence.cli(case, "project-status", {"candidate_id": candidate["candidate_id"]})


def task_files(case: dict[str, Any]) -> dict[str, str]:
    return {
        path.relative_to(case["root"]).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in case["task"].iterdir() if path.is_file()
    }


def dsh_lifecycle(evidence: Evidence, matrix: dict[str, Any]) -> dict[str, Any]:
    case = new_case(evidence, "dsh-lifecycle")
    before_task = task_files(case)
    source = original(evidence, case, "source-one", "Keep synthetic memory local and inspectable.")
    before_failure = ledger_digest(case)
    failure = evidence.invoke(
        [sys.executable, "-c", "raise RuntimeError('synthetic organizer interruption')"],
        cwd=case["root"],
    )
    evidence.expect("dsh:controlled-organizer-failure", failure["exit_code"] != 0, True)
    evidence.expect("dsh:failure-preserves-originals", ledger_digest(case), before_failure)
    data = candidate_data(case, matrix, source)
    candidate = evidence.cli(case, "project-create", data, key="candidate-one")
    evidence.expect("dsh:first-revision", candidate["revision"], 1)
    count = len(ledger_records(case))
    duplicate = evidence.cli(case, "project-create", data, key="candidate-one")
    evidence.expect("dsh:retry-same-event", duplicate["event_id"], candidate["event_id"])
    evidence.expect("dsh:retry-no-duplicate", len(ledger_records(case)), count)
    evidence.cli(case, "project-create", {**data, "topic": "changed"}, key="candidate-one", reject=True)
    pending = state(evidence, case, candidate)
    evidence.expect("dsh:initial-note-status", pending["note_status"], "proposed")
    evidence.expect("dsh:initial-promotion", pending["promotion_status"], "candidate")
    rendered = evidence.cli(
        case, "project-render", {"candidate_id": candidate["candidate_id"]}, text=True,
    )
    for heading in (
        "Problem", "Decision", "Alternatives", "Benefits", "Costs", "Verification",
        "Implementation Evidence", "Gaps", "Sources and Replacement Relations",
    ):
        evidence.expect("dsh:render-heading:" + heading, "## " + heading in rendered, True)
    for alternative in data["dsh"]["alternatives"]:
        evidence.expect("dsh:real-alternative:" + alternative["option"],
                        alternative["rejection_reason"] in rendered, True)
    evidence.cli(
        case, "project-lifecycle", {**identity(candidate), "status": "implemented"},
        key="note-implemented",
    )
    implemented = state(evidence, case, candidate)
    evidence.expect("dsh:implemented-is-note-only", implemented["note_status"], "implemented")
    evidence.expect("dsh:implemented-not-approved", implemented["promotion_status"], "candidate")
    evidence.expect("dsh:engineering-independent", implemented["engineering_state"], "unknown")
    evidence.expect("dsh:verification-independent", implemented["verification_state"], "unknown")
    evidence.expect("dsh:task-axis-independent", implemented["trellis_state"], "not_modified")
    evidence.expect("dsh:origin-suggestion", len(retrieve(evidence, case, candidate)["suggestions"]), 1)
    target = scope(task_id="task-two", session_id="session-two")
    evidence.expect("dsh:unreviewed-never-cross-task",
                    retrieve(evidence, case, candidate, source=target)["approved"], [])
    approval = review_data(evidence, case, candidate)
    evidence.cli(case, "project-review", approval, key="approve-exact")
    accepted = retrieve(evidence, case, candidate, source=target)
    evidence.expect("dsh:exact-approved-cross-task", len(accepted["approved"]), 1)
    evidence.expect("dsh:retrieval-still-local", accepted["local_only"], True)
    evidence.expect("dsh:conditions-must-match",
                    retrieve(evidence, case, candidate, source=target, conditions=[])["approved"], [])
    evidence.expect("dsh:exception-fails-closed",
                    retrieve(evidence, case, candidate, source=target, conditions=[
                        *candidate["applicability"]["conditions"],
                        *candidate["applicability"]["exceptions"],
                    ])["approved"], [])
    evidence.expect("dsh:unselected-task-fails-closed",
                    retrieve(evidence, case, candidate, source=scope(task_id="task-three"))["approved"], [])
    edited = copy.deepcopy(data)
    edited["dsh"]["costs"].append("A synthetic edit requires new review.")
    revised = evidence.cli(case, "project-create", edited, key="candidate-revision-two")
    evidence.expect("dsh:edit-increments-revision", revised["revision"], 2)
    evidence.expect("dsh:edit-changes-digest", revised["digest"] != candidate["digest"], True)
    evidence.expect("dsh:edit-invalidates-approval", state(evidence, case, revised)["promotion_status"], "candidate")
    evidence.cli(case, "project-review", approval, key="stale-approval", reject=True)
    second = candidate_data(
        case, matrix, source, candidate_id="explicit-no-alternative", example=1,
    )
    invalid = copy.deepcopy(second)
    del invalid["dsh"]["no_alternatives_reason"]
    evidence.cli(case, "project-create", invalid, key="missing-no-alternative", reject=True)
    none_candidate = evidence.cli(case, "project-create", second, key="explicit-no-alternative")
    none_rendered = evidence.cli(
        case, "project-render", {"candidate_id": none_candidate["candidate_id"]}, text=True,
    )
    evidence.expect("dsh:explicit-no-alternative-rendered",
                    second["dsh"]["no_alternatives_reason"] in none_rendered, True)
    evidence.cli(
        case, "project-lifecycle", {**identity(none_candidate), "status": "archived"},
        key="archive-note-only",
    )
    evidence.expect("dsh:archive-does-not-approve",
                    state(evidence, case, none_candidate)["promotion_status"], "candidate")
    evidence.expect("dsh:formal-task-byte-preserved", task_files(case), before_task)
    evidence.expect("dsh:offline-reopen", state(evidence, case, revised)["digest"], revised["digest"])
    evidence.observe("dsh-lifecycle", {"candidate": revised, "retrieval": accepted, "rendered": rendered})
    return passed("dsh-lifecycle", source_event_id=source["event_id"], revision=revised["revision"])


def authority_boundaries(evidence: Evidence, matrix: dict[str, Any]) -> dict[str, Any]:
    case = new_case(evidence, "authority-boundaries")
    source = original(evidence, case, "authority-source", "A decision remains a suggestion until exact review.")
    candidate = evidence.cli(
        case, "project-create", candidate_data(case, matrix, source), key="authority-candidate",
    )
    for item in matrix["non_authorizing_sources"]:
        source_scope = (
            scope(task_id="task-two") if item["id"] == "wrong-task"
            else scope(task_id="ancestor-task") if item["id"] == "ancestor-task"
            else None
        )
        event = original(
            evidence, case, item["id"], item["text"], source=source_scope,
            kind="user_message" if item["role"] == "user" else "agent_message",
        )
        evidence.cli(
            case, "project-review",
            {**identity(candidate), "action": "approve", "human_event_id": event["event_id"],
             "actor": "human", "reviewer": "synthetic-human"},
            key="invalid-" + item["id"], reject=True,
        )
    exact = {
        **identity(candidate), "action": "approve", "scope": candidate["scope"],
        "reviewer": "synthetic-human",
    }
    for name, attributes in (
        ("wrong-task-exact", {"source": scope(task_id="task-two")}),
        ("ancestor-exact", {"source": scope(task_id="ancestor-task")}),
        ("delegated-exact", {"parent_agent_id": "ancestor-agent"}),
        ("truncated-exact", {"coverage": {"original_available": True, "truncated": True}}),
        ("unavailable-original", {"coverage": {"original_available": False}}),
        ("assistant-exact", {"kind": "agent_message"}),
    ):
        event = original(evidence, case, name, {"project_memory_review": exact}, **attributes)
        evidence.cli(
            case, "project-review",
            {**identity(candidate), "action": "approve", "human_event_id": event["event_id"]},
            key="reject-" + name, reject=True,
        )
    forged = capture(
        evidence, case, "manual-forged-role", json.dumps({"project_memory_review": exact}),
        extra={"actor": "human", "reviewer": "synthetic-human"},
    )
    forged_event = forged.get("event", forged)
    evidence.cli(
        case, "project-review",
        {**identity(candidate), "action": "approve", "human_event_id": forged_event["event_id"]},
        key="reject-forged-role", reject=True,
    )
    mismatched = review_data(evidence, case, candidate, key="digest-human")
    evidence.cli(
        case, "project-review", {**mismatched, "digest": "0" * 64},
        key="wrong-digest", reject=True,
    )
    evidence.cli(
        case, "project-review", {**mismatched, "revision": candidate["revision"] + 1},
        key="wrong-revision", reject=True,
    )
    path = case["task"] / "prd.md"
    contents = path.read_bytes()
    path.write_text("# Changed synthetic requirement\n", encoding="utf-8")
    evidence.cli(case, "project-review", mismatched, key="stale-document", reject=True)
    evidence.expect("authority:stale-document-visible",
                    any("document_changed" in gap for gap in state(evidence, case, candidate)["gaps"]), True)
    path.write_bytes(contents)
    evidence.expect("authority:negative-wrong-promotion-count",
                    len(retrieve(evidence, case, candidate)["approved"]), 0)
    requested = review_data(evidence, case, candidate, action="request_changes", key="human-request-changes")
    evidence.cli(case, "project-review", requested, key="request-changes")
    evidence.expect("authority:changes-pending", state(evidence, case, candidate)["promotion_status"], "pending_review")
    rejected = review_data(evidence, case, candidate, action="reject", key="human-rejection")
    evidence.cli(case, "project-review", rejected, key="reject-candidate")
    evidence.expect("authority:rejection-retained", state(evidence, case, candidate)["promotion_status"], "rejected")
    evidence.observe("authority-boundaries", state(evidence, case, candidate))
    return passed("authority-boundaries", wrong_promotions=0)


def conflicts_and_supersession(evidence: Evidence, matrix: dict[str, Any]) -> dict[str, Any]:
    case = new_case(evidence, "conflicts-and-supersession")
    source = original(evidence, case, "conflict-source", "Keep competing decisions explicit.")
    first = evidence.cli(
        case, "project-create",
        candidate_data(case, matrix, source, candidate_id="choice-one", topic="storage"),
        key="choice-one",
    )
    second = evidence.cli(
        case, "project-create",
        candidate_data(case, matrix, source, candidate_id="choice-two", topic="storage",
                       decision="Use a different synthetic local storage format."),
        key="choice-two",
    )
    conflict = {"candidates": [identity(first), identity(second)], "reason": "Competing synthetic decisions."}
    evidence.cli(case, "project-conflict", conflict, key="explicit-conflict")
    evidence.expect("conflict:blocks-both", state(evidence, case, first)["effective_promotion_status"], "conflict")
    premature = review_data(evidence, case, first, key="premature-approval")
    evidence.cli(case, "project-review", premature, key="cannot-approve-conflict", reject=True)
    evidence.expect("conflict:no-approved-before-adjudication", retrieve(evidence, case, first)["approved"], [])
    resolution = {"candidates": conflict["candidates"], "selected": identity(first)}
    human = original(evidence, case, "human-adjudication", {
        "project_memory_review": {
            **resolution, "action": "resolve_conflict", "scope": case["scope"],
            "reviewer": "synthetic-human",
        },
    })
    evidence.cli(
        case, "project-resolve-conflict", {**resolution, "human_event_id": human["event_id"]},
        key="resolve-exact-conflict",
    )
    evidence.expect("conflict:resolution-is-not-approval", state(evidence, case, first)["promotion_status"], "candidate")
    evidence.cli(
        case, "project-review", review_data(evidence, case, first, key="winner-human"),
        key="winner-approval",
    )
    evidence.expect("conflict:winner-only", [item["candidate_id"] for item in retrieve(evidence, case, first)["approved"]],
                    ["choice-one"])
    replacement = evidence.cli(
        case, "project-create",
        candidate_data(case, matrix, source, candidate_id="replacement", topic="replacement-topic"),
        key="replacement",
    )
    evidence.cli(
        case, "project-review", review_data(evidence, case, replacement, key="replacement-human"),
        key="replacement-approve",
    )
    supersede = review_data(
        evidence, case, first, action="supersede", key="supersede-human", replacement=replacement,
    )
    evidence.cli(case, "project-review", supersede, key="supersede-first")
    replaced = state(evidence, case, first)
    evidence.expect("conflict:supersession-evidence", replaced["promotion_status"], "superseded")
    evidence.expect("conflict:exact-replacement", replaced["review"]["replacement"], identity(replacement))
    revoke = review_data(evidence, case, replacement, action="revoke", key="revoke-human")
    evidence.cli(case, "project-review", revoke, key="revoke-replacement")
    evidence.expect("conflict:revoked-not-retrieved", retrieve(evidence, case, replacement)["approved"], [])
    evidence.expect("conflict:revocation-evidence", state(evidence, case, replacement)["promotion_status"], "revoked")
    replay = retrieve(evidence, case, first)
    evidence.expect("conflict:offline-replay-identical", retrieve(evidence, case, first), replay)
    evidence.observe("conflicts-and-supersession", {"superseded": replaced, "replayed": replay})
    return passed("conflicts-and-supersession", replacement=identity(replacement))


def disclosure_boundary(evidence: Evidence, matrix: dict[str, Any]) -> dict[str, Any]:
    case = new_case(evidence, "disclosure-boundary")
    source_text = "本地片段 only synthetic text; do not transmit the remaining original."
    source = original(evidence, case, "disclosure-source", source_text)
    request = {
        "purpose": "fixture", "destination": "synthetic-sink",
        "fragments": [{"event_id": source["event_id"], "pointer": "/hook/prompt", "start": 0, "end": 4}],
    }
    preview = evidence.cli(case, "disclosure-preview", request, key="fragment-preview")
    evidence.expect("disclosure:exact-unicode-fragment", preview["fragments"][0]["text"], source_text[:4])
    permission = {
        "preview_id": preview["preview_id"], "digest": preview["digest"],
        "purpose": "fixture", "destination": "synthetic-sink",
    }
    human = original(evidence, case, "disclosure-human", {
        "disclosure_review": {
            **permission, "action": "authorize", "scope": case["scope"],
            "reviewer": "synthetic-human",
        },
    })
    authorization = {**permission, "human_event_id": human["event_id"]}
    evidence.cli(case, "disclosure-authorize", authorization, key="disabled-by-default", reject=True)
    disabled = evidence.cli(case, "disclosure-audit")
    evidence.expect("disclosure:default-local-only", disabled["local_only"], True)
    policy = {
        "enabled": True, "destinations": ["synthetic-sink"], "purposes": ["fixture"],
        "authorization_ttl_seconds": 300,
    }
    policy_path = case["root"] / "disclosure-policy.json"
    write_json(policy_path, policy)
    flags = ("--policy", str(policy_path))
    for name, change in (
        ("wrong-purpose", {"purpose": "not-reviewed"}),
        ("wrong-destination", {"destination": "not-reviewed"}),
        ("wrong-digest", {"digest": "0" * 64}),
    ):
        evidence.cli(
            case, "disclosure-authorize", {**authorization, **change},
            flags=flags, key=name, reject=True,
        )
    accepted = evidence.cli(case, "disclosure-authorize", authorization, flags=flags, key="exact-permission")
    audit = evidence.cli(case, "disclosure-audit", flags=flags)
    evidence.observe("disclosure-authorized", {"authorization": accepted, "audit": audit})
    evidence.expect("disclosure:authorized-fragment-audited",
                    preview["preview_id"] in json.dumps(audit), True)
    changed_request = copy.deepcopy(request)
    changed_request["fragments"][0]["end"] = 5
    changed = evidence.cli(case, "disclosure-preview", changed_request, key="changed-fragment", flags=flags)
    evidence.expect("disclosure:changed-fragment-changes-digest", changed["digest"] != preview["digest"], True)
    evidence.cli(
        case, "disclosure-authorize",
        {**authorization, "preview_id": changed["preview_id"], "digest": changed["digest"]},
        flags=flags, key="old-human-cannot-authorize-new-fragment", reject=True,
    )
    write_json(policy_path, {**policy, "enabled": False})
    stopped = evidence.cli(case, "disclosure-audit", flags=flags)
    evidence.expect("disclosure:policy-withdrawal-local-only", stopped["local_only"], True)
    evidence.expect("disclosure:no-transport", evidence.network_attempts.exists(), False)
    evidence.observe("disclosure-boundary", {"preview": preview, "disabled": disabled, "withdrawn": stopped})
    return passed("disclosure-boundary", network_sends=0, preview_id=preview["preview_id"])


def deliberation_record(evidence: Evidence, case: dict[str, Any], operation: str,
                        data: dict[str, Any], key: str, **options: Any) -> dict[str, Any]:
    return evidence.cli(
        case, "deliberation-record", data, key=key, flags=("--operation", operation), **options,
    )


def intent_request(evidence: Evidence, case: dict[str, Any], source: dict[str, Any], *,
                   proposal_id: str = "goal-one", **changes: Any) -> dict[str, Any]:
    request = {
        "proposal_id": proposal_id, "request": "Preserve exact local fixture evidence.",
        "constraints": ["offline-only", "never-infer-approval"],
        "agent_interpretation": "Use local evidence without creating new authorization.",
        "source_event_ids": [source["event_id"]], "document_refs": document_refs(case),
        **changes,
    }
    return deliberation_record(evidence, case, "intent_request", request, "request-" + proposal_id)


def confirmation(evidence: Evidence, case: dict[str, Any], proposal: dict[str, Any],
                 source: dict[str, Any], key: str, **changes: Any) -> dict[str, Any]:
    record = proposal["payload"]["record"]
    return deliberation_record(
        evidence, case, "intent_confirmation",
        {"proposal_id": record["proposal_id"], "revision": record["revision"],
         "digest": record["digest"], "response": "yes",
         "source_event_ids": [source["event_id"]],
         "interpretation_digest": record["interpretation_digest"], **changes},
        key,
    )


def retention_and_managed_restore(evidence: Evidence, matrix: dict[str, Any]) -> dict[str, Any]:
    case = new_case(evidence, "retention-and-managed-restore")
    secret = "SYNTHETIC-PURGE-BODY-7cd8a0"
    source = original(evidence, case, "purge-source", secret)
    candidate = evidence.cli(
        case, "project-create",
        candidate_data(case, matrix, source, decision="Retain only until reviewed purge: " + secret),
        key="purge-candidate",
    )
    approved = evidence.cli(
        case, "project-review", review_data(evidence, case, candidate, key="purge-human"),
        key="purge-approval",
    )
    intent = intent_request(evidence, case, source, request=secret)
    correction = deliberation_record(
        evidence, case, "correction",
        {"correction_id": "purge-correction", "instance_id": "purge-instance",
         "origin": "user_correction", "error_class": "synthetic",
         "counterexample": secret, "impact": "local evidence exposure",
         "applicability": "fixture only", "improvement_layer": "retrieval",
         "cost": "one synthetic check", "source_event_ids": [source["event_id"]]},
        "purge-correction",
    )
    evidence.cli(case, "semantic")
    for relative in (
        "checkpoints/fixture.json", "semantic/fixture.json", "diagnostics/fixture.json",
        "backups/pre-purge.jsonl", "recovery-fixture.bin",
    ):
        path = case["store"] / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(secret, encoding="utf-8")
    first_plan = evidence.cli(case, "purge-preview", {"event_ids": [source["event_id"]]})
    expected_dependents = {candidate["event_id"], approved["event_id"], intent["event_id"], correction["event_id"]}
    evidence.expect("purge:dependent-closure-in-preview",
                    expected_dependents.issubset(set(first_plan["dependent_event_ids"])), True)
    evidence.expect("purge:limitations-readable", bool(first_plan["limitations"]), True)
    evidence.cli(
        case, "purge-execute", {"plan": first_plan, "confirm_token": "wrong-token"}, reject=True,
    )
    original(evidence, case, "unrelated-retained", "This independent event must survive.")
    evidence.cli(
        case, "purge-execute", {"plan": first_plan, "confirm_token": first_plan["token"]}, reject=True,
    )
    backup_bytes = (case["store"] / "events.jsonl").read_bytes()
    backup = case["store"] / "backups/pre-purge.jsonl"
    backup.write_bytes(backup_bytes)
    plan = evidence.cli(case, "purge-preview", {"event_ids": [source["event_id"]]})
    outcome = evidence.cli(case, "purge-execute", {"plan": plan, "confirm_token": plan["token"]})
    evidence.expect("purge:physical-complete", outcome["physical"], True)
    raw = ledger_records(case)
    redacted = {item["event_id"] for item in raw if item["payload"] == {"purged": True}}
    evidence.expect("purge:dependent-records-redacted",
                    {source["event_id"], *expected_dependents}.issubset(redacted), True)
    evidence.expect("purge:project-view-invalidated", retrieve(evidence, case, candidate)["approved"], [])
    evidence.expect("purge:intent-view-invalidated", evidence.cli(case, "intent-view")["confirmed"], [])
    evidence.expect("purge:correction-view-invalidated", evidence.cli(case, "correction-view")["candidates"], [])
    for path in sorted(case["store"].rglob("*")):
        if path.is_file():
            evidence.expect("purge:no-managed-body:" + path.relative_to(case["store"]).as_posix(),
                            secret.encode() in path.read_bytes(), False)
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_bytes(backup_bytes)
    evidence.cli(case, "purge-restore", {"backup": str(backup)})
    evidence.expect("purge:restore-does-not-resurrect-body",
                    secret in (case["store"] / "events.jsonl").read_text(encoding="utf-8"), False)
    evidence.expect("purge:restore-does-not-resurrect-memory",
                    retrieve(evidence, case, candidate)["approved"], [])
    evidence.expect("purge:unrelated-source-survives", any(
        item["idempotency_key"] == "unrelated-retained" and item["payload"].get("purged") is not True
        for item in ledger_records(case)
    ), True)
    recent = evidence.cli(case, "purge-preview", {"retention_days": 1})
    evidence.expect("retention:recent-sources-not-expired", recent["event_ids"], [])
    evidence.expect("retention:layer-coverage-readable", bool(recent.get("retention_layers")), True)
    evidence.observe("retention-and-managed-restore", {"plan": plan, "result": outcome, "restored": ledger_records(case)})
    return passed("retention-and-managed-restore", purged_event_ids=sorted(redacted), managed_restore=True)


def intent_calibration(evidence: Evidence, matrix: dict[str, Any]) -> dict[str, Any]:
    case = new_case(evidence, "intent-calibration")
    before_task = task_files(case)
    source = original(evidence, case, "intent-source", "Preserve exact local fixture evidence.")
    proposal = intent_request(evidence, case, source)
    evidence.expect("intent:interpretation-is-not-user-confirmation",
                    evidence.cli(case, "intent-view")["confirmed"], [])
    continuation = original(evidence, case, "intent-continuation", "继续")
    unconfirmed = confirmation(evidence, case, proposal, continuation, "continuation-no-authority", response="继续")
    evidence.expect("intent:continuation-unconfirmed", unconfirmed["payload"]["resolution"]["confirmed"], False)
    distorted_source = original(evidence, case, "distorted-source", "yes")
    distorted = confirmation(
        evidence, case, proposal, distorted_source, "distorted-summary", interpretation_digest="0" * 64,
    )
    evidence.expect("intent:distorted-summary-unconfirmed", distorted["payload"]["resolution"]["confirmed"], False)
    evidence.expect("intent:distortion-gap", "summary_distortion" in json.dumps(distorted), True)
    wrong_task = original(evidence, case, "intent-wrong-task", "yes", source=scope(task_id="task-two"))
    wrong = confirmation(evidence, case, proposal, wrong_task, "wrong-task-no-authority")
    evidence.expect("intent:wrong-task-unconfirmed", wrong["payload"]["resolution"]["confirmed"], False)
    ancestor = original(evidence, case, "intent-ancestor", "yes", source=scope(task_id="ancestor-task"))
    missing_fork = confirmation(evidence, case, proposal, ancestor, "missing-fork")
    evidence.expect("intent:missing-fork-unconfirmed", missing_fork["payload"]["resolution"]["confirmed"], False)
    inherited = confirmation(
        evidence, case, proposal, ancestor, "ancestor-does-not-inherit",
        fork_provenance={"parent_task_id": "ancestor-task", "child_task_id": "task-one"},
    )
    evidence.expect("intent:fork-does-not-inherit-approval", inherited["payload"]["resolution"]["confirmed"], False)
    refusal = original(evidence, case, "intent-refusal", "No, do not approve the interpreted request.")
    forged = confirmation(evidence, case, proposal, refusal, "response-must-match-original")
    evidence.expect("intent:agent-response-cannot-rewrite-user", forged["payload"]["resolution"]["confirmed"], False)
    affirmative = original(evidence, case, "intent-yes", "yes")
    confirmed = confirmation(evidence, case, proposal, affirmative, "exact-single-current-request")
    evidence.expect("intent:single-exact-current-confirmation", confirmed["payload"]["resolution"]["confirmed"], True)
    view = evidence.cli(case, "intent-view")
    evidence.expect("intent:confirmed-current-goal", [item["proposal_id"] for item in view["confirmed"]], ["goal-one"])
    evidence.expect("intent:original-source-traceable", source["event_id"] in view["source_event_ids"], True)
    first_record = proposal["payload"]["record"]
    withdraw_source = original(evidence, case, "withdraw-source", {
        "intent_review": {
            "action": "withdraw", "proposal_id": "goal-one",
            "revision": first_record["revision"], "digest": first_record["digest"],
            "scope": case["scope"], "reviewer": "synthetic-human",
        },
    })
    deliberation_record(
        evidence, case, "intent_withdrawal",
        {"proposal_id": "goal-one", "revision": first_record["revision"], "digest": first_record["digest"],
         "reason": "User withdrew the exact old request.", "source_event_ids": [withdraw_source["event_id"]]},
        "withdraw-old-goal",
    )
    after_withdrawal = evidence.cli(case, "intent-view")
    evidence.expect("intent:withdrawn-confirmation-not-active",
                    [item["proposal_id"] for item in after_withdrawal["confirmed"]], [])
    second = intent_request(evidence, case, withdraw_source, proposal_id="goal-two")
    third = intent_request(evidence, case, withdraw_source, proposal_id="goal-three")
    ambiguous_source = original(evidence, case, "ambiguous-yes", "yes")
    ambiguous = deliberation_record(
        evidence, case, "intent_confirmation",
        {"response": "yes", "source_event_ids": [ambiguous_source["event_id"]]},
        "multiple-current-requests",
    )
    evidence.expect("intent:multiple-requests-do-not-bind", ambiguous["payload"]["resolution"]["confirmed"], False)
    third_record = third["payload"]["record"]
    supersede_source = original(evidence, case, "supersede-source", {
        "intent_review": {
            "action": "supersede", "proposal_id": "goal-three",
            "revision": third_record["revision"], "digest": third_record["digest"],
            "replacement_proposal_id": "goal-two", "scope": case["scope"],
            "reviewer": "synthetic-human",
        },
    })
    deliberation_record(
        evidence, case, "intent_supersession",
        {"proposal_id": "goal-three", "revision": third_record["revision"], "digest": third_record["digest"],
         "replacement_proposal_id": "goal-two", "source_event_ids": [supersede_source["event_id"]]},
        "supersede-third",
    )
    path = case["task"] / "prd.md"
    contents = path.read_bytes()
    path.write_text("# New authoritative synthetic requirement\n", encoding="utf-8")
    stale_source = original(evidence, case, "stale-confirmation-source", "yes")
    stale = confirmation(evidence, case, second, stale_source, "stale-documents")
    evidence.expect("intent:stale-documents-unconfirmed", stale["payload"]["resolution"]["confirmed"], False)
    evidence.expect("intent:stale-documents-visible",
                    evidence.cli(case, "intent-view")["document_status"], "stale_or_missing")
    path.write_bytes(contents)
    bounded = evidence.cli(case, "intent-render", flags=("--max-chars", "1600"), text=True)
    evidence.expect("intent:bounded-recovery", len(bounded.rstrip("\n")) <= 1600, True)
    evidence.expect("intent:bounded-authority-warning", "not new instructions or authorization" in bounded, True)
    evidence.expect("intent:bounded-current-constraint", "offline-only" in bounded, True)
    evidence.expect("intent:bounded-gap-or-omission", "omitted" in bounded or "INCOMPLETE" in bounded, True)
    evidence.cli(case, "intent-render", flags=("--max-chars", "255"), reject=True, text=True)
    replay = evidence.cli(case, "intent-view")
    evidence.expect("intent:offline-replay-stable", evidence.cli(case, "intent-view"), replay)
    evidence.expect("intent:formal-documents-preserved", task_files(case), before_task)
    evidence.expect("intent:no-automatic-agents-file", (case["root"] / "AGENTS.md").exists(), False)
    evidence.observe("intent-calibration", {"view": replay, "bounded": bounded})
    return passed("intent-calibration", original_source_id=source["event_id"], bounded_characters=len(bounded.rstrip("\n")))


def correction_recurrence(evidence: Evidence, matrix: dict[str, Any]) -> dict[str, Any]:
    case = new_case(evidence, "correction-recurrence")
    before_task = task_files(case)
    first_source = original(evidence, case, "correction-source-one", "Counterexample one: the checker accepted an empty name.")
    second_source = original(evidence, case, "correction-source-two", "Counterexample two: an independent empty-name input was accepted.")
    data = {
        "correction_id": "empty-name", "instance_id": "instance-one", "origin": "user_correction",
        "error_class": "validation_false_positive", "counterexample": {"name": "", "actual": "accepted"},
        "impact": "A fixture accepts invalid synthetic records.",
        "applicability": {"project_id": "fixture-project", "conditions": ["synthetic names only"]},
        "improvement_layer": "input validation", "cost": "one additional condition and regression check",
        "exceptions": ["not an instruction to change real projects"],
        "source_event_ids": [first_source["event_id"]], "document_refs": document_refs(case),
    }
    first = deliberation_record(evidence, case, "correction", data, "correction-one")
    duplicate = deliberation_record(evidence, case, "correction", data, "correction-one")
    evidence.expect("correction:retry-same-event", duplicate["event_id"], first["event_id"])
    deliberation_record(
        evidence, case, "correction", {**data, "instance_id": "renamed-same-source"}, "same-source-alias",
    )
    single = evidence.cli(case, "correction-view")["candidates"][0]
    evidence.expect("correction:same-source-not-independent-recurrence", single["recurrence_count"], 1)
    summary = capture(
        evidence, case, "correction-summary", "Summary repeats the first counterexample.",
        role="agent", extra={"source_event_ids": [first_source["event_id"]]},
    )
    deliberation_record(
        evidence, case, "correction",
        {**data, "instance_id": "summary-repetition", "source_event_ids": [summary["event_id"]]},
        "summary-is-not-independent",
    )
    deliberation_record(
        evidence, case, "correction",
        {**data, "instance_id": "instance-two", "source_event_ids": [second_source["event_id"]]},
        "independent-correction-two",
    )
    deliberation_record(
        evidence, case, "correction",
        {**data, "instance_id": "agent-guess", "origin": "agent_guess",
         "source_event_ids": [summary["event_id"]]}, "unverified-agent-guess",
    )
    candidate = evidence.cli(case, "correction-view")["candidates"][0]
    candidate_identity = {
        name: candidate[name] for name in ("correction_id", "revision", "digest")
    }
    evidence.expect("correction:only-independent-source-instances-count", candidate["recurrence_count"], 2)
    evidence.expect("correction:recurrence-is-not-approval", candidate["review_status"], "pending_review")
    evidence.expect("correction:recurrence-is-not-implementation", candidate["implementation_status"], "not_authorized")
    evidence.expect("correction:recurrence-is-not-promotion", candidate["promotion_status"], "candidate")
    evidence.expect("correction:cost-retained", candidate["cost"], data["cost"])
    evidence.expect("correction:exceptions-retained", candidate["exceptions"], data["exceptions"])
    review_source = original(
        evidence, case, "correction-review-source",
        {"correction_review": {
            **candidate_identity, "review_status": "approved",
            "scope": case["scope"], "reviewer": "synthetic-human",
        }},
    )
    deliberation_record(
        evidence, case, "correction_review",
        {**candidate_identity, "review_status": "approved", "scope": case["scope"],
         "source_event_ids": [review_source["event_id"]]}, "correction-reviewed",
    )
    reviewed = evidence.cli(case, "correction-view")["candidates"][0]
    evidence.expect("correction:review-independent-of-implementation", reviewed["implementation_status"], "not_authorized")
    evidence.expect("correction:review-independent-of-verification", reviewed["verification_status"], "unknown")
    evidence.expect("correction:review-independent-of-promotion", reviewed["promotion_status"], "candidate")
    implementation_source = original(
        evidence, case, "correction-implementation-source",
        {"correction_implementation": {
            "action": "authorize", **candidate_identity, "task_id": "task-one",
            "scope": case["scope"], "reviewer": "synthetic-human",
        }},
    )
    deliberation_record(
        evidence, case, "correction_implementation",
        {**candidate_identity, "implementation_status": "authorized",
         "authorization_ref": implementation_source["event_id"],
         "human_event_id": implementation_source["event_id"], "task_id": "task-one",
         "scope": case["scope"],
         "source_event_ids": [implementation_source["event_id"]]}, "correction-implementation",
    )
    check = evidence.invoke(
        [sys.executable, "-c",
         "import json; print(json.dumps({'counterexample': bool(''.strip()), 'normal': bool('valid'.strip())}))"],
        cwd=case["root"],
    )
    evidence.expect("correction:checker-exit", check["exit_code"], 0)
    check_result = json.loads(check["stdout"])
    evidence.expect("correction:counterexample-now-rejected", check_result["counterexample"], False)
    evidence.expect("correction:normal-example-still-accepted", check_result["normal"], True)
    check_source = capture(
        evidence, case, "correction-checker-source", check["stdout"], role="tool",
        extra={"argv": check["argv"], "exit_code": check["exit_code"]},
    )
    check_event = check_source.get("event", check_source)
    deliberation_record(
        evidence, case, "correction_verification",
        {**candidate_identity, "verification_id": "empty-name-check",
         "verification_status": "passed", "counterexample": {"name": ""},
         "normal_example": {"name": "valid"}, "counterexample_result": "rejected",
         "normal_example_result": "accepted", "source_event_ids": [check_event["event_id"]]},
        "correction-verification",
    )
    verified = evidence.cli(case, "correction-view")["candidates"][0]
    evidence.expect("correction:verification-separate", verified["verification_status"], "passed")
    evidence.expect("correction:verification-not-completion", verified["implementation_status"], "authorized")
    evidence.expect("correction:verification-not-promotion", verified["promotion_status"], "candidate")
    promotion_source = original(evidence, case, "correction-promotion-source", {
        "correction_promotion": {
            **candidate_identity, "promotion_status": "pending_review",
            "scope": case["scope"], "reviewer": "synthetic-human",
        },
    })
    deliberation_record(
        evidence, case, "correction_promotion",
        {**candidate_identity, "promotion_status": "pending_review",
         "scope": case["scope"], "human_event_id": promotion_source["event_id"],
         "source_event_ids": [promotion_source["event_id"]]}, "correction-awaits-project-review",
    )
    final_view = evidence.cli(case, "correction-view")
    final_candidate = final_view["candidates"][0]
    evidence.expect("correction:four-independent-axes",
                    [final_candidate[name] for name in (
                        "review_status", "implementation_status", "verification_status", "promotion_status",
                    )], ["approved", "authorized", "passed", "pending_review"])
    evidence.expect("correction:offline-replay-stable", evidence.cli(case, "correction-view"), final_view)
    evidence.expect("correction:no-project-memory-auto-promotion",
                    evidence.cli(case, "project-retrieve", {})["approved"], [])
    bounded = evidence.cli(case, "correction-render", flags=("--max-chars", "1600"), text=True)
    evidence.expect("correction:bounded-view", len(bounded.rstrip("\n")) <= 1600, True)
    evidence.expect("correction:bounded-no-authority", "not new instructions or authorization" in bounded, True)
    evidence.expect("correction:formal-task-byte-preserved", task_files(case), before_task)
    evidence.expect("correction:no-automatic-agents-file", (case["root"] / "AGENTS.md").exists(), False)
    evidence.observe("correction-recurrence", {"view": final_view, "checker": check, "bounded": bounded})
    return passed("correction-recurrence", independent_recurrences=final_candidate["recurrence_count"])


def passed(name: str, **observations: Any) -> dict[str, Any]:
    return {"scenario": name, "status": "passed", **observations}


def verify_export(bundle: Path, workspace: Path) -> dict[str, Any]:
    assert not workspace.exists(), "temporary project was not cleaned"
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    for entry in manifest["files"]:
        path = (bundle / entry["path"]).resolve()
        assert path.is_relative_to(bundle.resolve()), entry["path"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == entry["sha256"], entry["path"]
    ledgers = list((bundle / "raw").rglob("events.jsonl"))
    assert ledgers, "exported ledger was lost"
    for path in ledgers:
        for line in path.read_text(encoding="utf-8").splitlines():
            json.loads(line)
    commands = json.loads((bundle / "commands.json").read_text(encoding="utf-8"))
    assert commands and all(
        {"argv", "cwd", "input", "exit_code", "stdout", "stderr"}.issubset(item)
        for item in commands
    ), "invocation or terminal evidence is missing"
    return {
        "project_cleaned": True, "manifest_entries_verified": len(manifest["files"]),
        "exported_ledgers_readable": len(ledgers),
    }


def run(evidence_dir: Path | None) -> dict[str, Any]:
    bundle = None
    with tempfile.TemporaryDirectory(prefix="agent-memory-project-") as directory:
        workspace = Path(directory)
        evidence = Evidence(workspace)
        result: dict[str, Any] = {
            "fixture": "v0.5-project-memory", "status": "failed", "synthetic": True,
            "runtime_root": str(RUNTIME), "scenarios": [],
        }
        try:
            matrix = json.loads(MATRIX.read_text(encoding="utf-8"))
            scenarios = (
                dsh_lifecycle, authority_boundaries, conflicts_and_supersession,
                disclosure_boundary, retention_and_managed_restore, intent_calibration,
                correction_recurrence,
            )
            for scenario in scenarios:
                try:
                    result["scenarios"].append(scenario(evidence, matrix))
                except Exception as error:
                    failed = {
                        "scenario": scenario.__name__.replace("_", "-"), "status": "failed",
                        "error": f"{type(error).__name__}: {error}",
                    }
                    result["scenarios"].append(failed)
                    evidence.observe(failed["scenario"] + "-failure", failed)
            evidence.expect("scenario-matrix:complete",
                            [item["scenario"] for item in result["scenarios"]], matrix["scenarios"])
            evidence.expect("offline:no-network-attempts", evidence.network_attempts.exists(), False)
            evidence.expect("scenario-matrix:all-passed",
                            [item["status"] for item in result["scenarios"]], ["passed"] * len(scenarios))
            result["status"] = "passed"
        except Exception as error:
            result["error"] = f"{type(error).__name__}: {error}"
            evidence.observe("failure", result)
        finally:
            result["assertion_count"] = len(evidence.assertions)
            result["command_count"] = len(evidence.commands)
            bundle = export_bundle(
                workspace, evidence_dir, fixture="project-memory", result=result,
                commands=evidence.commands, assertions=evidence.assertions, runtime_root=RUNTIME,
                fixture_paths=[FIXTURE, MATRIX], repository_root=REPOSITORY,
            )
    if bundle is not None:
        try:
            cleanup = {
                "schema_version": 1, "synthetic": True,
                "temporary_project": str(workspace), "project_cleaned": not workspace.exists(),
                "evidence_retained": str(bundle), "managed_store_only": True,
            }
            write_json(bundle / "cleanup.json", cleanup)
            manifest_path = bundle / "manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["files"].append({
                "path": "cleanup.json",
                "sha256": hashlib.sha256((bundle / "cleanup.json").read_bytes()).hexdigest(),
            })
            write_json(manifest_path, manifest)
            result["export_verification"] = verify_export(bundle, workspace)
        except Exception as error:
            result["status"] = "failed"
            result["export_error"] = f"{type(error).__name__}: {error}"
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", type=Path)
    parser.add_argument("--capture-source", type=Path)
    parser.add_argument("--source-scope", type=Path)
    arguments = parser.parse_args()
    if arguments.capture_source is not None:
        fields = json.loads(arguments.source_scope.read_text(encoding="utf-8"))
        data = json.load(sys.stdin)
        adapter = CodexTrellisAdapter(MemoryStore(arguments.capture_source), EventScope.from_mapping(fields))
        user = data["kind"] == "user_message"
        hook_name = "UserPromptSubmit" if user else "Stop"
        receipt = adapter.capture_receipt(
            source="codex", kind=data["kind"],
            source_ref=SourceRef(
                "codex", "1", event_name=hook_name,
                native_event_id="synthetic-" + data["key"],
            ),
            coverage=Coverage(**data["coverage"]), idempotency_key=data["key"],
            parent_agent_id=data.get("parent_agent_id"),
            payload={"hook": {"hook_event_name": hook_name, "prompt": data["prompt"]}},
        )
        print(json.dumps(receipt.event.to_record(), sort_keys=True))
        return 0
    result = run(arguments.evidence_dir)
    summary = {key: value for key, value in result.items() if key != "scenarios"}
    summary["scenarios"] = result["scenarios"]
    print(json.dumps(summary, sort_keys=True))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())

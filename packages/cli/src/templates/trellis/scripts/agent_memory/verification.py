"""Opt-in verification evidence; observations never grant acceptance or skip tests."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from .adapters import CodexTrellisAdapter
from .contracts import CaptureReceipt
from .store import EventScope, MemoryEvent, StoreError


class VerificationError(StoreError):
    """A verification request cannot be safely recorded or selected."""


_FILE_CATEGORIES = ("sources", "uncommitted", "dependency_locks", "configuration")
_OPERATIONS = ("start", "terminal", "failure")
_KIND = "verification_observation"


def _json(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as error:
        raise VerificationError("verification data must be finite JSON data") from error


def _digest(value: Any) -> str:
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise VerificationError(f"{name} must be a non-empty string")
    return value


def _array(value: Any) -> bool:
    return isinstance(value, (list, tuple))


def _items(value: Any) -> list[Any]:
    return list(value) if isinstance(value, (list, tuple)) else []


def _argv(value: Any) -> bool:
    return _array(value) and bool(value) and all(isinstance(item, str) and bool(item) for item in value)


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))


def _path_name(value: Any) -> str:
    name = _text(value, "artifact or input path")
    path = Path(name)
    if path.is_absolute() or ".." in path.parts or "\0" in name or not path.parts:
        raise VerificationError("artifact and input paths must be contained relative paths")
    return path.as_posix()


def _root(value: Any) -> Path:
    path = Path(_text(value, "root"))
    if not path.is_absolute():
        raise VerificationError("root must be absolute")
    root = path.resolve(strict=True)
    if not root.is_dir():
        raise VerificationError("root must be a directory")
    return root


def _contained(root: Path, value: Any, *, directory: bool = False) -> Path:
    name = _text(value, "path")
    path = Path(name)
    if "\0" in name or ".." in path.parts:
        raise VerificationError("path contains traversal")
    candidate = (root / path).resolve(strict=True)
    try:
        candidate.relative_to(root)
    except ValueError as error:
        raise VerificationError("path escapes the explicit root") from error
    if directory and not candidate.is_dir():
        raise VerificationError("cwd must be a directory")
    if not directory and not candidate.is_file():
        raise VerificationError("input or artifact must be a regular file")
    return candidate


def _assertion_gaps(assertion: Any, label: str, *, control: bool = False) -> list[str]:
    if not isinstance(assertion, Mapping):
        return [f"{label}: assertion must be an object"]
    gaps: list[str] = []
    if not isinstance(assertion.get("id"), str) or not assertion["id"].strip():
        gaps.append(f"{label}: assertion id is missing")
    try:
        _path_name(assertion.get("artifact"))
    except VerificationError:
        gaps.append(f"{label}: artifact path is missing or unsafe")
    if "expected" not in assertion:
        gaps.append(f"{label}: independently expected value is missing")
    elif control and type(assertion["expected"]) is not bool:
        gaps.append(f"{label}: control expected value must be boolean")
    if assertion.get("format", "text") not in {"text", "json"}:
        gaps.append(f"{label}: unsupported artifact format")
    pointer = assertion.get("pointer", "")
    if not isinstance(pointer, str) or (pointer and not pointer.startswith("/")):
        gaps.append(f"{label}: JSON pointer is invalid")
    if not control and assertion.get("kind") not in {"observable", "side_effect"}:
        gaps.append(f"{label}: assertion kind is missing or unsupported")
    return gaps


def _plan_gaps(plan: Any) -> list[str]:
    if not isinstance(plan, Mapping):
        return ["coverage plan is missing"]
    gaps: list[str] = []
    if type(plan.get("schema_version")) is not int or plan["schema_version"] != 1:
        gaps.append("coverage plan schema is unsupported or missing")
    for name in ("version", "checker_version"):
        if not isinstance(plan.get(name), str) or not plan[name].strip():
            gaps.append(f"coverage plan {name} is missing")
    requirements = _items(plan.get("requirements"))
    checks = _items(plan.get("checks"))
    controls = _items(plan.get("controls"))
    if not requirements:
        gaps.append("coverage requirements are missing")
    if not checks:
        gaps.append("coverage checks are missing")
    if not controls:
        gaps.append("independent positive and negative checker controls are missing")
    if not _array(plan.get("uncovered")):
        gaps.append("explicit uncovered requirement array is missing")
    check_ids: set[str] = set()
    for index, check in enumerate(checks):
        label = f"check[{index}]"
        if not isinstance(check, Mapping):
            gaps.append(f"{label}: check must be an object")
            continue
        identifier = check.get("id")
        if not isinstance(identifier, str) or not identifier.strip() or identifier in check_ids:
            gaps.append(f"{label}: check id is missing or duplicated")
        else:
            check_ids.add(identifier)
        if not _argv(check.get("command")):
            gaps.append(f"{label}: check command argv is missing")
        assertions = _items(check.get("assertions"))
        if not assertions:
            gaps.append(f"{label}: observable assertions are missing")
            continue
        identifiers: set[str] = set()
        for assertion in assertions:
            gaps.extend(_assertion_gaps(assertion, label))
            if isinstance(assertion, Mapping) and isinstance(assertion.get("id"), str):
                if assertion["id"] in identifiers:
                    gaps.append(f"{label}: assertion id is duplicated")
                identifiers.add(assertion["id"])
        if not any(isinstance(item, Mapping) and item.get("kind") == "observable" for item in assertions):
            gaps.append(f"{label}: an observable assertion is required")
    requirement_ids: set[str] = set()
    for index, requirement in enumerate(requirements):
        label = f"requirement[{index}]"
        if not isinstance(requirement, Mapping):
            gaps.append(f"{label}: requirement must be an object")
            continue
        identifier = requirement.get("id")
        if not isinstance(identifier, str) or not identifier.strip() or identifier in requirement_ids:
            gaps.append(f"{label}: requirement id is missing or duplicated")
        else:
            requirement_ids.add(identifier)
        if not isinstance(requirement.get("user_entry"), str) or not requirement["user_entry"].strip():
            gaps.append(f"{label}: actual user entry is missing")
        references = _items(requirement.get("checks"))
        if not references:
            gaps.append(f"{label}: check references are missing")
        elif any(not isinstance(item, str) or item not in check_ids for item in references):
            gaps.append(f"{label}: check reference is unknown")
    control_ids: set[str] = set()
    for index, control in enumerate(controls):
        gaps.extend(_assertion_gaps(control, f"control[{index}]", control=True))
        if isinstance(control, Mapping) and isinstance(control.get("id"), str):
            if control["id"] in control_ids:
                gaps.append("checker control id is duplicated")
            control_ids.add(control["id"])
    for expected in (True, False):
        if not any(isinstance(item, Mapping) and item.get("expected") is expected for item in controls):
            gaps.append(f"independent {'positive' if expected else 'negative'} checker control is missing")
    try:
        _json(plan)
    except VerificationError:
        gaps.append("coverage plan contains unsupported JSON data")
    return _unique(gaps)


def collect_inputs(declaration: Mapping[str, Any], plan: Mapping[str, Any]) -> dict[str, Any]:
    """Fingerprint explicit declarations without storing environment or command values."""
    fields: dict[str, Any] = {}
    gaps = _plan_gaps(plan)
    if not isinstance(declaration, Mapping):
        return {"schema_version": 1, "fields": fields, "digest": _digest(fields), "gaps": gaps + ["input declaration is missing"]}
    if type(declaration.get("schema_version")) is not int or declaration["schema_version"] != 1:
        gaps.append("input declaration schema is unsupported or missing")
    root: Path | None = None
    try:
        root = _root(declaration.get("root"))
        fields["root"] = str(root)
    except (OSError, ValueError, RuntimeError):
        gaps.append("input root is missing, unreadable, or invalid")
    if root is not None:
        try:
            fields["cwd"] = str(_contained(root, declaration.get("cwd"), directory=True))
        except (OSError, ValueError, RuntimeError):
            gaps.append("input cwd is missing, unreadable, or outside root")
    if not _argv(declaration.get("command")):
        gaps.append("input command argv is missing")
    else:
        fields["command"] = _digest(declaration["command"])
    for category in _FILE_CATEGORIES:
        paths = _items(declaration.get(category))
        if not paths:
            if declaration.get(category) == []:
                fields[category] = {}
                continue
            gaps.append(f"input category {category} is missing")
            continue
        fingerprints: dict[str, str] = {}
        for name in paths:
            try:
                relative = _path_name(name)
                if relative in fingerprints:
                    raise VerificationError("duplicate input path")
                if root is None:
                    raise VerificationError("root is unavailable")
                content = _contained(root, relative).read_bytes()
                fingerprints[relative] = hashlib.sha256(content).hexdigest()
            except (OSError, ValueError, RuntimeError):
                gaps.append(f"input category {category} has a missing, unreadable, or unsafe path")
        fields[category] = fingerprints
    for category in ("environment", "toolchain", "workspace_state"):
        values = declaration.get(category)
        if not isinstance(values, Mapping) or (category != "environment" and not values):
            gaps.append(f"input category {category} is missing")
            continue
        if any(not isinstance(name, str) or not name or value is None for name, value in values.items()):
            gaps.append(f"input category {category} has an unknown value")
            continue
        try:
            fields[category] = {name: _digest(value) for name, value in sorted(values.items())}
        except VerificationError:
            gaps.append(f"input category {category} has unsupported JSON data")
    test_scope = declaration.get("test_scope")
    if not _argv(test_scope):
        gaps.append("input test_scope is missing")
    else:
        fields["test_scope"] = _digest(test_scope)
    if declaration.get("impact") != "known":
        gaps.append("input impact is unknown; explicitly resolve affected inputs")
    else:
        fields["impact"] = "known"
    try:
        fields["coverage_plan"] = _digest(plan)
        fields["plan_version"] = _digest(plan.get("version"))
        fields["checker_version"] = _digest(plan.get("checker_version"))
    except (VerificationError, AttributeError):
        gaps.append("coverage plan fingerprint is unavailable")
    return {"schema_version": 1, "fields": fields, "digest": _digest(fields), "gaps": _unique(gaps)}


def _read_artifacts(root_value: Any, artifacts: Any) -> tuple[str | None, list[dict[str, Any]], list[str]]:
    if not _array(artifacts):
        raise VerificationError("artifacts must be an explicit array")
    names = [_path_name(name) for name in artifacts]
    if len(names) != len(set(names)):
        raise VerificationError("artifact paths must be unique")
    manifest: list[dict[str, Any]] = []
    gaps: list[str] = []
    try:
        root = _root(root_value)
    except (OSError, ValueError, RuntimeError):
        return None, manifest, ["evidence root is missing, unreadable, or invalid"]
    for name in names:
        try:
            content = _contained(root, name).read_bytes()
            manifest.append({"path": name, "sha256": hashlib.sha256(content).hexdigest(), "size_bytes": len(content)})
        except (OSError, ValueError, RuntimeError):
            gaps.append(f"evidence artifact missing, unreadable, or unsafe:{name}")
    return str(root), manifest, gaps


def _artifact_contents(terminal: Mapping[str, Any]) -> tuple[dict[str, bytes], list[str]]:
    raw_gaps = terminal.get("evidence_gaps", ())
    gaps: list[str] = (
        [item for item in raw_gaps if isinstance(item, str)]
        if isinstance(raw_gaps, (list, tuple)) else []
    )
    contents: dict[str, bytes] = {}
    try:
        root = _root(terminal.get("evidence_root"))
    except (OSError, ValueError, RuntimeError):
        return contents, _unique(gaps + ["evidence root is unavailable"])
    manifest = _items(terminal.get("artifacts"))
    if not manifest:
        if terminal.get("artifacts") == []:
            return contents, _unique(gaps)
        return contents, _unique(gaps + ["evidence manifest is missing"])
    for artifact in manifest:
        if not isinstance(artifact, Mapping):
            gaps.append("evidence manifest entry is invalid")
            continue
        try:
            name = _path_name(artifact.get("path"))
            if name in contents:
                raise VerificationError("duplicate manifest path")
            content = _contained(root, name).read_bytes()
            if (hashlib.sha256(content).hexdigest() != artifact.get("sha256")
                    or len(content) != artifact.get("size_bytes")):
                gaps.append(f"evidence artifact changed:{name}")
            else:
                contents[name] = content
        except (OSError, ValueError, RuntimeError):
            gaps.append("evidence artifact is missing, unreadable, or unsafe")
    return contents, _unique(gaps)


def _observed(content: bytes, assertion: Mapping[str, Any], *, control: bool = False) -> Any:
    text = content.decode("utf-8")
    if assertion.get("format", "text") == "text":
        return json.loads(text) if control else text
    value = json.loads(text)
    pointer = assertion.get("pointer", "")
    if pointer:
        for part in pointer[1:].split("/"):
            name = part.replace("~1", "/").replace("~0", "~")
            if isinstance(value, list):
                if not name.isdigit() or (len(name) > 1 and name.startswith("0")):
                    raise VerificationError("invalid JSON array pointer")
                value = value[int(name)]
            elif isinstance(value, Mapping):
                value = value[name]
            else:
                raise VerificationError("JSON pointer does not select an observed value")
    return value


def _assertion_result(assertion: Mapping[str, Any], contents: Mapping[str, bytes], *, control: bool = False) -> dict[str, Any]:
    result = {"id": assertion["id"], "artifact": assertion["artifact"], "status": "unknown"}
    if not control:
        result["kind"] = assertion["kind"]
    content = contents.get(assertion["artifact"])
    if content is None:
        result["gap"] = "assertion artifact is not present in the intact manifest"
        return result
    try:
        actual = _observed(content, assertion, control=control)
        expected = assertion["expected"]
        matches = _json(actual) == _json(expected)
        if control:
            matches = matches and type(actual) is bool
        result.update(status="passed" if matches else "failed",
                      expected_digest=_digest(expected), actual_digest=_digest(actual))
        if not matches:
            result["gap"] = "observed value differs from independently expected value"
    except (ValueError, KeyError, IndexError, TypeError, UnicodeError):
        result["gap"] = "artifact format or JSON pointer is not observable"
    return result


def _coverage(plan: Mapping[str, Any], terminal: Mapping[str, Any] | None,
              contents: Mapping[str, bytes], integrity_gaps: list[str], *, plan_changed: bool) -> dict[str, Any]:
    gaps = _plan_gaps(plan)
    result: dict[str, Any] = {"status": "unknown", "requirements": [], "checks": [], "controls": [], "gaps": gaps}
    if gaps:
        return result
    result["plan_digest"] = _digest(plan)
    if terminal is None or terminal.get("result") != "passed" or terminal.get("exit_code") != 0:
        gaps.append("coverage requires a complete passed terminal with integer exit zero")
    if integrity_gaps:
        gaps.extend(integrity_gaps)
    if gaps:
        return result
    checks: dict[str, dict[str, Any]] = {}
    for check in plan["checks"]:
        assertions = [_assertion_result(assertion, contents) for assertion in check["assertions"]]
        passed = all(item["status"] == "passed" for item in assertions)
        checks[check["id"]] = {"id": check["id"], "command_digest": _digest(check["command"]),
                              "status": "passed" if passed else "incomplete", "assertions": assertions}
    controls = [_assertion_result(control, contents, control=True) for control in plan["controls"]]
    controls_passed = all(item["status"] == "passed" for item in controls)
    for control in controls:
        if control["status"] != "passed":
            gaps.append(f"checker control is not effective:{control['id']}")
    for check in checks.values():
        if check["status"] != "passed":
            gaps.append(f"check has unverified or incorrect assertions:{check['id']}")
    if plan_changed:
        gaps.append("coverage plan changed; recorded evidence does not establish the new plan")
    if plan["uncovered"]:
        gaps.append("coverage plan declares uncovered requirements")
    requirements = []
    for requirement in plan["requirements"]:
        passed = (all(checks[name]["status"] == "passed" for name in requirement["checks"])
                  and controls_passed and not plan_changed and not plan["uncovered"])
        requirements.append({"id": requirement["id"], "user_entry": requirement["user_entry"],
                             "checks": list(requirement["checks"]), "status": "covered" if passed else "uncovered"})
    result.update(status="complete" if not gaps else "incomplete", requirements=requirements,
                  checks=list(checks.values()), controls=controls, gaps=_unique(gaps),
                  uncovered=[item["id"] for item in requirements if item["status"] != "covered"])
    return result


def _premises(value: Any) -> tuple[dict[str, str], list[str]]:
    if not isinstance(value, Mapping) or not value:
        return {}, ["explicit nonempty failure premises are missing"]
    fingerprints: dict[str, str] = {}
    gaps: list[str] = []

    def known(item: Any) -> bool:
        if item is None:
            return False
        if isinstance(item, Mapping):
            return all(isinstance(name, str) and known(child) for name, child in item.items())
        if _array(item):
            return all(known(child) for child in item)
        return True

    for name, item in value.items():
        if not isinstance(name, str) or not name.strip() or not known(item):
            gaps.append("failure premise name or value is unknown")
            continue
        try:
            fingerprints[name] = _digest(item)
        except VerificationError:
            gaps.append(f"failure premise has unsupported JSON data:{name}")
    return fingerprints, _unique(gaps)


class VerificationLedger:
    """Record exact-scope observations and assess evidence, never engineering state."""

    def __init__(self, adapter: CodexTrellisAdapter) -> None:
        self.adapter = adapter
        self.scope = adapter.scope

    def _source(self, source_scope: EventScope | Mapping[str, Any] | None) -> EventScope:
        source = self.scope if source_scope is None else (
            source_scope if isinstance(source_scope, EventScope) else EventScope.from_mapping(source_scope)
        )
        if any(getattr(source, name) != getattr(self.scope, name) for name in ("project_id", "worktree_id", "task_id")):
            raise VerificationError("source scope must retain the same project, worktree, and task")
        return source

    def _events(self, scope: EventScope) -> list[MemoryEvent]:
        return [event for event in self.adapter.store.read_events(scope) if event.kind == _KIND]

    @staticmethod
    def _record(event: MemoryEvent) -> dict[str, Any]:
        record = event.payload.get("verification")
        result = dict(record) if isinstance(record, Mapping) else {}
        result.update(event_id=event.event_id, cursor=event.store_sequence, source_scope=event.scope.as_dict())
        return result

    def _records(self, scope: EventScope, identifier: str, *, failure: bool = False) -> list[dict[str, Any]]:
        field = "approach_id" if failure else "verification_id"
        return [record for event in self._events(scope)
                for record in [self._record(event)] if record.get(field) == identifier]

    @staticmethod
    def _request(data: Mapping[str, Any], allowed: set[str]) -> dict[str, Any]:
        if not isinstance(data, Mapping):
            raise VerificationError("verification request must be an object")
        value = json.loads(_json(data))
        if set(value) - allowed:
            raise VerificationError("verification request contains unsupported or reserved fields")
        if type(value.get("schema_version")) is not int or value["schema_version"] != 1:
            raise VerificationError("verification request schema is unsupported or missing")
        return value

    def _retry(self, operation: str, request: Mapping[str, Any], key: str) -> CaptureReceipt | None:
        _text(key, "idempotency_key")
        for event in self.adapter.store.read_events(self.scope, include_deleted=True):
            if event.idempotency_key != key:
                continue
            record = self._record(event)
            if (event.kind != _KIND or record.get("operation") != operation
                    or record.get("request_digest") != _digest(request)):
                raise VerificationError("idempotency key already belongs to a different verification request")
            payload = {name: item for name, item in event.payload.items() if name != "_envelope"}
            return self.adapter.capture_receipt(source="manual", kind=_KIND, payload=payload, idempotency_key=key)
        return None

    def _capture(self, operation: str, request: Mapping[str, Any], record: Mapping[str, Any], key: str) -> CaptureReceipt:
        observation = dict(record)
        observation.update(schema_version=1, operation=operation, request_digest=_digest(request))
        return self.adapter.capture_receipt(source="manual", kind=_KIND,
                                            payload={"authority": "observation", "verification": observation},
                                            idempotency_key=key)

    @staticmethod
    def _lifecycle(records: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, dict[str, Any] | None, list[str]]:
        gaps: list[str] = []
        if any(type(record.get("schema_version")) is not int or record["schema_version"] != 1
               or record.get("operation") not in _OPERATIONS for record in records):
            gaps.append("verification history has an unsupported or malformed observation")
        starts = [record for record in records if record.get("operation") == "start"]
        terminals = [record for record in records if record.get("operation") == "terminal"]
        start = starts[0] if len(starts) == 1 else None
        terminal = terminals[0] if len(terminals) == 1 else None
        if start is None:
            gaps.append("exactly one verification start is required in the selected source scope")
        if terminal is None:
            gaps.append("exactly one complete terminal is required in the selected source scope")
        if start is not None and terminal is not None:
            if (terminal.get("start_event_id") != start["event_id"]
                    or not isinstance(start.get("cursor"), int) or not isinstance(terminal.get("cursor"), int)
                    or terminal["cursor"] <= start["cursor"]):
                gaps.append("terminal does not reference its preceding exact-scope start")
            try:
                VerificationLedger._terminal_status(terminal)
            except VerificationError:
                gaps.append("terminal result or exit code is inconsistent")
            if terminal.get("result") in {"unknown", "interrupted"}:
                gaps.append("verification terminal is unknown or interrupted")
        return start, terminal, gaps

    @staticmethod
    def _terminal_status(data: Mapping[str, Any]) -> None:
        result = data.get("result")
        exit_code = data.get("exit_code")
        if result not in {"passed", "failed", "unknown", "interrupted"}:
            raise VerificationError("terminal result is unsupported")
        if exit_code is not None and type(exit_code) is not int:
            raise VerificationError("terminal exit_code must be an integer or null")
        if result == "passed" and (type(exit_code) is not int or exit_code != 0):
            raise VerificationError("passed terminal requires integer exit zero")
        if result == "failed" and (type(exit_code) is not int or exit_code == 0):
            raise VerificationError("failed terminal requires a nonzero integer exit")

    def start(self, data: Mapping[str, Any], *, idempotency_key: str) -> CaptureReceipt:
        request = self._request(data, {"schema_version", "verification_id", "inputs", "plan"})
        identifier = _text(request.get("verification_id"), "verification_id")
        with self.adapter.store.transaction():
            retry = self._retry("start", request, idempotency_key)
            if retry is not None:
                return retry
            if self._records(self.scope, identifier):
                raise VerificationError("verification_id already has an observation in this exact scope")
            inputs = request.get("inputs")
            plan = request.get("plan")
            if not isinstance(inputs, Mapping) or not isinstance(plan, Mapping):
                raise VerificationError("start requires input declaration and coverage plan objects")
            record = {"verification_id": identifier, "inputs": collect_inputs(inputs, plan), "plan": plan}
            return self._capture("start", request, record, idempotency_key)

    def terminal(self, data: Mapping[str, Any], *, idempotency_key: str) -> CaptureReceipt:
        request = self._request(data, {"schema_version", "verification_id", "start_event_id", "result",
                                       "exit_code", "evidence_root", "artifacts"})
        identifier = _text(request.get("verification_id"), "verification_id")
        with self.adapter.store.transaction():
            retry = self._retry("terminal", request, idempotency_key)
            if retry is not None:
                return retry
            records = self._records(self.scope, identifier)
            starts = [record for record in records if record.get("operation") == "start" and record.get("schema_version") == 1]
            if len(starts) != 1 or request.get("start_event_id") != starts[0]["event_id"]:
                raise VerificationError("terminal requires its exact-scope start_event_id")
            if any(record.get("operation") == "terminal" for record in records):
                raise VerificationError("verification already has an authoritative terminal")
            self._terminal_status(request)
            root, manifest, gaps = _read_artifacts(request.get("evidence_root"), request.get("artifacts"))
            record = {name: request.get(name) for name in ("verification_id", "start_event_id", "result", "exit_code")}
            record.update(evidence_root=root, artifacts=manifest, evidence_gaps=gaps)
            return self._capture("terminal", request, record, idempotency_key)

    def assess(self, verification_id: str, declaration: Mapping[str, Any], plan: Mapping[str, Any],
               source_scope: EventScope | Mapping[str, Any] | None = None) -> dict[str, Any]:
        identifier = _text(verification_id, "verification_id")
        source = self._source(source_scope)
        current = collect_inputs(declaration, plan)
        with self.adapter.store.transaction():
            start, terminal, history_gaps = self._lifecycle(self._records(source, identifier))
            recovery_gaps = self.adapter.store.recovery_gaps()
        if recovery_gaps:
            history_gaps.append("store has durable recovery gaps; reconcile original evidence")
        previous = start.get("inputs", {}) if start is not None else {}
        if not isinstance(previous, Mapping) or previous.get("schema_version") != 1:
            previous = {}
            history_gaps.append("stored verification input fingerprint is missing or unsupported")
        previous_fields = previous.get("fields", {})
        if not isinstance(previous_fields, Mapping):
            previous_fields = {}
            history_gaps.append("stored verification fingerprint fields are malformed")
        previous_gaps = previous.get("gaps", ())
        if not _array(previous_gaps):
            previous_gaps = ["stored verification input gaps are malformed"]
        contents, integrity_gaps = _artifact_contents(terminal) if terminal is not None else ({}, [])
        gaps = _unique(history_gaps + list(previous_gaps) + current["gaps"] + integrity_gaps)
        differences = sorted(name for name in set(previous_fields) | set(current["fields"])
                             if previous_fields.get(name) != current["fields"].get(name))
        status = "unknown" if gaps else ("stale" if differences else "reusable_candidate")
        plan_changed = previous_fields.get("coverage_plan") != current["fields"].get("coverage_plan")
        coverage = _coverage(plan, terminal, contents, integrity_gaps + history_gaps, plan_changed=plan_changed)
        return {"schema_version": 1, "verification_id": identifier, "status": status,
                "applicability": {"status": status, "differences": differences, "gaps": gaps},
                "coverage": coverage, "source_scope": source.as_dict(),
                "start_event_id": start["event_id"] if start is not None else None,
                "terminal_event_id": terminal["event_id"] if terminal is not None else None,
                "terminal_result": terminal.get("result") if terminal is not None else "unknown",
                "differences": differences, "gaps": _unique(gaps + coverage["gaps"]),
                "final_acceptance_rerun_required": True, "acceptance": "not_granted"}

    def record_failure(self, data: Mapping[str, Any], *, idempotency_key: str) -> CaptureReceipt:
        request = self._request(data, {"schema_version", "approach_id", "verification_id", "premises", "reason"})
        identifier = _text(request.get("approach_id"), "approach_id")
        verification_id = _text(request.get("verification_id"), "verification_id")
        _text(request.get("reason"), "failure reason")
        with self.adapter.store.transaction():
            retry = self._retry("failure", request, idempotency_key)
            if retry is not None:
                return retry
            if self._records(self.scope, identifier, failure=True):
                raise VerificationError("approach_id already has a recorded failure in this exact scope")
            start, terminal, gaps = self._lifecycle(self._records(self.scope, verification_id))
            if gaps or start is None or terminal is None or terminal.get("result") != "failed":
                raise VerificationError("failed approach requires its complete exact-scope failed terminal")
            premises, premise_gaps = _premises(request.get("premises"))
            if premise_gaps:
                raise VerificationError("; ".join(premise_gaps))
            record = {"approach_id": identifier, "verification_id": verification_id, "premises": premises,
                      "reason": request["reason"], "start_event_id": start["event_id"],
                      "terminal_event_id": terminal["event_id"], "historical_result": "failed"}
            return self._capture("failure", request, record, idempotency_key)

    def reevaluate(self, approach_id: str, premises: Mapping[str, Any],
                   source_scope: EventScope | Mapping[str, Any] | None = None) -> dict[str, Any]:
        identifier = _text(approach_id, "approach_id")
        source = self._source(source_scope)
        current, gaps = _premises(premises)
        with self.adapter.store.transaction():
            records = [record for record in self._records(source, identifier, failure=True)
                       if record.get("operation") == "failure"]
            failure = records[0] if len(records) == 1 else None
            if failure is None or type(failure.get("schema_version")) is not int or failure["schema_version"] != 1:
                gaps.append("exactly one supported failed approach record is required in the source scope")
            previous = failure.get("premises", {}) if failure is not None else {}
            if not isinstance(previous, Mapping) or not previous:
                previous = {}
                gaps.append("original failure premises are missing")
            missing = sorted(set(previous) - set(current))
            gaps.extend(f"current failure premise is missing or unknown:{name}" for name in missing)
            if failure is not None:
                start, terminal, history_gaps = self._lifecycle(self._records(source, failure.get("verification_id", "")))
                gaps.extend(history_gaps)
                if (start is None or terminal is None or terminal.get("result") != "failed"
                        or failure.get("start_event_id") != start["event_id"]
                        or failure.get("terminal_event_id") != terminal["event_id"]):
                    gaps.append("historical failed verification references are unavailable or inconsistent")
            if self.adapter.store.recovery_gaps():
                gaps.append("store has durable recovery gaps; reconcile original failure evidence")
        differences = sorted(name for name in set(previous) | set(current)
                             if name in current and previous.get(name) != current[name])
        status = "unknown" if gaps else ("reevaluation_candidate" if differences else "keep_failure")
        return {"schema_version": 1, "approach_id": identifier, "status": status,
                "source_scope": source.as_dict(), "historical_result": "failed" if failure is not None else "unknown",
                "failure_event_id": failure["event_id"] if failure is not None else None,
                "verification_id": failure.get("verification_id") if failure is not None else None,
                "start_event_id": failure.get("start_event_id") if failure is not None else None,
                "terminal_event_id": failure.get("terminal_event_id") if failure is not None else None,
                "differences": differences, "gaps": _unique(gaps),
                "final_acceptance_rerun_required": True, "acceptance": "not_granted"}

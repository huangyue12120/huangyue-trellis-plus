"""A conservative, evidence-backed engineering executor."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from .adapters import CodexTrellisAdapter
from .contracts import (
    ENGINEERING_STATES,
    validate_engineering_evidence_type,
    validate_engineering_state,
    validate_handoff_action,
)
from .store import EventScope, MemoryEvent, StoreError


class ExecutorError(StoreError):
    """A requested engineering action is not safe to apply."""


class ClaimConflict(ExecutorError):
    """Another exact execution scope already owns the task."""


_TRANSITIONS = {
    "planned": "approved",
    "approved": "claimed",
    "claimed": "implementing",
    "implementing": "verifying",
    "verifying": "reviewed",
    "reviewed": "accepted",
    "accepted": "delivered",
}
_EVIDENCE_FOR_STATE = {
    "approved": "approval", "claimed": "handoff", "implementing": "implementation",
    "verifying": "verification_started", "reviewed": "spec_review",
    "accepted": "acceptance", "delivered": "delivery",
}
_RESERVED = {
    "state", "evidence_type", "handoff_action", "event_scope", "event_id", "cursor",
    "agent_id", "task_id", "source_adapter", "parent_agent_id",
}


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ExecutorError(f"{name} must be a non-empty string")
    return value


def _mapping(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ExecutorError(f"{name} must be an object")
    return dict(value)


def _command(value: Any) -> str | tuple[str, ...]:
    if isinstance(value, str) and value.strip():
        return value
    if isinstance(value, (list, tuple)) and value and all(isinstance(item, str) and item for item in value):
        return tuple(value)
    raise ExecutorError("verification command must be a non-empty string or argv")


def _same_command(left: Any, right: Any) -> bool:
    if isinstance(left, (list, tuple)) and isinstance(right, (list, tuple)):
        return tuple(left) == tuple(right)
    return left == right


def _same_json(left: Any, right: Any) -> bool:
    try:
        return json.dumps(left, sort_keys=True, separators=(",", ":"), ensure_ascii=False) == json.dumps(
            right, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
    except (TypeError, ValueError):
        return left == right


def _scope_text(scope: EventScope) -> str:
    return f"{scope.project_id}/{scope.worktree_id}/{scope.task_id}"


def _precedes(left: Mapping[str, Any], right: Mapping[str, Any]) -> bool:
    left_cursor = left.get("cursor")
    right_cursor = right.get("cursor")
    return type(left_cursor) is int and type(right_cursor) is int and 0 < left_cursor < right_cursor


@dataclass(frozen=True)
class ExecutorResult:
    status: str
    state: str
    event_id: str | None
    cursor: int | None
    receipt_status: str | None
    gaps: tuple[str, ...] = ()
    conflicts: tuple[str, ...] = ()

    def to_record(self) -> dict[str, Any]:
        return {
            "status": self.status, "state": self.state, "event_id": self.event_id,
            "cursor": self.cursor, "receipt_status": self.receipt_status,
            "gaps": list(self.gaps), "conflicts": list(self.conflicts),
        }


class EngineeringExecutor:
    """Apply evidence-backed transitions in one exact six-field scope."""

    def __init__(self, adapter: CodexTrellisAdapter, *, task_id: str | None = None) -> None:
        self.adapter = adapter
        self.scope = adapter.scope
        self.task_id = task_id or self.scope.task_id
        if self.task_id != self.scope.task_id:
            raise ExecutorError("task_id must match the executor scope")

    def _events(self) -> list[MemoryEvent]:
        return sorted(self.adapter.store.read_events(self.scope), key=lambda event: (event.store_sequence or 0, event.event_id))

    def _task_events(self) -> list[MemoryEvent]:
        return sorted(
            [event for event in self.adapter.store.read_events()
             if event.scope.project_id == self.scope.project_id
             and event.scope.worktree_id == self.scope.worktree_id
             and event.scope.task_id == self.scope.task_id],
            key=lambda event: (event.store_sequence or 0, event.event_id),
        )

    @staticmethod
    def _record_from_event(event: MemoryEvent) -> dict[str, Any] | None:
        engineering = event.payload.get("engineering")
        if not isinstance(engineering, Mapping):
            return None
        record = {key: value for key, value in engineering.items() if key != "data"}
        data = engineering.get("data")
        if isinstance(data, Mapping):
            for key, value in data.items():
                if key not in _RESERVED:
                    record.setdefault(key, value)
        # Authoritative fields always come from the immutable event and scope.
        record.update(
            event_id=event.event_id, cursor=event.store_sequence,
            event_scope=event.scope.as_dict(), agent_id=event.scope.agent_id,
            task_id=event.scope.task_id, source_adapter=event.source_adapter,
            parent_agent_id=event.parent_agent_id,
        )
        return record

    def _records(self, events: list[MemoryEvent] | None = None) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for event in self._events() if events is None else events:
            record = self._record_from_event(event)
            if record is not None:
                result.append(record)
        return result

    def _task_records(self) -> list[dict[str, Any]]:
        return self._records(self._task_events())

    @staticmethod
    def _raw_state(records: list[dict[str, Any]]) -> str:
        state = "planned"
        for record in records:
            candidate = record.get("state")
            if isinstance(candidate, str) and candidate in ENGINEERING_STATES:
                state = candidate
        return state

    @staticmethod
    def _latest(records: list[dict[str, Any]], evidence_type: str) -> dict[str, Any] | None:
        return next((record for record in reversed(records) if record.get("evidence_type") == evidence_type), None)

    @staticmethod
    def _latest_transition(records: list[dict[str, Any]], state: str) -> dict[str, Any] | None:
        previous = "planned"
        latest = None
        for record in records:
            candidate = record.get("state")
            if not isinstance(candidate, str) or candidate not in ENGINEERING_STATES:
                continue
            if (candidate != previous and candidate == state
                    and record.get("evidence_type") == _EVIDENCE_FOR_STATE.get(state)):
                latest = record
            previous = candidate
        return latest

    def _latest_review_result(self, records: list[dict[str, Any]]) -> dict[str, Any] | None:
        reviewed = self._latest_transition(records, "reviewed")
        return next(
            (record for record in reversed(records)
             if record.get("evidence_type") == "spec_review" and record is not reviewed),
            None,
        )

    @staticmethod
    def _latest_event(events: list[MemoryEvent], evidence_type: str, action: str | None = None) -> MemoryEvent | None:
        for event in reversed(events):
            engineering = event.payload.get("engineering")
            if not isinstance(engineering, Mapping) or engineering.get("evidence_type") != evidence_type:
                continue
            if action is None or engineering.get("handoff_action") == action:
                return event
        return None

    def _claim_scope(self, records: list[dict[str, Any]]) -> tuple[EventScope | None, list[str]]:
        owner: EventScope | None = None
        conflicts: list[str] = []
        for record in records:
            if record.get("handoff_action") not in {"claim", "resume"}:
                continue
            raw = record.get("event_scope")
            if not isinstance(raw, Mapping):
                continue
            candidate = EventScope.from_mapping(raw)
            if owner is None or record.get("handoff_action") == "resume":
                owner = candidate
            elif candidate != owner:
                conflicts.append("claim conflict: exact execution scope differs")
        return owner, conflicts

    @staticmethod
    def _check_files(root_value: Any, inputs: Any, label: str) -> list[str]:
        if root_value is None and inputs is None:
            return []
        if not isinstance(root_value, str) or not root_value.strip():
            return [f"{label} workspace_root is missing"]
        if not isinstance(inputs, Mapping) or not inputs:
            return [f"{label} inputs are missing"]
        root = Path(root_value).resolve()
        gaps: list[str] = []
        for name, expected in inputs.items():
            if not isinstance(name, str) or not name or Path(name).is_absolute():
                gaps.append(f"{label} input path is invalid")
                continue
            if not isinstance(expected, str) or not expected.strip():
                gaps.append(f"{label} input digest is invalid:{name}")
                continue
            candidate = (root / name).resolve()
            try:
                candidate.relative_to(root)
            except ValueError:
                gaps.append(f"{label} input escapes workspace:{name}")
                continue
            if not candidate.is_file():
                gaps.append(f"{label} input missing:{name}")
                continue
            actual = hashlib.sha256(candidate.read_bytes()).hexdigest()
            if actual != expected:
                gaps.append(f"{label} inputs changed:{name}")
        return list(dict.fromkeys(gaps))

    def _authority_gaps(self, records: list[dict[str, Any]]) -> list[str]:
        plan = self._latest(records, "plan")
        if plan is None:
            return []
        return self._check_files(plan.get("workspace_root"), plan.get("authoritative_inputs"), "authoritative")

    def _workspace_gaps(self, records: list[dict[str, Any]]) -> list[str]:
        start = self._latest(records, "verification_started")
        if start is None:
            return []
        return self._check_files(start.get("workspace_root"), start.get("workspace_inputs"), "workspace")

    def _approval_gaps(self, records: list[dict[str, Any]]) -> list[str]:
        plan = self._latest(records, "plan")
        approval = self._latest(records, "approval")
        if plan is None or approval is None:
            return []
        gaps: list[str] = []
        if approval.get("plan_event_id") != plan.get("event_id"):
            gaps.append("current plan changed after approval")
        for field in ("plan_revision", "plan_digest", "scope"):
            if approval.get(field) != plan.get(field):
                gaps.append("approval does not match the current plan")
        return list(dict.fromkeys(gaps))

    def _snapshot(self) -> tuple[str, list[dict[str, Any]], list[str], list[str], str | None]:
        records = self._task_records()
        raw_state = self._raw_state(records)
        state = raw_state
        gaps = self._approval_gaps(records) + self._authority_gaps(records) + self._workspace_gaps(records)
        latest_terminal = self._latest(records, "verification_result")
        latest_review = self._latest_review_result(records)
        if latest_terminal is not None and latest_terminal.get("result") in {"failed", "unknown"}:
            gaps.append("verification is not a passed terminal result")
        if latest_review is not None and latest_review.get("result") in {"failed", "unknown"}:
            gaps.append("spec review is not passed")
        if raw_state in {"reviewed", "accepted", "delivered"}:
            reviewed = self._latest_transition(records, "reviewed")
            try:
                self._validate_review_transition(records, reviewed or {})
            except ExecutorError as error:
                gaps.append(str(error))
        if gaps and raw_state not in {"planned", "interrupted"}:
            workspace_only = raw_state == "implementing" and all(
                gap.startswith("workspace") for gap in gaps
            )
            if not workspace_only:
                state = "unknown"
        owner, conflicts = self._claim_scope(records)
        claimant = owner.agent_id if owner is not None else None
        return state, records, list(dict.fromkeys(gaps)), list(dict.fromkeys(conflicts)), claimant

    def status(self) -> ExecutorResult:
        state, _, gaps, conflicts, _ = self._snapshot()
        owner, _ = self._claim_scope(self._task_records())
        if owner is not None and owner != self.scope:
            conflicts.append("task is owned by another execution")
        return ExecutorResult("conflict" if conflicts else "ok", state, None, None, None,
                              tuple(dict.fromkeys(gaps)), tuple(dict.fromkeys(conflicts)))

    def _validate_data(self, data: Mapping[str, Any], *, allow_agent: bool = False) -> dict[str, Any]:
        value = _mapping(data, "engineering data")
        for key in value:
            if key in _RESERVED and not (allow_agent and key == "agent_id"):
                raise ExecutorError(f"reserved engineering field: {key}")
        return value

    def _existing_result(self, key: str, *, state: str, data: Mapping[str, Any],
                         evidence_type: str, handoff_action: str | None = None) -> ExecutorResult | None:
        key = _text(key, "idempotency_key")
        for event in self._events():
            if event.idempotency_key != key:
                continue
            engineering = event.payload.get("engineering")
            if not isinstance(engineering, Mapping):
                raise ExecutorError("idempotency key already belongs to a different event")
            existing_data = engineering.get("data", {})
            requested_data: Mapping[str, Any] = data
            if evidence_type == "approval":
                existing_data = dict(existing_data) if isinstance(existing_data, Mapping) else existing_data
                requested_data = dict(data)
                if isinstance(existing_data, dict):
                    existing_data.pop("plan_event_id", None)
                    existing_data.pop("plan_cursor", None)
                requested_data.pop("plan_event_id", None)
                requested_data.pop("plan_cursor", None)
            if (engineering.get("state") != state or engineering.get("evidence_type") != evidence_type
                    or engineering.get("handoff_action") != handoff_action
                    or not _same_json(existing_data, dict(requested_data))):
                raise ExecutorError("idempotency key already belongs to a different engineering action")
            return ExecutorResult("duplicate", state, event.event_id, event.store_sequence, "duplicate")
        return None

    def _capture(self, *, evidence_type: str, data: Mapping[str, Any], state: str,
                 idempotency_key: str, handoff_action: str | None = None,
                 parent_agent_id: str | None = None) -> ExecutorResult:
        validate_engineering_evidence_type(evidence_type)
        validate_engineering_state(state)
        if handoff_action is not None:
            validate_handoff_action(handoff_action)
        engineering: dict[str, Any] = {
            "schema_version": 1, "evidence_type": evidence_type, "state": state,
            "agent_id": self.scope.agent_id, "task_id": self.task_id, "data": dict(data),
        }
        if handoff_action is not None:
            engineering["handoff_action"] = handoff_action
        receipt = self.adapter.capture_receipt(
            source="manual", kind="engineering",
            payload={"authority": "engineering_observation", "engineering": engineering},
            idempotency_key=_text(idempotency_key, "idempotency_key"), parent_agent_id=parent_agent_id,
        )
        return ExecutorResult("duplicate" if receipt.status == "duplicate" else "persisted", state,
                              receipt.event_id, receipt.cursor, receipt.status)

    def _require_owner(self, owner: EventScope | None) -> None:
        if owner is None:
            raise ClaimConflict("task is not claimed by this execution")
        if owner != self.scope:
            raise ClaimConflict("task is owned by another execution")

    def _guard_progression(self, records: list[dict[str, Any]], *, include_workspace: bool = True) -> None:
        gaps = self._approval_gaps(records) + self._authority_gaps(records)
        if include_workspace:
            gaps += self._workspace_gaps(records)
        if gaps:
            if any(gap.startswith("authoritative") or gap.startswith("current plan") or gap.startswith("approval") for gap in gaps):
                raise ExecutorError("authoritative inputs changed or approval is stale: " + "; ".join(dict.fromkeys(gaps)))
            raise ExecutorError("workspace inputs changed: " + "; ".join(dict.fromkeys(gaps)))

    def _dependencies(self, records: list[dict[str, Any]]) -> list[str]:
        plan = self._latest(records, "plan")
        if plan is None:
            return []
        values = plan.get("dependencies", ())
        if isinstance(values, Mapping):
            values = values.get(self.task_id, ())
        if not isinstance(values, (list, tuple, set)):
            raise ExecutorError("plan dependencies must be an array")
        return [_text(item, "dependency task") for item in values]

    def _check_dependencies(self, dependencies: list[str]) -> None:
        if not dependencies:
            return
        by_task: dict[str, list[dict[str, Any]]] = {}
        for event in self.adapter.store.read_events():
            if event.scope.project_id != self.scope.project_id or event.scope.worktree_id != self.scope.worktree_id:
                continue
            record = self._record_from_event(event)
            if record is not None:
                by_task.setdefault(event.scope.task_id, []).append(record)
        complete: set[str] = set()
        for task_id, records in by_task.items():
            delivered = self._latest_transition(records, "delivered")
            if delivered is None or self._raw_state(records) != "delivered":
                continue
            try:
                if self._approval_gaps(records):
                    continue
                self._validate_delivery(records, delivered, check_inputs=False)
            except ExecutorError:
                continue
            complete.add(task_id)
        missing = [item for item in dependencies if item not in complete]
        if missing:
            raise ExecutorError("dependencies are not complete: " + ", ".join(missing))

    def _validate_plan_and_approval(self, records: list[dict[str, Any]], data: dict[str, Any]) -> dict[str, Any]:
        plan = self._latest(records, "plan")
        if plan is None:
            raise ExecutorError("approval requires a recorded plan")
        for field in ("plan_revision", "plan_digest", "scope"):
            _text(plan.get(field), f"plan {field}")
        if plan["scope"] != _scope_text(self.scope):
            raise ExecutorError("plan scope does not match executor scope")
        for field in ("approved_by", "approval_source", "plan_revision", "plan_digest", "scope"):
            _text(data.get(field), f"approval {field}")
        for field in ("plan_revision", "plan_digest", "scope"):
            if data[field] != plan[field]:
                raise ExecutorError("approval does not match current plan")
        authority_gaps = self._authority_gaps(records)
        if authority_gaps:
            raise ExecutorError("authoritative inputs changed: " + "; ".join(authority_gaps))
        result = dict(data)
        result.update(plan_event_id=plan["event_id"], plan_cursor=plan.get("cursor"))
        return result

    def _validate_start(self, data: dict[str, Any]) -> dict[str, Any]:
        result = dict(data)
        result["command"] = _command(result.get("command"))
        if "workspace_inputs" in result or "workspace_root" in result:
            if not isinstance(result.get("workspace_inputs"), Mapping) or not result.get("workspace_inputs"):
                raise ExecutorError("verification workspace_inputs must be a non-empty object")
            gaps = self._check_files(result.get("workspace_root"), result.get("workspace_inputs"), "workspace")
            if gaps:
                raise ExecutorError("workspace inputs changed or are invalid: " + "; ".join(gaps))
        return result

    def _validate_terminal(
        self,
        records: list[dict[str, Any]],
        data: dict[str, Any],
        *,
        check_inputs: bool = True,
    ) -> None:
        start = self._latest(records, "verification_started")
        if start is None or data.get("verification_id") != start.get("event_id"):
            raise ExecutorError("verification must reference latest start")
        if not _same_command(data.get("command"), start.get("command")):
            raise ExecutorError("verification command does not match latest start")
        result = _text(data.get("result"), "verification result")
        exit_code = data.get("exit_code")
        if result == "passed" and (type(exit_code) is not int or exit_code != 0):
            raise ExecutorError("passed verification requires exit_code 0")
        if result == "failed" and (type(exit_code) is not int or exit_code == 0):
            raise ExecutorError("failed verification requires a nonzero exit_code")
        if result == "unknown" and exit_code is not None and type(exit_code) is not int:
            raise ExecutorError("unknown verification exit_code must be an integer or null")
        if result not in {"passed", "failed", "unknown"}:
            raise ExecutorError("verification result must be passed, failed, or unknown")
        if check_inputs:
            workspace_gaps = self._workspace_gaps(records)
            if workspace_gaps:
                raise ExecutorError("workspace inputs changed: " + "; ".join(workspace_gaps))

    def _validate_spec_review(self, records: list[dict[str, Any]], data: dict[str, Any]) -> None:
        terminal = self._latest(records, "verification_result")
        start = self._latest(records, "verification_started")
        if terminal is None or start is None or terminal.get("verification_id") != start.get("event_id"):
            raise ExecutorError("spec review requires the latest verification result")
        if data.get("verification_result_id") != terminal.get("event_id"):
            raise ExecutorError("spec review must reference latest verification result")
        if _text(data.get("result"), "spec review result") not in {"passed", "failed", "unknown"}:
            raise ExecutorError("spec review result must be passed, failed, or unknown")
        _text(data.get("source"), "spec review source")

    def record(self, evidence_type: str, data: Mapping[str, Any], *,
               idempotency_key: str, state: str | None = None) -> ExecutorResult:
        evidence_type = validate_engineering_evidence_type(evidence_type)
        value = self._validate_data(data)
        with self.adapter.store.transaction():
            records = self._task_records()
            raw_state = self._raw_state(records)
            if state is not None and validate_engineering_state(state) != raw_state:
                raise ExecutorError("record cannot change engineering state")
            duplicate = self._existing_result(idempotency_key, state=raw_state, data=value,
                                              evidence_type=evidence_type)
            if duplicate is not None:
                return duplicate
            owner, conflicts = self._claim_scope(records)
            if conflicts:
                raise ClaimConflict("; ".join(conflicts))
            if evidence_type in {"implementation", "verification_started", "verification_result", "spec_review"}:
                self._require_owner(owner)
                self._guard_progression(records)
            if evidence_type == "approval":
                raise ExecutorError("approval must use the approved transition")
            if evidence_type == "verification_started":
                value = self._validate_start(value)
            elif evidence_type == "verification_result":
                self._validate_terminal(records, value)
            elif evidence_type == "spec_review":
                self._validate_spec_review(records, value)
            return self._capture(evidence_type=evidence_type, data=value, state=raw_state,
                                 idempotency_key=idempotency_key)

    def transition(self, target_state: str, *, data: Mapping[str, Any], idempotency_key: str) -> ExecutorResult:
        target_state = validate_engineering_state(target_state)
        value = self._validate_data(data, allow_agent=target_state == "claimed")
        if target_state == "claimed" and "agent_id" in value:
            if value.pop("agent_id") != self.scope.agent_id:
                raise ClaimConflict("claim agent_id does not match executor scope")
        with self.adapter.store.transaction():
            return self._transition_locked(target_state, value, idempotency_key)

    def _transition_locked(self, target_state: str, value: dict[str, Any], key: str) -> ExecutorResult:
        records = self._task_records()
        raw_state = self._raw_state(records)
        evidence = "handoff" if target_state == "interrupted" else _EVIDENCE_FOR_STATE.get(target_state, "gap")
        expected_handoff_action = {
            "claimed": "claim",
            "interrupted": "interrupt",
        }.get(target_state)
        duplicate = self._existing_result(key, state=target_state, data=value, evidence_type=evidence,
                                          handoff_action=expected_handoff_action)
        if duplicate is not None:
            return duplicate
        owner, conflicts = self._claim_scope(records)
        if conflicts:
            raise ClaimConflict("; ".join(conflicts))
        if target_state == "interrupted":
            self._require_owner(owner)
            if raw_state not in {"claimed", "implementing", "verifying"}:
                raise ExecutorError(f"invalid transition: {raw_state} -> interrupted")
            return self._capture(evidence_type="handoff", data=value, state="interrupted", idempotency_key=key,
                                 handoff_action="interrupt")
        if target_state == "approved":
            if raw_state != "planned":
                raise ExecutorError(f"invalid transition: {raw_state} -> approved")
            value = self._validate_plan_and_approval(records, value)
        else:
            expected = _TRANSITIONS.get(raw_state)
            if expected != target_state:
                raise ExecutorError(f"invalid transition: {raw_state} -> {target_state}")
            if target_state in {"claimed", "implementing", "verifying", "reviewed", "accepted", "delivered"}:
                if target_state != "claimed" or owner is not None:
                    self._require_owner(owner)
                self._guard_progression(records, include_workspace=target_state not in {"claimed", "implementing", "verifying"})
            if target_state == "claimed":
                self._check_dependencies(self._dependencies(records))
            elif target_state == "verifying":
                value = self._validate_start(value)
            elif target_state == "reviewed":
                self._validate_review_transition(records, value)
            elif target_state == "accepted":
                self._validate_acceptance(records, value)
            elif target_state == "delivered":
                self._validate_delivery(records, value)
        return self._capture(evidence_type=evidence, data=value, state=target_state, idempotency_key=key,
                             handoff_action="claim" if target_state == "claimed" else None)

    def _validate_review_transition(
        self,
        records: list[dict[str, Any]],
        data: dict[str, Any],
        *,
        check_inputs: bool = True,
    ) -> None:
        terminal = self._latest(records, "verification_result")
        start = self._latest(records, "verification_started")
        review = self._latest_review_result(records)
        if terminal is None or start is None or terminal.get("verification_id") != start.get("event_id"):
            raise ExecutorError("review requires a terminal verification result")
        self._validate_terminal(records, terminal, check_inputs=check_inputs)
        if terminal.get("result") != "passed":
            raise ExecutorError("review requires passed verification")
        if review is None or review.get("verification_result_id") != terminal.get("event_id"):
            raise ExecutorError("review requires the latest spec review")
        self._validate_spec_review(records, review)
        if review.get("result") != "passed":
            raise ExecutorError("spec review is not passed")
        if not _precedes(start, terminal) or not _precedes(terminal, review):
            raise ExecutorError("review evidence is not in verification order")
        owner, conflicts = self._claim_scope(records)
        chain = [start, terminal, review]
        if "event_scope" in data:
            chain.append(data)
        if owner is None or conflicts or any(record.get("event_scope") != owner.as_dict() for record in chain):
            raise ExecutorError("review evidence does not match the claimant execution")
        if data.get("spec_review_id") != review.get("event_id"):
            raise ExecutorError("review must reference current spec review")
        if "cursor" in data and not _precedes(review, data):
            raise ExecutorError("review transition must follow the spec review")
        _text(data.get("reviewer"), "reviewer")

    def _validate_acceptance(
        self,
        records: list[dict[str, Any]],
        data: dict[str, Any],
        *,
        check_inputs: bool = True,
    ) -> None:
        if data.get("result") != "passed":
            raise ExecutorError("acceptance requires result passed")
        reviewed = self._latest_transition(records, "reviewed")
        if reviewed is None:
            raise ExecutorError("acceptance requires the current reviewed transition")
        self._validate_review_transition(records, reviewed, check_inputs=check_inputs)
        if data.get("review_event_id") != reviewed.get("event_id"):
            raise ExecutorError("acceptance must reference current review")
        if "cursor" in data and not _precedes(reviewed, data):
            raise ExecutorError("acceptance must follow the reviewed transition")
        requirements = data.get("requirements")
        if not isinstance(requirements, (list, tuple)) or not requirements or not all(isinstance(item, str) and item.strip() for item in requirements):
            raise ExecutorError("acceptance requires non-empty requirements")
        _text(data.get("accepted_by"), "accepted_by")
        _text(data.get("acceptance_source"), "acceptance_source")

    def _validate_delivery(
        self,
        records: list[dict[str, Any]],
        data: dict[str, Any],
        *,
        check_inputs: bool = True,
    ) -> None:
        accepted = self._latest_transition(records, "accepted")
        if accepted is None or data.get("acceptance_event_id") != accepted.get("event_id"):
            raise ExecutorError("delivery must reference current acceptance")
        self._validate_acceptance(records, accepted, check_inputs=check_inputs)
        if "cursor" in data and not _precedes(accepted, data):
            raise ExecutorError("delivery must follow the acceptance transition")
        _text(data.get("artifact"), "artifact")
        _text(data.get("delivery"), "delivery")

    def handoff(self, action: str, *, target_agent_id: str | None = None,
                data: Mapping[str, Any] | None = None, idempotency_key: str) -> ExecutorResult:
        action = validate_handoff_action(action)
        value = self._validate_data(data or {}, allow_agent=action == "claim")
        if action == "claim" and "agent_id" in value:
            if value.pop("agent_id") != self.scope.agent_id:
                raise ClaimConflict("claim agent_id does not match executor scope")
        if target_agent_id is not None:
            value["target_agent_id"] = _text(target_agent_id, "target_agent_id")
        with self.adapter.store.transaction():
            if action == "resume":
                return self._resume_locked(idempotency_key, value)
            records = self._task_records()
            raw_state = self._raw_state(records)
            owner, conflicts = self._claim_scope(records)
            if conflicts:
                raise ClaimConflict("; ".join(conflicts))
            if action == "claim":
                if owner is not None and owner != self.scope:
                    raise ClaimConflict("task is owned by another execution")
                if raw_state not in {"approved", "claimed"}:
                    raise ExecutorError(f"claim requires approved state, found {raw_state}")
                self._guard_progression(records, include_workspace=False)
                self._check_dependencies(self._dependencies(records))
                value.setdefault("claim_reason", "explicit handoff claim")
                return self._capture(evidence_type="handoff", data=value, state="claimed", idempotency_key=idempotency_key,
                                     handoff_action="claim")
            if action == "interrupt":
                self._require_owner(owner)
                return self._transition_locked("interrupted", value, idempotency_key)
            if action == "complete":
                self._require_owner(owner)
                if raw_state != "delivered":
                    raise ExecutorError(f"handoff complete requires delivered state, found {raw_state}")
            elif action in {"progress", "ack"}:
                self._require_owner(owner)
            return self._capture(evidence_type="handoff", data=value, state=raw_state, idempotency_key=idempotency_key,
                                 handoff_action=action, parent_agent_id=self.scope.agent_id if target_agent_id else None)

    def resume(self, *, idempotency_key: str, data: Mapping[str, Any] | None = None) -> ExecutorResult:
        with self.adapter.store.transaction():
            return self._resume_locked(idempotency_key, self._validate_data(data or {}))

    def _resume_locked(self, key: str, value: dict[str, Any]) -> ExecutorResult:
        duplicate = self._existing_result(
            key,
            state="implementing",
            data=value,
            evidence_type="handoff",
            handoff_action="resume",
        )
        if duplicate is not None:
            return duplicate
        events = self._task_events()
        records = self._records(events)
        raw_state = self._raw_state(records)
        interrupt = self._latest_event(events, "handoff", "interrupt")
        if interrupt is None or raw_state != "interrupted":
            raise ExecutorError(f"resume requires interrupted state, found {raw_state}")
        authority_gaps = self._authority_gaps(records)
        if authority_gaps:
            raise ExecutorError("authoritative inputs changed: " + "; ".join(authority_gaps))
        source_scope = value.get("source_scope")
        source_event_id = value.get("source_event_id")
        if not isinstance(source_scope, Mapping) or not isinstance(source_event_id, str) or not source_event_id.strip():
            raise ExecutorError("resume source scope and source event are required")
        parsed = EventScope.from_mapping(source_scope)
        if parsed != interrupt.scope or source_event_id != interrupt.event_id:
            raise ExecutorError("resume source scope does not match interrupted execution")
        if (parsed.project_id, parsed.worktree_id, parsed.task_id) != (self.scope.project_id, self.scope.worktree_id, self.scope.task_id):
            raise ExecutorError("resume source scope does not match destination task")
        return self._capture(evidence_type="handoff", data=value, state="implementing", idempotency_key=key,
                             handoff_action="resume", parent_agent_id=interrupt.scope.agent_id)

    def recovery(self) -> dict[str, Any]:
        state, records, gaps, conflicts, claimant = self._snapshot()
        allowed = {
            "planned": "record plan", "approved": "claim task", "claimed": "record implementation",
            "implementing": "start verification", "verifying": "record passed verification and spec review",
            "reviewed": "record requirements acceptance", "accepted": "record delivery",
            "delivered": "none", "interrupted": "resume after checking the persisted gap",
            "blocked": "reconcile gaps", "unknown": "reconcile gaps",
        }[state]
        return {
            "scope": self.scope.as_dict(), "state": state, "claimant": claimant,
            "records": records[-32:], "gaps": list(dict.fromkeys(gaps)),
            "conflicts": list(dict.fromkeys(conflicts)), "first_allowed_action": allowed,
        }

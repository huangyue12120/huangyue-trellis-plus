"""Reviewed project memory over the local ledger; evidence is never permission."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from .adapters import CodexTrellisAdapter
from .store import EventScope, MemoryEvent, StoreError


class ProjectMemoryError(StoreError):
    """A candidate or its review cannot be safely recorded or selected."""


def canonical_json(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True, ensure_ascii=False,
                          separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as error:
        raise ProjectMemoryError("project memory requires finite JSON data") from error


def content_digest(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def require_text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ProjectMemoryError(f"{name} must be a non-empty string")
    return value


def _strings(value: Any, name: str, *, required: bool = False) -> list[str]:
    if not isinstance(value, (list, tuple)) or (required and not value):
        raise ProjectMemoryError(f"{name} must be an array{' with at least one item' if required else ''}")
    return list(dict.fromkeys(require_text(item, name) for item in value))


def event_dependencies(event: MemoryEvent) -> set[str]:
    result: set[str] = set()
    for name in ("source_event_ids", "depends_on_event_ids"):
        values = event.payload.get(name, ())
        if isinstance(values, (list, tuple)):
            result.update(item for item in values if isinstance(item, str))
    return result


def source_gaps(events: Mapping[str, MemoryEvent], event_ids: Sequence[str],
                scope: EventScope) -> list[str]:
    pending = list(event_ids)
    seen: set[str] = set()
    gaps: list[str] = []
    while pending:
        event_id = pending.pop()
        if event_id in seen:
            continue
        seen.add(event_id)
        event = events.get(event_id)
        if event is None or event.payload.get("purged") is True:
            gaps.append(f"source_unavailable:{event_id}")
            continue
        if (event.scope.project_id, event.scope.worktree_id) != (scope.project_id, scope.worktree_id):
            gaps.append(f"source_scope_mismatch:{event_id}")
        envelope = event.payload.get("_envelope")
        if isinstance(envelope, Mapping):
            coverage = envelope.get("coverage")
            if isinstance(coverage, Mapping) and (
                coverage.get("gaps") or coverage.get("truncated")
                or coverage.get("original_available") is False
            ):
                gaps.append(f"source_incomplete:{event_id}")
            binding = envelope.get("binding")
            if not isinstance(binding, Mapping) or binding.get("status") != "confirmed":
                gaps.append(f"source_binding_unknown:{event_id}")
        pending.extend(event_dependencies(event))
    return sorted(set(gaps))


def human_review(events: Mapping[str, MemoryEvent], event_id: str, *,
                 namespace: str, expected: Mapping[str, Any], scope: EventScope,
                 after_cursor: int, before_cursor: int | None = None) -> dict[str, Any]:
    event = events.get(require_text(event_id, "human_event_id"))
    if event is None or source_gaps(events, [event_id], scope):
        raise ProjectMemoryError("human review original is missing or incomplete")
    if event.scope != scope or event.kind != "user_message" or event.source_adapter != "codex":
        raise ProjectMemoryError("human review requires an original user event in the current exact scope")
    if event.parent_agent_id is not None:
        raise ProjectMemoryError("delegated or ancestor evidence is not a current human review")
    cursor = event.store_sequence or 0
    if cursor <= after_cursor or (before_cursor is not None and cursor >= before_cursor):
        raise ProjectMemoryError("human review does not follow the exact current object")
    envelope = event.payload.get("_envelope")
    source = envelope.get("source") if isinstance(envelope, Mapping) else None
    binding = envelope.get("binding") if isinstance(envelope, Mapping) else None
    coverage = envelope.get("coverage") if isinstance(envelope, Mapping) else None
    if (not isinstance(source, Mapping) or source.get("adapter_id") != "codex"
            or source.get("event_name") != "UserPromptSubmit"
            or not isinstance(source.get("native_event_id"), str) or not source["native_event_id"]
            or not isinstance(binding, Mapping) or binding.get("scope") != scope.as_dict()
            or not isinstance(coverage, Mapping) or coverage.get("original_available") is not True):
        raise ProjectMemoryError("human review needs attributable native provenance and original coverage")
    hook = event.payload.get("hook")
    if not isinstance(hook, Mapping) or hook.get("hook_event_name") != "UserPromptSubmit":
        raise ProjectMemoryError("assistant or worker observations cannot approve project memory")
    prompt = hook.get("prompt")
    if not isinstance(prompt, str):
        raise ProjectMemoryError("human review requires the original user text, not an interpreted actor field")
    try:
        document = json.loads(prompt)
    except ValueError as error:
        raise ProjectMemoryError("human review must explicitly bind the exact object in its original text") from error
    review = document.get(namespace) if isinstance(document, Mapping) else None
    if not isinstance(review, Mapping) or any(
        name not in review or canonical_json(review.get(name)) != canonical_json(value)
        for name, value in expected.items()
    ):
        raise ProjectMemoryError("human review does not match the exact current revision, scope and action")
    reviewer = require_text(review.get("reviewer"), "human reviewer")
    return {"human_event_id": event_id, "reviewer": reviewer,
            "source_event_ids": [event_id], "scope": scope.as_dict()}


def _documents(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, (list, tuple)) or not value:
        raise ProjectMemoryError("document_refs must reference authoritative documents")
    result = []
    for reference in value:
        if not isinstance(reference, Mapping):
            raise ProjectMemoryError("document_refs entries must be objects")
        name = require_text(reference.get("path"), "document path")
        path = Path(name)
        digest = require_text(reference.get("digest"), "document digest")
        if path.is_absolute() or ".." in path.parts or "\0" in name or not path.parts:
            raise ProjectMemoryError("document paths must stay within the explicit worktree")
        if len(digest) != 64 or any(character not in "0123456789abcdef" for character in digest):
            raise ProjectMemoryError("document digest must be a lowercase SHA-256 fingerprint")
        result.append({"path": path.as_posix(), "digest": digest})
    if len({item["path"] for item in result}) != len(result):
        raise ProjectMemoryError("document_refs contains duplicate paths")
    return sorted(result, key=lambda item: item["path"])


def document_gaps(references: Sequence[Mapping[str, str]], root: Path | None) -> list[str]:
    if root is None:
        return ["documents_unverified:no_explicit_worktree_root"]
    gaps = []
    for reference in references:
        path = root / reference["path"]
        try:
            resolved = path.resolve(strict=True)
            if not resolved.is_relative_to(root) or not resolved.is_file():
                gaps.append(f"document_unsafe:{reference['path']}")
            elif hashlib.sha256(resolved.read_bytes()).hexdigest() != reference["digest"]:
                gaps.append(f"document_changed:{reference['path']}")
        except OSError:
            gaps.append(f"document_missing:{reference['path']}")
    return gaps


def _dsh(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ProjectMemoryError("dsh must be an object")
    result: dict[str, Any] = {
        name: require_text(value.get(name), f"dsh.{name}")
        for name in ("title", "problem", "decision")
    }
    if not result["title"].startswith("Agent Note:"):
        raise ProjectMemoryError("dsh.title must start with 'Agent Note:'")
    alternatives = value.get("alternatives")
    if not isinstance(alternatives, (list, tuple)):
        raise ProjectMemoryError("dsh.alternatives must be an array")
    result["alternatives"] = []
    for alternative in alternatives:
        if not isinstance(alternative, Mapping):
            raise ProjectMemoryError("real alternatives need an option and rejection reason")
        result["alternatives"].append({
            name: require_text(alternative.get(name), f"alternative.{name}")
            for name in ("option", "rejection_reason")
        })
    result["no_alternatives_reason"] = (
        require_text(value.get("no_alternatives_reason"), "dsh.no_alternatives_reason")
        if not alternatives else None
    )
    for name in ("benefits", "costs", "verification", "implementation_evidence", "gaps"):
        result[name] = _strings(value.get(name), f"dsh.{name}", required=name in {"benefits", "costs"})
    return result


def _applicability(value: Any, scope: EventScope) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ProjectMemoryError("applicability must be an object")
    project = value.get("project_id", value.get("project"))
    worktree = value.get("worktree_id", scope.worktree_id)
    if project != scope.project_id or worktree != scope.worktree_id:
        raise ProjectMemoryError("applicability must use the candidate's explicit project and worktree")
    return {"project_id": project, "worktree_id": worktree,
            "task_ids": _strings(value.get("task_ids", value.get("tasks", [])), "applicability.task_ids"),
            "conditions": _strings(value.get("conditions", []), "applicability.conditions"),
            "exceptions": _strings(value.get("exceptions", []), "applicability.exceptions")}


def _identity(value: Mapping[str, Any]) -> dict[str, Any]:
    candidate_id = require_text(value.get("candidate_id"), "candidate_id")
    revision = value.get("revision")
    if type(revision) is not int or revision < 1:
        raise ProjectMemoryError("candidate revision must be a positive integer")
    return {"candidate_id": candidate_id, "revision": revision,
            "digest": require_text(value.get("digest"), "candidate digest")}


class ProjectMemory:
    """Versioned suggestions and exact human-reviewed cross-task retrieval."""

    def __init__(self, adapter: CodexTrellisAdapter, *,
                 worktree_root: Path | str | None = None,
                 disclosure_policy: Mapping[str, Any] | None = None) -> None:
        self.adapter = adapter
        self.store = adapter.store
        self.scope = adapter.scope
        self.root = Path(worktree_root).resolve(strict=True) if worktree_root is not None else None
        if self.root is not None and not self.root.is_dir():
            raise ProjectMemoryError("worktree_root must be a directory")
        self.disclosure_policy = disclosure_policy

    def _events(self) -> dict[str, MemoryEvent]:
        return {event.event_id: event for event in self.store.read_events()}

    def _retry(self, operation: str, data: Mapping[str, Any], key: str) -> dict[str, Any] | None:
        require_text(key, "idempotency_key")
        for event in self.store.read_events(self.scope, include_deleted=True):
            if event.idempotency_key != key:
                continue
            if (event.kind != "project_memory" or event.payload.get("operation") != operation
                    or canonical_json(event.payload.get("request")) != canonical_json(data)):
                raise ProjectMemoryError("idempotency key belongs to a different or purged operation")
            return self._result(event)
        return None

    @staticmethod
    def _result(event: MemoryEvent) -> dict[str, Any]:
        payload = json.loads(canonical_json(event.payload))
        result = dict(payload.get("candidate", payload.get("data", {})))
        result.update(event_id=event.event_id, operation=payload["operation"], status="recorded")
        return result

    def _append(self, operation: str, request: Mapping[str, Any], data: Mapping[str, Any],
                dependencies: Sequence[str], key: str, *, candidate: bool = False) -> dict[str, Any]:
        event = self.adapter.capture(
            source="manual", kind="project_memory", idempotency_key=key,
            payload={"schema_version": 1, "operation": operation,
                     "request": dict(request), "candidate" if candidate else "data": dict(data),
                     "source_event_ids": sorted(set(dependencies)),
                     "depends_on_event_ids": sorted(set(dependencies))},
        )
        return self._result(event)

    @staticmethod
    def _candidate_key(candidate: Mapping[str, Any]) -> tuple[str, int, str]:
        identity = _identity(candidate)
        return identity["candidate_id"], identity["revision"], identity["digest"]

    def create_candidate(self, data: Mapping[str, Any], *, idempotency_key: str) -> dict[str, Any]:
        if not isinstance(data, Mapping):
            raise ProjectMemoryError("candidate data must be an object")
        request = json.loads(canonical_json(data))
        with self.store.transaction():
            duplicate = self._retry("create", request, idempotency_key)
            if duplicate is not None:
                return duplicate
            models, _, _, _ = self._projection()
            candidate_id = require_text(request.get("candidate_id"), "candidate_id")
            previous = models.get(candidate_id)
            if previous is not None and not self._same_task(previous["scope"], self.scope):
                raise ProjectMemoryError("candidate revisions must stay in their originating task")
            revision = previous["revision"] + 1 if previous is not None else 1
            candidate = {
                "candidate_id": candidate_id, "revision": revision, "scope": self.scope.as_dict(),
                "topic": require_text(request.get("topic"), "topic"),
                "applicability": _applicability(request.get("applicability"), self.scope),
                "source_event_ids": _strings(request.get("source_event_ids"), "source_event_ids", required=True),
                "document_refs": _documents(request.get("document_refs")),
                "dsh": _dsh(request.get("dsh")),
                "supersedes": _strings(request.get("supersedes", []), "supersedes"),
                "conflicts": _strings(request.get("conflicts", []), "conflicts"),
            }
            if candidate_id in candidate["supersedes"] or candidate_id in candidate["conflicts"]:
                raise ProjectMemoryError("a candidate cannot replace or conflict with itself")
            candidate["digest"] = content_digest(candidate)
            dependencies = list(candidate["source_event_ids"])
            if previous is not None:
                dependencies.append(previous["event_id"])
            return self._append("create", request, candidate, dependencies, idempotency_key, candidate=True)

    @staticmethod
    def _same_task(value: Mapping[str, Any], scope: EventScope) -> bool:
        return all(value.get(name) == getattr(scope, name)
                   for name in ("project_id", "worktree_id", "task_id"))

    def _target(self, models: Mapping[str, dict[str, Any]], value: Mapping[str, Any],
                *, current_task: bool = True) -> dict[str, Any]:
        identity = _identity(value)
        candidate = models.get(identity["candidate_id"])
        if candidate is None or any(candidate.get(name) != item for name, item in identity.items()):
            raise ProjectMemoryError("review must reference the exact current candidate revision and digest")
        if current_task and not self._same_task(candidate["scope"], self.scope):
            raise ProjectMemoryError("review cannot inherit authority from another or ancestor task")
        return candidate

    @staticmethod
    def _review_expected(data: Mapping[str, Any], candidate: Mapping[str, Any]) -> dict[str, Any]:
        expected = {**_identity(candidate), "action": data["action"], "scope": candidate["scope"]}
        if data["action"] == "supersede":
            expected["replacement"] = _identity(data["replacement"])
        return expected

    def _projection(self) -> tuple[dict[str, dict[str, Any]], dict[str, set[str]], list[str], dict[str, MemoryEvent]]:
        events = self._events()
        models: dict[str, dict[str, Any]] = {}
        explicit: list[tuple[tuple[str, int, str], tuple[str, int, str]]] = []
        resolutions: dict[frozenset[tuple[str, int, str]], tuple[str, int, str]] = {}
        gaps: list[str] = []
        for event in events.values():
            if event.kind != "project_memory" or event.payload.get("purged"):
                continue
            if (event.scope.project_id, event.scope.worktree_id) != (self.scope.project_id, self.scope.worktree_id):
                continue
            operation = event.payload.get("operation")
            try:
                if operation == "create":
                    raw = event.payload.get("candidate")
                    if not isinstance(raw, Mapping):
                        raise ProjectMemoryError("candidate is missing")
                    candidate = json.loads(canonical_json(raw))
                    identity = _identity(candidate)
                    unsigned = {name: value for name, value in candidate.items() if name != "digest"}
                    previous = models.get(identity["candidate_id"])
                    expected_revision = previous["revision"] + 1 if previous else 1
                    if (candidate.get("scope") != event.scope.as_dict()
                            or content_digest(unsigned) != candidate["digest"]
                            or candidate["revision"] != expected_revision):
                        raise ProjectMemoryError("candidate revision or digest is invalid")
                    _dsh(candidate["dsh"])
                    _documents(candidate["document_refs"])
                    _applicability(candidate["applicability"], event.scope)
                    candidate.update(event_id=event.event_id, cursor=event.store_sequence,
                                     note_status="proposed", promotion_status="candidate",
                                     review_event_ids=[], engineering_state="unknown",
                                     verification_state="unknown", trellis_state="not_modified")
                    models[candidate["candidate_id"]] = candidate
                elif operation in {"review", "lifecycle"}:
                    data = event.payload.get("data")
                    if not isinstance(data, Mapping):
                        raise ProjectMemoryError("operation data is missing")
                    candidate = self._target(models, data, current_task=False)
                    if not self._same_task(candidate["scope"], event.scope):
                        raise ProjectMemoryError("review task is not the source task")
                    if operation == "lifecycle":
                        if data.get("status") not in {"proposed", "implemented", "rejected", "archived"}:
                            raise ProjectMemoryError("invalid note lifecycle")
                        candidate["note_status"] = data["status"]
                        continue
                    human_review(events, data["human_event_id"], namespace="project_memory_review",
                                 expected=self._review_expected(data, candidate), scope=event.scope,
                                 after_cursor=candidate["cursor"], before_cursor=event.store_sequence)
                    statuses = {"approve": "approved", "reject": "rejected", "request_changes": "pending_review",
                                "revoke": "revoked", "supersede": "superseded"}
                    if data["action"] not in statuses:
                        raise ProjectMemoryError("unsupported review action")
                    candidate["promotion_status"] = statuses[data["action"]]
                    candidate["review_event_ids"].append(event.event_id)
                    candidate["human_event_id"] = data["human_event_id"]
                    candidate["review"] = dict(data)
                elif operation in {"conflict", "resolve_conflict"}:
                    data = event.payload["data"]
                    candidates = [self._target(models, item, current_task=False) for item in data["candidates"]]
                    if len(candidates) < 2:
                        raise ProjectMemoryError("conflict requires at least two exact candidates")
                    identifiers = [candidate["candidate_id"] for candidate in candidates]
                    if operation == "conflict":
                        keys = [self._candidate_key(candidate) for candidate in candidates]
                        explicit.extend((first, second) for first in keys for second in keys if first != second)
                        for pair in list(resolutions):
                            if pair.issubset(keys):
                                del resolutions[pair]
                    else:
                        expected = {"action": "resolve_conflict", "candidates": data["candidates"],
                                    "selected": data["selected"], "scope": event.scope.as_dict()}
                        human_review(events, data["human_event_id"], namespace="project_memory_review",
                                     expected=expected, scope=event.scope,
                                     after_cursor=max(candidate["cursor"] for candidate in candidates),
                                     before_cursor=event.store_sequence)
                        selected = self._target(models, data["selected"], current_task=False)
                        if selected["candidate_id"] not in identifiers:
                            raise ProjectMemoryError("selected candidate is outside the conflict")
                        keys = [self._candidate_key(candidate) for candidate in candidates]
                        selected_key = self._candidate_key(selected)
                        for first in keys:
                            for second in keys:
                                if first != second:
                                    resolutions[frozenset((first, second))] = selected_key
            except (KeyError, TypeError, ValueError) as error:
                gaps.append(f"invalid_project_event:{event.event_id}:{error}")
        conflicts: dict[str, set[str]] = {candidate_id: set() for candidate_id in models}
        active = [candidate for candidate in models.values()
                  if candidate["promotion_status"] not in {"rejected", "revoked", "superseded"}]
        for first in active:
            for second in active:
                if first["candidate_id"] >= second["candidate_id"]:
                    continue
                first_id, second_id = first["candidate_id"], second["candidate_id"]
                first_key, second_key = self._candidate_key(first), self._candidate_key(second)
                first_tasks, second_tasks = first["applicability"]["task_ids"], second["applicability"]["task_ids"]
                overlaps = not first_tasks or not second_tasks or bool(set(first_tasks) & set(second_tasks))
                competing = overlaps and first["topic"] == second["topic"] and first["dsh"]["decision"] != second["dsh"]["decision"]
                declared = (first_key, second_key) in explicit or (second_key, first_key) in explicit or (
                    second_id in first["conflicts"] or first_id in second["conflicts"]
                )
                if not competing and not declared:
                    continue
                winner = resolutions.get(frozenset((first_key, second_key)))
                if winner is None:
                    conflicts[first_id].add(second_id)
                    conflicts[second_id].add(first_id)
                else:
                    if winner not in {first_key, second_key}:
                        conflicts[first_id].add(second_id)
                        conflicts[second_id].add(first_id)
                        continue
                    loser = second if winner == first_key else first
                    loser["adjudicated_against"] = winner
        for candidate in models.values():
            candidate["gaps"] = source_gaps(events, candidate["source_event_ids"], self.scope)
            candidate["gaps"].extend(document_gaps(candidate["document_refs"], self.root))
            candidate["unresolved_conflicts"] = sorted(conflicts[candidate["candidate_id"]])
            if candidate["unresolved_conflicts"] or candidate.get("adjudicated_against"):
                candidate["effective_promotion_status"] = "conflict"
            else:
                candidate["effective_promotion_status"] = candidate["promotion_status"]
        return models, conflicts, gaps, events

    def review(self, data: Mapping[str, Any], *, idempotency_key: str) -> dict[str, Any]:
        request = json.loads(canonical_json(data))
        action = request.get("action")
        if action not in {"approve", "reject", "request_changes", "revoke", "supersede"}:
            raise ProjectMemoryError("unsupported project review action")
        with self.store.transaction():
            duplicate = self._retry("review", request, idempotency_key)
            if duplicate is not None:
                return duplicate
            models, _, gaps, events = self._projection()
            candidate = self._target(models, request)
            if action == "approve" and (candidate["gaps"] or gaps or
                                        candidate["effective_promotion_status"] == "conflict"):
                raise ProjectMemoryError("promotion requires current sources, documents and resolved conflicts")
            if action == "revoke" and candidate["promotion_status"] != "approved":
                raise ProjectMemoryError("only an approved candidate can be revoked")
            if action == "supersede":
                replacement = self._target(models, request.get("replacement", {}))
                if (replacement["effective_promotion_status"] != "approved" or replacement["gaps"]
                        or replacement["candidate_id"] == candidate["candidate_id"]):
                    raise ProjectMemoryError("supersession requires a different current approved replacement")
            proof = human_review(events, request.get("human_event_id"), namespace="project_memory_review",
                                 expected=self._review_expected(request, candidate), scope=self.scope,
                                 after_cursor=candidate["cursor"])
            recorded = {**request, "reviewer": proof["reviewer"], "scope": self.scope.as_dict()}
            return self._append("review", request, recorded,
                                [candidate["event_id"], proof["human_event_id"]], idempotency_key)

    def approve(self, data: Mapping[str, Any], *, idempotency_key: str) -> dict[str, Any]:
        return self.review({**dict(data), "action": "approve"}, idempotency_key=idempotency_key)

    def reject(self, data: Mapping[str, Any], *, idempotency_key: str) -> dict[str, Any]:
        return self.review({**dict(data), "action": "reject"}, idempotency_key=idempotency_key)

    def revoke(self, data: Mapping[str, Any], *, idempotency_key: str) -> dict[str, Any]:
        return self.review({**dict(data), "action": "revoke"}, idempotency_key=idempotency_key)

    def supersede(self, data: Mapping[str, Any], *, idempotency_key: str) -> dict[str, Any]:
        return self.review({**dict(data), "action": "supersede"}, idempotency_key=idempotency_key)

    def set_note_status(self, data: Mapping[str, Any], *, idempotency_key: str) -> dict[str, Any]:
        request = json.loads(canonical_json(data))
        if request.get("status") not in {"proposed", "implemented", "rejected", "archived"}:
            raise ProjectMemoryError("unsupported note lifecycle status")
        with self.store.transaction():
            duplicate = self._retry("lifecycle", request, idempotency_key)
            if duplicate is not None:
                return duplicate
            models, _, _, _ = self._projection()
            candidate = self._target(models, request)
            if request["status"] == "implemented":
                evidence = candidate["dsh"].get("implementation_evidence")
                if not isinstance(evidence, list) or not evidence:
                    raise ProjectMemoryError(
                        "implemented note status requires non-empty dsh.implementation_evidence"
                    )
                if candidate["gaps"]:
                    raise ProjectMemoryError(
                        "implemented note status requires current source and document evidence"
                    )
            return self._append("lifecycle", request, request, [candidate["event_id"]], idempotency_key)

    def _conflict(self, operation: str, data: Mapping[str, Any], key: str) -> dict[str, Any]:
        request = json.loads(canonical_json(data))
        with self.store.transaction():
            duplicate = self._retry(operation, request, key)
            if duplicate is not None:
                return duplicate
            models, conflicts, _, events = self._projection()
            values = request.get("candidates")
            if not isinstance(values, list) or len(values) < 2:
                raise ProjectMemoryError("conflict needs at least two exact candidates")
            candidates = [self._target(models, value) for value in values]
            identifiers = {candidate["candidate_id"] for candidate in candidates}
            if len(identifiers) != len(candidates):
                raise ProjectMemoryError("conflict candidates must be distinct")
            dependencies = [candidate["event_id"] for candidate in candidates]
            if operation == "resolve_conflict":
                selected = self._target(models, request.get("selected", {}))
                if selected["candidate_id"] not in identifiers or conflicts[selected["candidate_id"]] - identifiers:
                    raise ProjectMemoryError("adjudication must cover all competing candidates")
                expected = {"action": "resolve_conflict", "candidates": values,
                            "selected": request["selected"], "scope": self.scope.as_dict()}
                proof = human_review(events, request.get("human_event_id"), namespace="project_memory_review",
                                     expected=expected, scope=self.scope,
                                     after_cursor=max(candidate["cursor"] for candidate in candidates))
                dependencies.append(proof["human_event_id"])
            else:
                require_text(request.get("reason"), "conflict reason")
            return self._append(operation, request, request, dependencies, key)

    def mark_conflict(self, data: Mapping[str, Any], *, idempotency_key: str) -> dict[str, Any]:
        return self._conflict("conflict", data, idempotency_key)

    def resolve_conflict(self, data: Mapping[str, Any], *, idempotency_key: str) -> dict[str, Any]:
        return self._conflict("resolve_conflict", data, idempotency_key)

    def get(self, candidate_id: str) -> dict[str, Any]:
        with self.store.transaction():
            models, _, _, _ = self._projection()
            candidate = models.get(require_text(candidate_id, "candidate_id"))
            if candidate is None:
                raise ProjectMemoryError("candidate is missing or its sources were purged")
            return candidate

    def retrieve(self, *, topic: str | None = None,
                 conditions: Sequence[str] | None = None) -> dict[str, Any]:
        supplied = set(_strings(conditions or [], "conditions"))
        with self.store.transaction():
            models, _, projection_gaps, _ = self._projection()
            result: dict[str, Any] = {"scope": self.scope.as_dict(), "local_only": True,
                                      "approved": [], "suggestions": [], "excluded": [],
                                      "gaps": projection_gaps, "authority": "memory is evidence, not a new execution grant"}
            for candidate in models.values():
                if topic is not None and candidate["topic"] != topic:
                    continue
                applicability = candidate["applicability"]
                gaps = list(candidate["gaps"])
                tasks = applicability["task_ids"]
                if tasks and self.scope.task_id not in tasks:
                    gaps.append("applicability:task_not_selected")
                if set(applicability["conditions"]) - supplied:
                    gaps.append("applicability:conditions_unverified")
                if set(applicability["exceptions"]) & supplied:
                    gaps.append("applicability:exception_matches")
                if candidate["effective_promotion_status"] == "conflict":
                    gaps.append("unresolved_or_adjudicated_conflict")
                candidate["retrieval_gaps"] = gaps
                if candidate["effective_promotion_status"] == "approved" and not gaps and not projection_gaps:
                    result["approved"].append(candidate)
                elif self._same_task(candidate["scope"], self.scope):
                    result["suggestions"].append(candidate)
                else:
                    result["excluded"].append({**_identity(candidate), "scope": candidate["scope"],
                                                "promotion_status": candidate["effective_promotion_status"],
                                                "gaps": gaps or ["not_approved"]})
            return result

    def render_candidate(self, candidate_id: str) -> str:
        candidate = self.get(candidate_id)
        note = candidate["dsh"]
        lines = [f"# {note['title']}", "",
                 f"Status: {candidate['note_status']} | Promotion: {candidate['effective_promotion_status']}",
                 f"Candidate: {candidate_id} / revision {candidate['revision']} / {candidate['digest']}",
                 "Engineering: unknown; verification: unknown; Trellis task: not modified", ""]
        for heading, key in (("Problem", "problem"), ("Decision", "decision"),
                             ("Alternatives", "alternatives"), ("Benefits", "benefits"),
                             ("Costs", "costs"), ("Verification", "verification"),
                             ("Implementation Evidence", "implementation_evidence"), ("Gaps", "gaps")):
            value = note[key]
            lines.extend([f"## {heading}", ""])
            if isinstance(value, list):
                lines.extend(f"- {item['option']}: {item['rejection_reason']}" if isinstance(item, dict)
                             else f"- {item}" for item in value)
                if not value:
                    lines.append(note.get("no_alternatives_reason") or "No evidence recorded; unknown.")
            else:
                lines.append(value)
            lines.append("")
        lines.extend(["## Sources and Replacement Relations", "",
                      canonical_json({"source_event_ids": candidate["source_event_ids"],
                                      "document_refs": candidate["document_refs"],
                                      "supersedes": candidate["supersedes"],
                                      "conflicts": candidate["conflicts"],
                                      "current_gaps": candidate["gaps"]})])
        return "\n".join(lines)

    def disclosure_preview(self, data: Mapping[str, Any], *, idempotency_key: str) -> dict[str, Any]:
        from .disclosure import DisclosureBoundary

        return DisclosureBoundary(self.adapter, policy=self.disclosure_policy).preview(data, idempotency_key=idempotency_key)

    def authorize_disclosure(self, data: Mapping[str, Any], *, idempotency_key: str) -> dict[str, Any]:
        from .disclosure import DisclosureBoundary

        return DisclosureBoundary(self.adapter, policy=self.disclosure_policy).authorize(data, idempotency_key=idempotency_key)

    def disclosure_audit(self) -> dict[str, Any]:
        from .disclosure import DisclosureBoundary

        return DisclosureBoundary(self.adapter, policy=self.disclosure_policy).audit()

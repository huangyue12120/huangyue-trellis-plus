"""Deterministic, conservative semantic projection of persisted evidence.

This module intentionally understands a small structured vocabulary. Free-form
messages remain observations unless they contain an explicit, uniquely scoped
action. Tool output never grants authority and a verification start never
becomes a passing result.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from .store import EventScope, MemoryEvent


@dataclass(frozen=True)
class SemanticProjection:
    scope: EventScope
    cursor: int
    entries: tuple[Mapping[str, Any], ...]
    gaps: tuple[Mapping[str, Any], ...]
    input_digest: str
    rule_version: str = "2"
    processing: tuple[Mapping[str, Any], ...] = ()

    def to_record(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "rule_version": self.rule_version,
            "scope": self.scope.as_dict(),
            "cursor": self.cursor,
            "entries": [dict(entry) for entry in self.entries],
            "gaps": [dict(gap) for gap in self.gaps],
            "input_digest": self.input_digest,
            "processing": [dict(item) for item in self.processing],
        }


def _digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode()
    ).hexdigest()


def _hook(event: MemoryEvent) -> Mapping[str, Any] | None:
    value = event.payload.get("hook")
    return value if isinstance(value, Mapping) else None


def _entry(event: MemoryEvent, kind: str, value: Mapping[str, Any], *,
           status: str = "observed") -> dict[str, Any]:
    envelope = event.payload.get("_envelope")
    source_ref = envelope.get("source") if isinstance(envelope, Mapping) else None
    return {
        **dict(value),
        "kind": kind,
        "status": status,
        "event_id": event.event_id,
        "cursor": event.store_sequence,
        "scope": event.scope.as_dict(),
        "rule_version": "2",
        "derived_by": "deterministic_task_memory",
        "source_event_ids": [event.event_id],
        "source_adapter": event.source_adapter,
        "source_ref": dict(source_ref) if isinstance(source_ref, Mapping) else None,
    }


def _gap(event: MemoryEvent, reason: str, **extra: Any) -> dict[str, Any]:
    return _entry(event, "semantic_gap", {"reason": reason, **extra}, status="unknown")


def _structured_user_action(event: MemoryEvent, hook: Mapping[str, Any]) -> dict[str, Any] | None:
    action = hook.get("semantic_action")
    if not isinstance(action, Mapping):
        return None
    action_type = action.get("type")
    if action_type not in {"question", "constraint", "approval", "decision", "answer",
                           "proposal", "observation", "blocker", "next_step", "tradeoff"}:
        return None
    revision = action.get("revision")
    scope = action.get("scope")
    if action_type == "approval" and (
        not isinstance(revision, str) or not revision.strip()
        or not isinstance(scope, str) or not scope.strip()
    ):
        return None
    return {"action": dict(action), "source": "user"}


def _action_entries(event: MemoryEvent, action: Mapping[str, Any], actor: str,
                    revisions: Mapping[str, str]) -> list[dict[str, Any]]:
    kind = str(action["type"])
    statuses = {"question": "open", "proposal": "proposed", "blocker": "blocked",
                "next_step": "proposed", "observation": "observed", "tradeoff": "proposed"}
    status = statuses.get(kind, "confirmed" if actor == "user" else "observed")
    documents = action.get("document_revisions", revisions)
    if not isinstance(documents, Mapping) or any(
        not isinstance(name, str) or not isinstance(digest, str)
        for name, digest in documents.items()
    ):
        documents = revisions
    result = [_entry(event, kind, {
        "value": dict(action), "source": actor, "revision": action.get("revision"),
        "document_revisions": dict(documents),
    }, status=status)]
    if kind == "question":
        result[0]["question_id"] = action.get("id", event.event_id)
    if kind == "answer":
        result[0]["question_id"] = action.get("question_id")
    if kind in {"tradeoff", "decision", "proposal"} and action.get("alternatives"):
        alternatives = action.get("alternatives")
        question = action.get("question")
        consequences = action.get("consequences")
        if (isinstance(question, str) and question.strip()
                and isinstance(alternatives, (list, tuple)) and len(alternatives) >= 2
                and all(isinstance(item, (str, Mapping)) and bool(item) for item in alternatives)
                and isinstance(consequences, (str, list, Mapping)) and bool(consequences)):
            result.append(_entry(event, "dsh_candidate", {
                "candidate_id": _digest({"scope": event.scope.as_dict(), "event": event.event_id}),
                "source": actor, "question": question, "alternatives": list(alternatives),
                "consequences": consequences, "decision": action.get("decision", action.get("value")),
                "decision_status": "confirmed" if actor == "user" and kind == "decision" else "proposed",
                "document_revisions": dict(documents),
                "evidence": action.get("evidence", []), "gaps": action.get("gaps", []),
                "promotion": "requires_separate_human_review",
            }, status="candidate"))
    return result


def _interpret_event(event: MemoryEvent, revisions: dict[str, str]) -> tuple[
    list[dict[str, Any]], list[dict[str, Any]], str
]:
    envelope = event.payload.get("_envelope")
    if isinstance(envelope, Mapping):
        binding = envelope.get("binding")
        expected = "unassigned" if event.scope.task_id == "__unassigned__" else "confirmed"
        if isinstance(binding, Mapping) and binding.get("status") != expected:
            return [], [_gap(event, "binding_not_projected", binding_status=binding.get("status"))], "excluded"
        coverage = envelope.get("coverage")
        if isinstance(coverage, Mapping) and (
            coverage.get("gaps") or coverage.get("truncated")
            or coverage.get("original_available") is False
        ):
            gaps = [_gap(event, "excluded_or_incomplete_input",
                         coverage_gaps=list(coverage.get("gaps", ())),
                         truncated=bool(coverage.get("truncated")))]
            if coverage.get("original_available") is False:
                gaps.append(_gap(event, "original_unavailable"))
            return [], gaps, "excluded"
    hook = _hook(event)
    if hook is None:
        if event.kind == "task_snapshot":
            documents = event.payload.get("documents")
            gaps = []
            if isinstance(documents, Mapping):
                for name, value in documents.items():
                    if isinstance(value, Mapping) and isinstance(value.get("sha256"), str):
                        previous = revisions.get(str(name))
                        current = value["sha256"]
                        if previous is not None and previous != current:
                            gaps.append(_gap(event, "document_revision_conflict", document=str(name),
                                             previous=previous, current=current))
                        revisions[str(name)] = current
            return [_entry(event, "document_snapshot", {
                "documents": dict(documents) if isinstance(documents, Mapping) else {},
            })], gaps, "processed"
        if event.source_adapter == "manual" and event.kind == "task_memory":
            actor = event.payload.get("actor")
            action = event.payload.get("semantic_action")
            if actor == "user":
                structured = _structured_user_action(event, event.payload)
                if structured is not None:
                    return _action_entries(event, structured["action"], "user", revisions), [], "processed"
            if actor == "agent" and isinstance(action, Mapping) and action.get("type") in {
                "question", "proposal", "observation", "blocker", "next_step", "tradeoff",
            }:
                return _action_entries(event, action, "agent", revisions), [], "processed"
        reason = str(event.payload.get("gap_kind", "unsupported_input")) if event.kind == "gap" else "unsupported_input"
        return [], [_gap(event, reason, event_kind=event.kind)], "unsupported"
    name = hook.get("hook_event_name")
    if name == "UserPromptSubmit" and event.kind == "user_message":
        structured = _structured_user_action(event, hook)
        if structured is not None:
            return _action_entries(event, structured["action"], "user", revisions), [], "processed"
        prompt = hook.get("prompt")
        reason = "ambiguous_continuation" if isinstance(prompt, str) and prompt.strip().lower() in {
            "continue", "继续",
        } else "unsupported_user_text"
        return [_entry(event, "clarification_or_observation", {
            "text": prompt, "text_available": isinstance(prompt, str), "source": "user",
        })], [_gap(event, reason)], "unsupported"
    if name in {"PreToolUse", "PostToolUse"}:
        tool_name = str(hook.get("tool_name", ""))
        tool_input = hook.get("tool_input")
        command = ""
        if isinstance(tool_input, Mapping):
            command = str(tool_input.get("command", tool_input.get("cmd", "")))
        is_verification = (
            tool_name.lower().split(".")[-1] in {"test", "check", "verify", "lint", "pytest", "vitest", "typecheck"}
            or bool(re.search(r"(?:^|[\s/])(?:pytest|vitest|basedpyright|tsc|eslint)(?:\s|$)", command))
            or bool(re.search(r"(?:^|\s)(?:npm|pnpm|yarn)\s+(?:run\s+)?(?:test|lint|typecheck)(?:\s|$)", command))
        )
        if is_verification:
            response = hook.get("tool_response")
            exit_code = response.get("exit_code", response.get("returncode")) if isinstance(response, Mapping) else None
            terminal = name == "PostToolUse" and type(exit_code) is int
            return [_entry(event, "verification", {
                "tool": tool_name, "tool_use_id": hook.get("tool_use_id"), "source": "tool",
                "input_available": tool_input is not None,
                "exit_code": exit_code if terminal else None,
                "result": ("passed" if exit_code == 0 else "failed") if terminal else "unknown",
            }, status="terminal" if terminal else "running")], [], "processed"
        return [_entry(event, "execution_observation", {
            "tool": tool_name, "source": "tool", "response": hook.get("tool_response"),
        })], [_gap(event, "tool_observation_not_authority", tool=tool_name)], "unsupported"
    if name in {"Stop", "SubagentStop"}:
        action = hook.get("semantic_action")
        entries = []
        if isinstance(action, Mapping) and action.get("type") in {
            "question", "proposal", "observation", "blocker", "next_step", "tradeoff",
        }:
            entries.extend(_action_entries(event, action, "agent", revisions))
        entries.append(_entry(event, "agent_observation", {
            "text": hook.get("last_assistant_message"), "source": "agent",
        }))
        return entries, [_gap(event, "verification_or_agent_state_unknown")], "partial"
    if name in {"SessionStart", "SubagentStart", "SessionEnd", "PreCompact", "PostCompact"}:
        return [_entry(event, "lifecycle", {"event": name, "source": "host"})], [], "processed"
    return [], [_gap(event, "unsupported_input", event_name=name)], "unsupported"


def project_events(events: Sequence[MemoryEvent], *, scope: EventScope | None = None,
                   document_revisions: Mapping[str, str] | None = None) -> SemanticProjection:
    """Project events without inventing authority or terminal outcomes."""
    ordered = sorted(events, key=lambda event: event.store_sequence or 0)
    if not ordered and scope is None:
        raise ValueError("an explicit scope is required to project empty evidence")
    entries: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []
    if not ordered:
        if scope is None:
            raise ValueError("an explicit scope is required to project empty evidence")
        gaps.append({
            "kind": "semantic_gap",
            "status": "unknown",
            "reason": "no_evidence",
            "scope": scope.as_dict(),
            "rule_version": "2",
        })
    seen: set[str] = set()
    revisions: dict[str, str] = {}
    processing: list[dict[str, Any]] = []
    projection_scope = scope or (ordered[0].scope if ordered else None)
    for event in ordered:
        if event.scope != projection_scope:
            raise ValueError("semantic projection requires one exact source scope")
        if event.event_id in seen:
            continue
        seen.add(event.event_id)
        event_entries, event_gaps, outcome = _interpret_event(event, revisions)
        entries.extend(event_entries)
        gaps.extend(event_gaps)
        processing.append(_entry(event, "processing_outcome", {
            "outcome": outcome, "reasons": [gap["reason"] for gap in event_gaps],
        }, status=outcome))
    questions: dict[str, dict[str, Any]] = {}
    for entry in entries:
        if entry["kind"] == "question" and isinstance(entry.get("question_id"), str):
            questions[entry["question_id"]] = entry
        elif entry["kind"] == "answer" and entry.get("question_id") in questions:
            question = questions[entry["question_id"]]
            question["status"] = "answered"
            question["answer_event_ids"] = [entry["event_id"]]
    if document_revisions is not None:
        for entry in entries:
            referenced = entry.get("document_revisions", {})
            if isinstance(referenced, Mapping):
                stale = [name for name, digest in referenced.items()
                         if document_revisions.get(name) != digest]
                if stale:
                    entry["currentness"] = "stale"
                    entry["stale_documents"] = stale
    digest_input = [{"event_id": event.event_id, "cursor": event.store_sequence,
                     "payload_digest": event.payload_digest} for event in ordered]
    cursor = max((event.store_sequence or 0 for event in ordered), default=0)
    if projection_scope is None:
        raise ValueError("semantic projection requires a scope")
    return SemanticProjection(
        scope=projection_scope,
        cursor=cursor,
        entries=tuple(entries),
        gaps=tuple(gaps),
        input_digest=_digest(digest_input),
        processing=tuple(processing),
    )

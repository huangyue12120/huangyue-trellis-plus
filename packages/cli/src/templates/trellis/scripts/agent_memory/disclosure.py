"""Bounded, reviewed disclosure previews with no network transport."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Sequence

from .adapters import CodexTrellisAdapter
from .project_memory import human_review
from .store import EventScope, MemoryEvent, StoreError


MAX_FRAGMENT_CHARS = 8192
MAX_TOTAL_CHARS = 32768


class DisclosureError(StoreError):
    """A disclosure preview or authorization is invalid."""


def _canonical(value: Any) -> str:
    try:
        return json.dumps(
            value, sort_keys=True, ensure_ascii=False,
            separators=(",", ":"), allow_nan=False,
        )
    except (TypeError, ValueError) as error:
        raise DisclosureError("disclosure data must be finite JSON") from error


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DisclosureError(f"{name} must be a non-empty string")
    return value


def _strings(value: Any, name: str) -> list[str]:
    if not isinstance(value, (list, tuple)):
        raise DisclosureError(f"{name} must be an array")
    result = []
    for item in value:
        result.append(_text(item, name))
    return list(dict.fromkeys(result))


def _policy(value: Mapping[str, Any] | None) -> dict[str, Any]:
    if value is not None and not isinstance(value, Mapping):
        raise DisclosureError("disclosure policy must be an object")
    raw = dict(value) if isinstance(value, Mapping) else {}
    enabled = raw.get("enabled", False)
    if type(enabled) is not bool:
        raise DisclosureError("disclosure policy enabled must be boolean")
    destinations = _strings(raw.get("destinations", []), "policy.destinations")
    purposes = _strings(raw.get("purposes", []), "policy.purposes")
    ttl = raw.get("authorization_ttl_seconds", 300)
    if type(ttl) is not int or ttl < 1:
        raise DisclosureError("authorization_ttl_seconds must be a positive integer")
    return {
        "enabled": enabled,
        "destinations": destinations,
        "purposes": purposes,
        "authorization_ttl_seconds": ttl,
    }


def _pointer(value: Any, pointer: str) -> Any:
    if not isinstance(pointer, str):
        raise DisclosureError("fragment pointer must be a JSON pointer string")
    if pointer == "":
        return value
    if not pointer.startswith("/"):
        raise DisclosureError("fragment pointer must start with '/' or be empty")
    current = value
    for token in pointer[1:].split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        if isinstance(current, Mapping):
            if token not in current:
                raise DisclosureError(f"fragment pointer does not exist: {pointer}")
            current = current[token]
        elif isinstance(current, (list, tuple)):
            if token == "-" or not token.isdigit():
                raise DisclosureError(f"fragment pointer does not address an array item: {pointer}")
            index = int(token)
            if index >= len(current):
                raise DisclosureError(f"fragment pointer does not exist: {pointer}")
            current = current[index]
        else:
            raise DisclosureError(f"fragment pointer does not exist: {pointer}")
    return current


def _fragment_text(value: Any) -> str:
    return value if isinstance(value, str) else _canonical(value)


def _range(fragment: Mapping[str, Any], text: str) -> tuple[int, int]:
    start = fragment.get("start")
    end = fragment.get("end")
    if type(start) is not int or type(end) is not int:
        raise DisclosureError("fragment start and end must be integers")
    if start < 0 or end <= start or end > len(text):
        raise DisclosureError("fragment range is outside the selected value")
    if end - start > MAX_FRAGMENT_CHARS:
        raise DisclosureError("each disclosure fragment is limited to 8192 characters")
    return start, end


class DisclosureBoundary:
    """Persist exact local previews and attributable authorizations only."""

    def __init__(self, adapter: CodexTrellisAdapter,
                 *, policy: Mapping[str, Any] | None = None) -> None:
        self.adapter = adapter
        self.store = adapter.store
        self.scope = adapter.scope
        self.policy = _policy(policy)

    def _events(self) -> dict[str, MemoryEvent]:
        return {event.event_id: event for event in self.store.read_events(include_deleted=True)}

    def _retry(self, operation: str, request: Mapping[str, Any],
               key: str) -> dict[str, Any] | None:
        _text(key, "idempotency_key")
        for event in self.store.read_events(self.scope, include_deleted=True):
            if event.idempotency_key != key:
                continue
            if event.kind != "disclosure" or event.payload.get("operation") != operation:
                raise DisclosureError("idempotency key belongs to a different operation")
            if event.payload.get("purged") is True:
                raise DisclosureError("idempotency key belongs to a purged disclosure")
            if _canonical(event.payload.get("request")) != _canonical(request):
                raise DisclosureError("idempotency key belongs to a different request")
            return self._result(event)
        return None

    @staticmethod
    def _result(event: MemoryEvent) -> dict[str, Any]:
        payload = event.payload
        value = payload.get("data", {})
        if not isinstance(value, Mapping):
            value = {}
        result = json.loads(_canonical(value))
        if payload.get("operation") == "preview":
            result["preview_id"] = event.event_id
        result.update(event_id=event.event_id, operation=payload.get("operation"), status="recorded")
        return result

    def _append(self, operation: str, request: Mapping[str, Any],
                data: Mapping[str, Any], dependencies: Sequence[str],
                key: str) -> dict[str, Any]:
        event = self.adapter.capture(
            source="manual", kind="disclosure", idempotency_key=key,
            payload={
                "schema_version": 1, "operation": operation,
                "request": dict(request), "data": dict(data),
                "source_event_ids": sorted(set(dependencies)),
                "depends_on_event_ids": sorted(set(dependencies)),
            },
        )
        return self._result(event)

    def _source_fragments(self, fragments: Any) -> tuple[list[dict[str, Any]], list[str]]:
        if not isinstance(fragments, (list, tuple)) or not fragments:
            raise DisclosureError("fragments must be a non-empty array")
        events = self._events()
        selected: list[dict[str, Any]] = []
        source_ids: list[str] = []
        total = 0
        for raw in fragments:
            if not isinstance(raw, Mapping):
                raise DisclosureError("fragment selectors must be objects")
            event_id = _text(raw.get("event_id"), "fragment event_id")
            event = events.get(event_id)
            if event is None or event.payload.get("purged") is True:
                raise DisclosureError(f"fragment source is unavailable: {event_id}")
            if event.scope != self.scope:
                raise DisclosureError("fragment source scope does not match the current scope")
            pointer = raw.get("pointer", "")
            value = _pointer(event.payload, pointer)
            text = _fragment_text(value)
            start, end = _range(raw, text)
            selected_text = text[start:end]
            total += len(selected_text)
            if total > MAX_TOTAL_CHARS:
                raise DisclosureError("disclosure preview is limited to 32768 characters")
            record = {
                "event_id": event_id, "pointer": pointer,
                "start": start, "end": end, "text": selected_text,
                "digest": _digest(selected_text),
            }
            selected.append(record)
            source_ids.append(event_id)
        return selected, list(dict.fromkeys(source_ids))

    @staticmethod
    def _preview_digest(purpose: str, destination: str, scope: EventScope,
                        fragments: Sequence[Mapping[str, Any]]) -> str:
        return _digest({
            "purpose": purpose, "destination": destination,
            "scope": scope.as_dict(), "fragments": list(fragments),
        })

    def preview(self, data: Mapping[str, Any], *, idempotency_key: str) -> dict[str, Any]:
        if not isinstance(data, Mapping):
            raise DisclosureError("disclosure preview must be an object")
        request = json.loads(_canonical(data))
        purpose = _text(request.get("purpose"), "purpose")
        destination = _text(request.get("destination"), "destination")
        with self.store.transaction():
            duplicate = self._retry("preview", request, idempotency_key)
            if duplicate is not None:
                return duplicate
            fragments, source_ids = self._source_fragments(request.get("fragments"))
            digest = self._preview_digest(purpose, destination, self.scope, fragments)
            preview = {
                "digest": digest, "purpose": purpose, "destination": destination,
                "scope": self.scope.as_dict(), "fragments": fragments,
                "source_event_ids": source_ids,
            }
            return self._append("preview", request, preview, source_ids, idempotency_key)

    def _preview(self, preview_id: Any, digest: Any,
                 purpose: Any, destination: Any) -> tuple[MemoryEvent, dict[str, Any]]:
        event_id = _text(preview_id, "preview_id")
        expected_digest = _text(digest, "digest")
        expected_purpose = _text(purpose, "purpose")
        expected_destination = _text(destination, "destination")
        event = self._events().get(event_id)
        if (event is None or event.scope != self.scope or event.kind != "disclosure"
                or event.payload.get("operation") != "preview"
                or event.payload.get("purged") is True):
            raise DisclosureError("preview is missing, purged, or outside the current scope")
        data = event.payload.get("data")
        if not isinstance(data, Mapping):
            raise DisclosureError("preview data is missing")
        if any(data.get(name) != expected for name, expected in (
            ("digest", expected_digest), ("purpose", expected_purpose),
            ("destination", expected_destination),
        )):
            raise DisclosureError("authorization must bind the exact current preview")
        if data.get("scope") != self.scope.as_dict():
            raise DisclosureError("preview scope does not match the current scope")
        fragments = data.get("fragments")
        if not isinstance(fragments, (list, tuple)):
            raise DisclosureError("preview fragments are invalid")
        current, source_ids = self._source_fragments(fragments)
        current_digest = self._preview_digest(expected_purpose, expected_destination, self.scope, current)
        if current_digest != expected_digest or current != list(fragments):
            raise DisclosureError("preview source fragments changed or became unavailable")
        if sorted(set(data.get("source_event_ids", ()))) != sorted(source_ids):
            raise DisclosureError("preview source references are invalid")
        return event, dict(data)

    def _expiry(self, preview: MemoryEvent) -> str:
        try:
            captured = datetime.fromisoformat(preview.captured_at.replace("Z", "+00:00"))
        except ValueError as error:
            raise DisclosureError("preview has an invalid capture timestamp") from error
        expires = captured + timedelta(seconds=self.policy["authorization_ttl_seconds"])
        if datetime.now(timezone.utc) >= expires:
            raise DisclosureError("disclosure authorization has expired")
        return expires.isoformat()

    def authorize(self, data: Mapping[str, Any], *, idempotency_key: str) -> dict[str, Any]:
        if not isinstance(data, Mapping):
            raise DisclosureError("disclosure authorization must be an object")
        request = json.loads(_canonical(data))
        with self.store.transaction():
            duplicate = self._retry("authorize", request, idempotency_key)
            if duplicate is not None:
                return duplicate
            if not self.policy["enabled"]:
                raise DisclosureError("disclosure policy is disabled; no authorization is possible")
            purpose = _text(request.get("purpose"), "purpose")
            destination = _text(request.get("destination"), "destination")
            if purpose not in self.policy["purposes"]:
                raise DisclosureError("disclosure purpose is not allowed by policy")
            if destination not in self.policy["destinations"]:
                raise DisclosureError("disclosure destination is not allowed by policy")
            preview, preview_data = self._preview(
                request.get("preview_id"), request.get("digest"), purpose, destination,
            )
            events = self._events()
            expected = {
                "action": "authorize",
                "preview_id": preview.event_id,
                "digest": preview_data["digest"],
                "purpose": purpose,
                "destination": destination,
                "scope": self.scope.as_dict(),
            }
            proof = human_review(
                events, request.get("human_event_id"), namespace="disclosure_review",
                expected=expected, scope=self.scope, after_cursor=preview.store_sequence or 0,
            )
            recorded = {
                "preview_id": preview.event_id, "digest": preview_data["digest"],
                "purpose": purpose, "destination": destination,
                "scope": self.scope.as_dict(), "expires_at": self._expiry(preview),
                "reviewer": proof["reviewer"], "human_event_id": proof["human_event_id"],
                "source_event_ids": list(preview_data["source_event_ids"]),
            }
            dependencies = list(preview_data["source_event_ids"])
            dependencies.extend((preview.event_id, proof["human_event_id"]))
            return self._append("authorize", request, recorded, dependencies, idempotency_key)

    def _authorization_status(self, event: MemoryEvent,
                              previews: Mapping[str, MemoryEvent]) -> dict[str, Any]:
        data = event.payload.get("data")
        if not isinstance(data, Mapping):
            return {"event_id": event.event_id, "valid": False, "gaps": ["authorization_data_missing"]}
        gaps: list[str] = []
        preview_id = data.get("preview_id")
        preview = previews.get(preview_id) if isinstance(preview_id, str) else None
        if preview is None:
            gaps.append("preview_unavailable")
        else:
            try:
                self._preview(preview.event_id, data.get("digest"),
                              data.get("purpose"), data.get("destination"))
            except DisclosureError as error:
                gaps.append(str(error))
            try:
                expires = datetime.fromisoformat(str(data.get("expires_at")).replace("Z", "+00:00"))
                if datetime.now(timezone.utc) >= expires:
                    gaps.append("authorization_expired")
            except ValueError:
                gaps.append("authorization_expiry_invalid")
        if not self.policy["enabled"]:
            gaps.append("policy_disabled")
        if data.get("purpose") not in self.policy["purposes"]:
            gaps.append("purpose_not_allowed")
        if data.get("destination") not in self.policy["destinations"]:
            gaps.append("destination_not_allowed")
        return {
            "event_id": event.event_id, "preview_id": preview_id,
            "purpose": data.get("purpose"), "destination": data.get("destination"),
            "digest": data.get("digest"), "valid": not gaps,
            "gaps": list(dict.fromkeys(gaps)),
        }

    def audit(self) -> dict[str, Any]:
        with self.store.transaction():
            events = self._events()
            previews = {
                event.event_id: event for event in events.values()
                if event.scope == self.scope and event.kind == "disclosure"
                and event.payload.get("operation") == "preview"
                and event.payload.get("purged") is not True
            }
            authorizations = [
                self._authorization_status(event, previews)
                for event in events.values()
                if event.scope == self.scope and event.kind == "disclosure"
                and event.payload.get("operation") == "authorize"
                and event.payload.get("purged") is not True
            ]
            return {
                "scope": self.scope.as_dict(), "local_only": True,
                "policy": dict(self.policy), "network_sends": 0,
                "previews": [
                    self._result(event) for event in previews.values()
                ],
                "authorizations": authorizations,
                "active": [item for item in authorizations if item["valid"]],
                "gaps": sorted({
                    gap for item in authorizations for gap in item["gaps"]
                }),
                "authority": "preview and authorization are local evidence; no transport is configured",
            }

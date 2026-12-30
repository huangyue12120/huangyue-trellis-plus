"""Deterministic status model and notice deduplication fixture."""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_memory.runtime_notices import (
    MAX_NOTICE_CHARS,
    NoticeStatus,
    format_notice,
    observe_notice,
    safe_agent_label,
)


def run() -> None:
    assert safe_agent_label(None) == "unknown"
    assert safe_agent_label("child/with private prompt") != "child/with private prompt"
    assert "/" not in safe_agent_label("child/with private prompt")
    assert len(safe_agent_label("a" * 200)) <= 40

    statuses = (
        NoticeStatus("host-agent", origin="host", mcp="discovered", backend="fake", binding="confirmed"),
        NoticeStatus("herdr-agent", origin="herdr", mcp="operation-observed", backend="native-experimental", binding="confirmed"),
        NoticeStatus("unknown-agent", origin="unknown", mcp="configured-unverified", backend="unavailable", binding="stale"),
        NoticeStatus("off-agent", origin="host", mcp="disabled", backend="disabled", binding="missing"),
        NoticeStatus("unbound-agent", origin="unknown", mcp="unbound", backend="not-configured", binding="missing"),
        NoticeStatus("failed-agent", origin="herdr", mcp="failed", backend="unavailable", binding="conflict"),
        NoticeStatus("core-agent", origin="host", mcp="operation-observed", backend="herdr-core", binding="confirmed"),
    )
    for status in statuses:
        notice = format_notice(status)
        assert notice.startswith("[Herdr MCP] agent=")
        assert len(notice) <= MAX_NOTICE_CHARS
        assert f"origin={status.origin}" in notice
        assert f"mcp={status.mcp}" in notice
        assert f"backend={status.backend}" in notice
        assert f"binding={status.binding}" in notice
    assert "task.py start <task-dir> --bind-only" in format_notice(statuses[4])
    assert "next=ready" in format_notice(statuses[-1])

    with TemporaryDirectory(prefix="agent-memory-runtime-notices-") as directory:
        root = Path(directory)
        base = dict(
            project_id="project", worktree_id="worktree", session_id="session",
            run_id="run", event_id="startup-1",
        )
        host = statuses[0]
        first = observe_notice(root, host, **base)
        assert first.emitted is True
        assert first.reason == "startup"
        assert first.dedupe_quality == "strong"
        assert first.persisted is True
        assert (root / ".trellis/.runtime/herdr-mcp-notices.json").is_file()

        duplicate = observe_notice(root, host, **base)
        assert duplicate.emitted is False
        assert duplicate.reason == "duplicate"
        assert duplicate.persisted is True

        changed = observe_notice(
            root,
            NoticeStatus("host-agent", origin="host", mcp="failed", backend="fake", binding="confirmed"),
            **base,
        )
        assert changed.emitted is True
        assert changed.reason == "state-changed"

        other_agent = observe_notice(
            root,
            NoticeStatus("different-agent", origin="host", mcp="discovered", backend="fake", binding="confirmed"),
            **base,
        )
        assert other_agent.emitted is True
        assert other_agent.reason == "startup"

        other_occurrence = observe_notice(root, host, **dict(base, event_id="startup-2"))
        assert other_occurrence.emitted is True
        assert other_occurrence.reason == "startup"

        turn_fallback = observe_notice(
            root, host, **dict(base, event_id=None, turn_id="turn-1"),
        )
        assert turn_fallback.emitted is True
        assert turn_fallback.dedupe_quality == "strong"

        unknown_origin = observe_notice(
            root,
            NoticeStatus("unattributed", origin="unknown", mcp="discovered", backend="fake", binding="confirmed"),
            **dict(base, event_id="unknown-origin"),
        )
        assert "origin=unknown" in unknown_origin.notice

        insufficient = observe_notice(
            root, host, project_id="project", worktree_id="worktree", session_id="session", run_id="run",
        )
        assert insufficient.emitted is True
        assert insufficient.dedupe_quality == "insufficient"
        assert insufficient.persisted is False

        state = json.loads((root / ".trellis/.runtime/herdr-mcp-notices.json").read_text(encoding="utf-8"))
        assert state["schema_version"] == 1
        assert all("prompt" not in key.lower() for key in state["entries"])
        assert all("project" not in key.lower() for key in state["entries"])
        assert len(state["entries"]) == 5


if __name__ == "__main__":
    run()

"""Explicit manual CLI commands for project memory and local governance."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Callable


_PROJECT_WRITES = {
    "project-create": "create_candidate",
    "project-review": "review",
    "project-lifecycle": "set_note_status",
    "project-conflict": "mark_conflict",
    "project-resolve-conflict": "resolve_conflict",
    "disclosure-preview": "disclosure_preview",
    "disclosure-authorize": "authorize_disclosure",
}
_PROJECT_READS = {"project-retrieve", "project-render", "project-status", "disclosure-audit"}
_GOVERNANCE = {"purge-preview", "purge-execute", "purge-restore", "retention"}
PROJECT_COMMANDS = frozenset(_PROJECT_WRITES.keys() | _PROJECT_READS | _GOVERNANCE)


def register_project_commands(commands: argparse._SubParsersAction[Any]) -> None:
    for name in sorted(PROJECT_COMMANDS):
        command = commands.add_parser(name)
        if name not in {"retention", "disclosure-audit"}:
            command.add_argument("--input", default="-")
        if name not in _GOVERNANCE:
            command.add_argument("--worktree-root")
        if name.startswith("disclosure-"):
            command.add_argument("--policy", help="separate local disclosure policy JSON file")
        if name in _PROJECT_WRITES:
            command.add_argument("--key", required=True)


def run_project_command(args: argparse.Namespace, adapter: Any,
                        document: Callable[[str], dict[str, Any]]) -> dict[str, Any]:
    name = args.command
    fields = document(args.input) if hasattr(args, "input") else {}
    if name in _GOVERNANCE:
        return _run_governance(name, fields, adapter.store)
    from .project_memory import ProjectMemory, ProjectMemoryError

    policy = document(args.policy) if getattr(args, "policy", None) else None
    service = ProjectMemory(adapter, worktree_root=args.worktree_root, disclosure_policy=policy)
    if name in _PROJECT_WRITES:
        method: Callable[..., dict[str, Any]] = getattr(service, _PROJECT_WRITES[name])
        return method(fields, idempotency_key=args.key)
    if name == "project-retrieve":
        return service.retrieve(topic=fields.get("topic"), conditions=fields.get("conditions"))
    if name == "project-render":
        candidate_id = fields.get("candidate_id")
        if not isinstance(candidate_id, str) or not candidate_id.strip():
            raise ProjectMemoryError("project-render requires a candidate_id")
        return {"markdown": service.render_candidate(candidate_id)}
    if name == "project-status":
        candidate_id = fields.get("candidate_id")
        if not isinstance(candidate_id, str) or not candidate_id.strip():
            raise ProjectMemoryError("project-status requires a candidate_id")
        return service.get(candidate_id)
    return service.disclosure_audit()


def _run_governance(name: str, data: dict[str, Any], store: Any) -> dict[str, Any]:
    from .governance import execute_purge, purge_preview, restore_managed_backup, retention_inventory
    from .store import StoreError

    if name == "retention":
        return retention_inventory(store)
    if name == "purge-preview":
        return purge_preview(store, event_ids=data.get("event_ids"), retention_days=data.get("retention_days"))
    if name == "purge-execute":
        plan = data.get("plan")
        if not isinstance(plan, dict):
            raise StoreError("purge-execute requires the exact preview as a plan object")
        confirm_token = data.get("confirm_token")
        if not isinstance(confirm_token, str) or not confirm_token.strip():
            raise StoreError("purge-execute requires a confirmation token")
        return execute_purge(store, plan, confirm_token=confirm_token)
    backup = data.get("backup")
    if not isinstance(backup, str) or not backup.strip():
        raise StoreError("purge-restore requires a managed backup path")
    restore_managed_backup(store, store.root / Path(backup))
    return {"status": "restored"}

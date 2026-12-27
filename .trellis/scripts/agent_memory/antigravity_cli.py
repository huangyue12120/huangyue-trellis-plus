"""Opt-in explicit Antigravity memory commands; never installs native Hooks."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .antigravity import (
    ANTIGRAVITY_CONFIG, ANTIGRAVITY_GAPS, ANTIGRAVITY_L3, AntigravityAdapter,
    antigravity_manifest, explicit_root, local_path, recovery_budget, required_text,
    validate_binding, validate_store,
)
from .install import _replace
from .runtime import read_document
from .store import EventScope, MemoryStore, StoreError


def _save(root: Path, config: dict[str, Any]) -> str | None:
    return _replace(local_path(root, ANTIGRAVITY_CONFIG), json.dumps(config, ensure_ascii=True, indent=2) + "\n")


def load(root: Path) -> dict[str, Any]:
    explicit_root(root)
    config = read_document(local_path(root, ANTIGRAVITY_CONFIG))
    if (
        type(config.get("schema_version")) is not int or config["schema_version"] != 1
        or config.get("adapter_id") != "antigravity-cli-trellis"
        or config.get("adapter_version") != "1" or config.get("mode") != "explicit"
        or config.get("worktree_root") != str(root)
    ):
        raise StoreError("unsupported or relocated Antigravity configuration")
    for field in ("project_id", "worktree_id", "store"):
        required_text(config.get(field), f"Antigravity config {field}")
    if type(config.get("enabled")) is not bool:
        raise StoreError("Antigravity enabled must be boolean")
    recovery_budget(config.get("max_chars"))
    if not isinstance(config.get("sessions"), dict):
        raise StoreError("Antigravity sessions must map exact IDs to bindings")
    store = validate_store(root, config["store"])
    if str(store) != config["store"]:
        raise StoreError("Antigravity configured store must be an absolute path")
    return config


def install(root: Path, project_id: str, worktree_id: str, store: str | None = None) -> dict[str, Any]:
    explicit_root(root)
    required_text(project_id, "project_id")
    required_text(worktree_id, "worktree_id")
    if not local_path(root, ".trellis/scripts/agent_memory/antigravity_cli.py").is_file():
        raise StoreError("Antigravity install requires the bundled Trellis runtime")
    config_path = local_path(root, ANTIGRAVITY_CONFIG)
    existing_config = load(root) if config_path.exists() else None
    store_path = validate_store(
        root, store if store is not None else (existing_config["store"] if existing_config is not None else ".agent-memory"),
    )
    config = existing_config if existing_config is not None else {
        "schema_version": 1, "adapter_id": "antigravity-cli-trellis", "adapter_version": "1",
        "mode": "explicit", "worktree_root": str(root), "project_id": project_id,
        "worktree_id": worktree_id, "store": str(store_path),
        "enabled": True, "max_chars": 6000, "sessions": {},
    }
    if config["project_id"] != project_id or config["worktree_id"] != worktree_id:
        raise StoreError("Antigravity existing project/worktree identity differs")
    if store is not None and config["store"] != str(store_path):
        raise StoreError("Antigravity existing store differs; explicit migration is required")
    backup = _save(root, config)
    return {
        "status": "explicit_configured_not_host_verified", "mode": "explicit",
        "backups": [backup] if backup else [], "l3": {field: "not_verified" for field in ANTIGRAVITY_L3},
        "gaps": list(ANTIGRAVITY_GAPS),
    }


def bind(root: Path, session_id: str, scope: EventScope, task_path: str,
         source_scope: EventScope | None = None) -> dict[str, Any]:
    config = load(root)
    value: dict[str, Any] = {
        "binding_revision": 1, "scope": scope.as_dict(), "task_path": task_path,
    }
    if source_scope is not None:
        value["source_scope"] = source_scope.as_dict()
    existing = config["sessions"].get(session_id)
    if session_id in config["sessions"]:
        validate_binding(root, config, session_id)
        if any(existing.get(field) != value.get(field) for field in value) or (
            "source_scope" in existing and "source_scope" not in value
        ):
            raise StoreError("Antigravity existing session binding conflicts; use a new explicit session")
        return {"status": "bound", "scope": scope.as_dict(), "backup": None}
    config["sessions"][session_id] = value
    validate_binding(root, config, session_id)
    return {"status": "bound", "scope": scope.as_dict(), "backup": _save(root, config)}


def doctor(root: Path, session_id: str | None = None) -> dict[str, Any]:
    config = load(root)
    scope = None
    if session_id is not None:
        scope, _, _ = validate_binding(root, config, session_id)
    return {
        "status": "explicit_configured_not_host_verified", "enabled": config["enabled"],
        "scope": scope.as_dict() if scope is not None else None,
        "manifest": antigravity_manifest().to_record(), "registered_events": [],
        "l3": {field: "not_verified" for field in ANTIGRAVITY_L3},
        "gaps": list(ANTIGRAVITY_GAPS),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("install", "bind", "doctor", "manifest", "checkpoint", "resume"))
    parser.add_argument("--worktree-root", required=True)
    for name in ("project-id", "worktree-id", "store", "session-id", "scope", "source-scope", "task-path"):
        parser.add_argument("--" + name)
    arguments = parser.parse_args(argv)
    allowed = {
        "install": ("project_id", "worktree_id", "store"),
        "bind": ("session_id", "scope", "source_scope", "task_path"),
        "doctor": ("session_id",), "manifest": (),
        "checkpoint": ("session_id",), "resume": ("session_id",),
    }
    unsupported = [
        name for name in ("project_id", "worktree_id", "store", "session_id", "scope", "source_scope", "task_path")
        if name not in allowed[arguments.command] and getattr(arguments, name) is not None
    ]
    if unsupported:
        parser.error(f"{arguments.command} does not accept " + ", ".join("--" + name.replace("_", "-") for name in unsupported))
    try:
        root = explicit_root(arguments.worktree_root)
        if arguments.command == "manifest":
            result = antigravity_manifest().to_record()
        elif arguments.command == "install":
            result = install(root, arguments.project_id, arguments.worktree_id, arguments.store)
        elif arguments.command == "bind":
            scope = EventScope.from_mapping(json.loads(required_text(arguments.scope, "scope")))
            source = EventScope.from_mapping(json.loads(arguments.source_scope)) if arguments.source_scope is not None else None
            result = bind(root, required_text(arguments.session_id, "session_id"), scope,
                          required_text(arguments.task_path, "task_path"), source)
        elif arguments.command == "doctor":
            result = doctor(root, arguments.session_id)
        else:
            config = load(root)
            if not config["enabled"]:
                raise StoreError("Antigravity explicit adapter is disabled")
            scope, _, source = validate_binding(root, config, required_text(arguments.session_id, "session_id"))
            adapter = AntigravityAdapter(MemoryStore(config["store"]), scope, root)
            result = adapter.checkpoint() if arguments.command == "checkpoint" else adapter.resume(source, config["max_chars"])
        print(json.dumps(result, ensure_ascii=True, sort_keys=True))
        return 0
    except (OSError, ValueError, TypeError, KeyError, StoreError) as error:
        print(f"agent-memory-antigravity: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

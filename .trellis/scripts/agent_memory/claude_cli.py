"""Opt-in local Claude adapter installation and explicit recovery commands."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
from pathlib import Path
from typing import Any

from .claude import CLAUDE_EVENTS, CLAUDE_L3, ClaudeAdapter, _text, claude_manifest, local_path, validate_binding
from .governance import collection_policy
from .install import _replace
from .runtime import read_document
from .store import EventScope, MemoryStore, StoreError


def _save(path: Path, document: dict[str, Any]) -> str | None:
    return _replace(path, json.dumps(document, ensure_ascii=True, indent=2) + "\n")


def load(root: Path) -> dict[str, Any]:
    config = read_document(local_path(root, ".claude/agent-memory.json"))
    if (config.get("schema_version") != 1 or config.get("adapter_id") != "claude-trellis"
            or config.get("adapter_version") != "1" or config.get("worktree_root") != str(root)):
        raise StoreError("unsupported or relocated Claude configuration")
    for field in ("project_id", "worktree_id", "store"):
        _text(config.get(field), f"Claude config {field}")
    if type(config.get("enabled")) is not bool:
        raise StoreError("Claude enabled must be boolean")
    if type(config.get("max_chars")) is not int or config["max_chars"] < 256:
        raise StoreError("Claude max_chars must be an integer of at least 256")
    if not isinstance(config.get("sessions"), dict):
        raise StoreError("Claude sessions must map exact IDs to bindings")
    collection_policy(config.get("collection"))
    return config


def install(root: Path, project_id: str, worktree_id: str, store: str | None = None) -> dict[str, Any]:
    if os.name != "posix":
        raise StoreError("experimental Claude installer currently supports POSIX only")
    _text(project_id, "project_id")
    _text(worktree_id, "worktree_id")
    if not local_path(root, ".trellis/scripts/agent_memory/claude_cli.py").is_file():
        raise StoreError("Claude install requires the bundled Trellis runtime")
    config_path = local_path(root, ".claude/agent-memory.json")
    settings_path = local_path(root, ".claude/settings.json")
    wrapper_path = local_path(root, ".claude/hooks/agent-memory-claude.py")
    config = load(root) if config_path.exists() else {
        "schema_version": 1, "adapter_id": "claude-trellis", "adapter_version": "1",
        "worktree_root": str(root), "project_id": project_id, "worktree_id": worktree_id,
        "enabled": True, "max_chars": 6000, "sessions": {},
        "store": str((root / (store or ".agent-memory")).resolve()),
        "collection": {"raw": "metadata_only"},
    }
    if config["project_id"] != project_id or config["worktree_id"] != worktree_id:
        raise StoreError("Claude existing project/worktree identity differs")
    if store is not None and config["store"] != str((root / store).resolve()):
        raise StoreError("Claude existing store differs; explicit migration is required")
    document = read_document(settings_path) if settings_path.exists() else {}
    hooks = document.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise StoreError("Claude settings hooks must be an object")
    command = shlex.join([str(Path(sys.executable).resolve()), "-X", "utf8", str(wrapper_path)])
    old_command = config.get("installed_command")
    for name in CLAUDE_EVENTS:
        groups = hooks.setdefault(name, [])
        if not isinstance(groups, list):
            raise StoreError(f"Claude hook groups must be an array: {name}")
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                raise StoreError(f"Claude hook group is invalid: {name}")
            if any(not isinstance(handler, dict) for handler in group["hooks"]):
                raise StoreError(f"Claude hook handler is invalid: {name}")
            group["hooks"] = [
                handler for handler in group["hooks"]
                if old_command is None or handler.get("command") != old_command
            ]
        groups[:] = [group for group in groups if group["hooks"]]
        group: dict[str, Any] = {"hooks": [{"type": "command", "command": command, "timeout": 15}]}
        if name == "SessionStart":
            group["matcher"] = "startup|resume|clear|compact"
        hooks[name].append(group)
    wrapper = (
        '"""Explicitly installed experimental Claude memory hook."""\n'
        "import sys\n"
        f"sys.path.insert(0, {str(root / '.trellis/scripts')!r})\n"
        "from agent_memory.claude_cli import main\n"
        f"raise SystemExit(main(['hook', '--worktree-root', {str(root)!r}]))\n"
    )
    config["installed_command"] = command
    backups = []
    for path, content in (
        (config_path, json.dumps(config, ensure_ascii=True, indent=2) + "\n"),
        (wrapper_path, wrapper),
        (settings_path, json.dumps(document, ensure_ascii=True, indent=2) + "\n"),
    ):
        backup = _replace(path, content)
        if backup:
            backups.append(backup)
    return {"status": "configured_not_host_verified", "backups": backups,
            "l3": {field: "not_verified" for field in CLAUDE_L3},
            "next": "Bind each session explicitly; review project hooks/trust and restart Claude yourself."}


def bind(root: Path, session_id: str, scope: EventScope, task_path: str,
         source_scope: EventScope | None = None) -> dict[str, Any]:
    config = load(root)
    value = {"scope": scope.as_dict(), "task_path": task_path}
    if source_scope is not None:
        value["source_scope"] = source_scope.as_dict()
    existing = config["sessions"].get(session_id)
    if existing is not None and existing != value:
        raise StoreError("Claude existing session binding conflicts; use a new explicit session")
    config["sessions"][session_id] = value
    validate_binding(root, config, session_id)
    backup = _save(local_path(root, ".claude/agent-memory.json"), config)
    return {"status": "bound", "scope": scope.as_dict(), "backup": backup}


def doctor(root: Path, session_id: str | None) -> dict[str, Any]:
    config = load(root)
    settings = read_document(local_path(root, ".claude/settings.json"))
    hooks = settings.get("hooks", {})
    if not isinstance(hooks, dict):
        raise StoreError("Claude settings hooks must be an object")
    registered = []
    for name in CLAUDE_EVENTS:
        groups = hooks.get(name, [])
        if isinstance(groups, list) and any(
            handler.get("command") == config.get("installed_command")
            for group in groups if isinstance(group, dict)
            for handler in group.get("hooks", []) if isinstance(handler, dict)
        ):
            registered.append(name)
    scope = None
    if session_id is not None:
        scope, _, _ = validate_binding(root, config, session_id)
    return {
        "status": "configured_not_host_verified", "enabled": config["enabled"],
        "registered_events": registered, "scope": scope.as_dict() if scope else None,
        "manifest": claude_manifest().to_record(),
        "l3": {field: "not_verified" for field in CLAUDE_L3},
        "gaps": ["configuration_is_not_host_admission", "missing_events_not_reconstructed"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("install", "bind", "doctor", "hook", "capture", "checkpoint", "resume", "manifest"))
    parser.add_argument("--worktree-root", required=True)
    parser.add_argument("--project-id")
    parser.add_argument("--worktree-id")
    parser.add_argument("--store")
    parser.add_argument("--session-id")
    parser.add_argument("--scope")
    parser.add_argument("--source-scope")
    parser.add_argument("--task-path")
    parser.add_argument("--input", default="-")
    arguments = parser.parse_args(argv)
    try:
        root = Path(arguments.worktree_root).resolve()
        if arguments.command == "manifest":
            result = claude_manifest().to_record()
        elif arguments.command == "install":
            result = install(root, _text(arguments.project_id, "project_id"),
                             _text(arguments.worktree_id, "worktree_id"), arguments.store)
        elif arguments.command == "bind":
            scope = EventScope.from_mapping(json.loads(_text(arguments.scope, "scope")))
            source = EventScope.from_mapping(json.loads(arguments.source_scope)) if arguments.source_scope else None
            result = bind(root, _text(arguments.session_id, "session_id"), scope,
                          _text(arguments.task_path, "task_path"), source)
        elif arguments.command == "doctor":
            result = doctor(root, arguments.session_id)
        else:
            config = load(root)
            if arguments.command == "hook" and not config["enabled"]:
                return 0
            raw = None
            session_id = arguments.session_id
            if arguments.command in {"hook", "capture"}:
                raw = json.loads(sys.stdin.read() if arguments.input == "-" else arguments.input)
                if not isinstance(raw, dict):
                    raise StoreError("Claude hook input must be an object")
                if session_id is not None and session_id != raw.get("session_id"):
                    raise StoreError("Claude argv session conflicts with hook session")
                session_id = _text(raw.get("session_id"), "Claude session_id")
            scope, _, source = validate_binding(root, config, _text(session_id, "session_id"))
            adapter = ClaudeAdapter(MemoryStore(config["store"]), scope, root, config.get("collection"))
            if raw is not None:
                receipt = adapter.capture(raw)
                if arguments.command == "capture":
                    result = receipt.to_record()
                else:
                    if raw["hook_event_name"] not in {"Stop", "SessionEnd"}:
                        adapter.checkpoint()
                    result = adapter.output(raw, source, config["max_chars"])
            elif arguments.command == "checkpoint":
                result = adapter.checkpoint()
            else:
                result = {"additional_context": adapter.resume(source, config["max_chars"])}
        if result:
            print(json.dumps(result, ensure_ascii=True, sort_keys=True))
        return 0
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"agent-memory-claude: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

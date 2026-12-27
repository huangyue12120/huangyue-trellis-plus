"""Opt-in local Copilot CLI adapter installation and recovery commands."""

from __future__ import annotations

import argparse
import json
import shlex
import sys
import time
from pathlib import Path
from typing import Any

from .copilot import (
    COPILOT_L3,
    COPILOT_CONFIG,
    COPILOT_HOOKS,
    COPILOT_WRAPPER,
    CopilotAdapter,
    _event_name,
    _text,
    copilot_manifest,
    local_path,
    validate_binding,
)
from .governance import collection_policy
from .install import _replace
from .runtime import read_document
from .store import EventScope, MemoryStore, StoreError


DEFAULT_END_TIMEOUT_MS = 1200
MIN_END_TIMEOUT_MS = 100
MAX_END_TIMEOUT_MS = 1500


def _save(path: Path, document: dict[str, Any]) -> str | None:
    return _replace(path, json.dumps(document, ensure_ascii=True, indent=2) + "\n")


def _command_matches(handler: Any, installed_command: str | None) -> bool:
    if not isinstance(handler, dict) or not installed_command:
        return False
    for field in ("bash", "powershell", "command", "exec"):
        if handler.get(field) == installed_command:
            return True
    args = handler.get("args")
    return isinstance(args, list) and installed_command in args


def _hook_document(root: Path, path: Path, installed_command: str | None) -> dict[str, Any]:
    document = read_document(path) if path.exists() else {"version": 1, "hooks": {}}
    if document.get("version", 1) != 1:
        raise StoreError("unsupported Copilot hooks schema")
    hooks = document.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise StoreError("Copilot hooks must be an object")
    for name, groups in hooks.items():
        if not isinstance(name, str) or not isinstance(groups, list):
            raise StoreError(f"Copilot hook registrations must be arrays: {name}")
        for handler in groups:
            if not isinstance(handler, dict):
                raise StoreError(f"Copilot hook group is invalid: {name}")
            if handler.get("type") not in {None, "command"}:
                raise StoreError(f"Copilot hook type is invalid: {name}")
            for field in ("bash", "powershell", "command", "exec"):
                if field in handler and not isinstance(handler[field], str):
                    raise StoreError(f"Copilot hook {field} must be a string: {name}")
            if "args" in handler and not isinstance(handler["args"], list):
                raise StoreError(f"Copilot hook args must be an array: {name}")
        hooks[name] = [
            handler for handler in groups
            if not _command_matches(handler, installed_command)
        ]
    return document


def load(root: Path) -> dict[str, Any]:
    config = read_document(local_path(root, COPILOT_CONFIG))
    if (
        config.get("schema_version") != 1
        or config.get("adapter_id") != "copilot-cli-trellis"
        or config.get("adapter_version") != "1"
        or config.get("worktree_root") != str(root)
    ):
        raise StoreError("unsupported or relocated Copilot configuration")
    for field in ("project_id", "worktree_id", "store"):
        _text(config.get(field), f"Copilot config {field}")
    if type(config.get("enabled")) is not bool:
        raise StoreError("Copilot enabled must be boolean")
    if type(config.get("max_chars")) is not int or config["max_chars"] < 256:
        raise StoreError("Copilot max_chars must be an integer of at least 256")
    timeout_ms = config.get("session_end_timeout_ms", DEFAULT_END_TIMEOUT_MS)
    if (
        type(timeout_ms) is not int
        or timeout_ms < MIN_END_TIMEOUT_MS
        or timeout_ms > MAX_END_TIMEOUT_MS
    ):
        raise StoreError(
            f"Copilot session_end_timeout_ms must be between {MIN_END_TIMEOUT_MS} and {MAX_END_TIMEOUT_MS}"
        )
    if not isinstance(config.get("sessions"), dict):
        raise StoreError("Copilot sessions must map exact IDs to bindings")
    collection_policy(config.get("collection"))
    return config


def install(
    root: Path,
    project_id: str,
    worktree_id: str,
    store: str | None = None,
) -> dict[str, Any]:
    _text(project_id, "project_id")
    _text(worktree_id, "worktree_id")
    if not local_path(root, ".trellis/scripts/agent_memory/copilot_cli.py").is_file():
        raise StoreError("Copilot install requires the bundled Trellis runtime")
    config_path = local_path(root, COPILOT_CONFIG)
    hooks_path = local_path(root, COPILOT_HOOKS)
    wrapper_path = local_path(root, COPILOT_WRAPPER)
    config = load(root) if config_path.exists() else {
        "schema_version": 1,
        "adapter_id": "copilot-cli-trellis",
        "adapter_version": "1",
        "worktree_root": str(root),
        "project_id": project_id,
        "worktree_id": worktree_id,
        "enabled": True,
        "max_chars": 6000,
        "session_end_timeout_ms": DEFAULT_END_TIMEOUT_MS,
        "sessions": {},
        "store": str((root / (store or ".agent-memory")).resolve()),
        "collection": {
            "raw": "metadata_only",
            "exclude_fields": [],
            "redact_values": [],
            "retention_days": None,
        },
    }
    if config["project_id"] != project_id or config["worktree_id"] != worktree_id:
        raise StoreError("Copilot existing project/worktree identity differs")
    if store is not None and config["store"] != str((root / store).resolve()):
        raise StoreError("Copilot existing store differs; explicit migration is required")
    document = _hook_document(root, hooks_path, config.get("installed_command"))
    command = shlex.join(
        [str(Path(sys.executable).resolve()), "-X", "utf8", str(wrapper_path)]
    )
    safe_events = (
        "sessionStart",
        "userPromptSubmitted",
        "userPromptTransformed",
        "postToolUse",
        "postToolUseFailure",
        "sessionEnd",
    )
    hooks = document["hooks"]
    for name in safe_events:
        handlers = hooks.setdefault(name, [])
        if not isinstance(handlers, list):
            raise StoreError(f"Copilot hook groups must be an array: {name}")
        hooks[name] = [
            handler
            for handler in handlers
            if not _command_matches(handler, config.get("installed_command"))
            and not _command_matches(handler, command)
        ]
        handler: dict[str, Any] = {
            "type": "command",
            "bash": command,
            "powershell": command,
            "timeoutSec": 1 if name == "sessionEnd" else 15,
        }
        hooks[name].append(handler)
    wrapper = (
        '"""Explicitly installed experimental Copilot CLI memory hook."""\n'
        "import sys\n"
        f"sys.path.insert(0, {str(root / '.trellis/scripts')!r})\n"
        "from agent_memory.copilot_cli import main\n"
        f"raise SystemExit(main(['hook', '--worktree-root', {str(root)!r}]))\n"
    )
    config["installed_command"] = command
    backups = []
    for path, content in (
        (config_path, json.dumps(config, ensure_ascii=True, indent=2) + "\n"),
        (wrapper_path, wrapper),
        (hooks_path, json.dumps(document, ensure_ascii=True, indent=2) + "\n"),
    ):
        backup = _replace(path, content)
        if backup:
            backups.append(backup)
    return {
        "status": "configured_not_host_verified",
        "backups": backups,
        "l3": {field: "not_verified" for field in COPILOT_L3},
        "next": (
            "Bind each session explicitly; review project hooks/trust and restart "
            "Copilot CLI yourself."
        ),
    }


def bind(
    root: Path,
    session_id: str,
    scope: EventScope,
    task_path: str,
    source_scope: EventScope | None = None,
) -> dict[str, Any]:
    config = load(root)
    value: dict[str, Any] = {"scope": scope.as_dict(), "task_path": task_path}
    if source_scope is not None:
        value["source_scope"] = source_scope.as_dict()
    existing = config["sessions"].get(session_id)
    if existing is not None and existing != value:
        raise StoreError("Copilot existing session binding conflicts; use a new explicit session")
    config["sessions"][session_id] = value
    validate_binding(root, config, session_id)
    backup = _save(local_path(root, COPILOT_CONFIG), config)
    return {"status": "bound", "scope": scope.as_dict(), "backup": backup}


def doctor(root: Path, session_id: str | None) -> dict[str, Any]:
    config = load(root)
    hooks_path = local_path(root, COPILOT_HOOKS)
    document = _hook_document(root, hooks_path, None)
    registered = []
    command = config.get("installed_command")
    for name, groups in document.get("hooks", {}).items():
        if isinstance(groups, list) and any(
            _command_matches(handler, command) for handler in groups
        ):
            registered.append(name)
    scope = None
    if session_id is not None:
        scope, _, _ = validate_binding(root, config, session_id)
    return {
        "status": "configured_not_host_verified",
        "enabled": config["enabled"],
        "registered_events": sorted(registered),
        "scope": scope.as_dict() if scope else None,
        "manifest": copilot_manifest().to_record(),
        "l3": {field: "not_verified" for field in COPILOT_L3},
        "gaps": [
            "configuration_is_not_host_admission",
            "missing_events_not_reconstructed",
        ],
    }


def _read_json_input(argument: str) -> Any:
    value = sys.stdin.read() if argument == "-" else argument
    return json.loads(value)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=(
            "install",
            "bind",
            "doctor",
            "hook",
            "capture",
            "checkpoint",
            "resume",
            "manifest",
        ),
    )
    parser.add_argument("--worktree-root", required=True)
    parser.add_argument("--project-id")
    parser.add_argument("--worktree-id")
    parser.add_argument("--store")
    parser.add_argument("--session-id")
    parser.add_argument("--scope")
    parser.add_argument("--source-scope")
    parser.add_argument("--task-path")
    parser.add_argument("--event-name")
    parser.add_argument("--input", default="-")
    arguments = parser.parse_args(argv)
    try:
        root = Path(arguments.worktree_root).resolve()
        if arguments.command == "manifest":
            result = copilot_manifest().to_record()
        elif arguments.command == "install":
            result = install(
                root,
                _text(arguments.project_id, "project_id"),
                _text(arguments.worktree_id, "worktree_id"),
                arguments.store,
            )
        elif arguments.command == "bind":
            scope = EventScope.from_mapping(json.loads(_text(arguments.scope, "scope")))
            source = (
                EventScope.from_mapping(json.loads(arguments.source_scope))
                if arguments.source_scope
                else None
            )
            result = bind(
                root,
                _text(arguments.session_id, "session_id"),
                scope,
                _text(arguments.task_path, "task_path"),
                source,
            )
        elif arguments.command == "doctor":
            result = doctor(root, arguments.session_id)
        else:
            config = load(root)
            if arguments.command == "hook" and not config["enabled"]:
                return 0
            raw: dict[str, Any] | None = None
            session_id = arguments.session_id
            if arguments.command in {"hook", "capture"}:
                value = _read_json_input(arguments.input)
                if not isinstance(value, dict):
                    raise StoreError("Copilot hook input must be an object")
                raw = value
                session_id = _text(raw.get("sessionId"), "Copilot sessionId")
                if arguments.session_id is not None and arguments.session_id != session_id:
                    raise StoreError("Copilot argv session conflicts with hook session")
            session_id = _text(session_id, "session_id")
            scope, _, source = validate_binding(root, config, session_id)
            event_name = _event_name(raw, arguments.event_name) if raw is not None else None
            budget = None
            if event_name == "sessionEnd":
                budget = time.monotonic() + config.get(
                    "session_end_timeout_ms", DEFAULT_END_TIMEOUT_MS
                ) / 1000
            store = MemoryStore(config["store"], deadline=budget)
            adapter = CopilotAdapter(store, scope, root, config.get("collection"))
            if raw is not None:
                receipt = adapter.capture(raw, event_name)
                if arguments.command == "capture":
                    result = receipt.to_record()
                else:
                    if event_name != "sessionEnd":
                        adapter.checkpoint()
                    result = adapter.output(raw, event_name, source, config["max_chars"])
            elif arguments.command == "checkpoint":
                result = adapter.checkpoint()
            else:
                result = {
                    "additional_context": adapter.resume(source, config["max_chars"])
                }
        if result:
            print(json.dumps(result, ensure_ascii=True, sort_keys=True))
        return 0
    except (OSError, ValueError, TypeError, KeyError, StoreError) as error:
        print(f"agent-memory-copilot: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

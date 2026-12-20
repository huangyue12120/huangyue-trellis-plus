"""Explicit project-local registration; never edits user-level Codex settings."""

from __future__ import annotations

import json
import os
import shlex
import tempfile
import uuid
from pathlib import Path
from typing import Any

from .adapters import HOOK_KINDS
from .runtime import read_document
from .store import StoreError


def _replace(path: Path, content: str) -> str | None:
    backup = None
    if path.exists():
        original = path.read_bytes()
        if original == content.encode("utf-8"):
            return None
        backup = path.with_name(path.name + ".bak-" + uuid.uuid4().hex)
        backup.write_bytes(original)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
            temporary = Path(output.name)
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return str(backup) if backup else None


def install(root: Path | str, *, project_id: str, worktree_id: str, store: str | None = None) -> dict[str, Any]:
    root = Path(root).resolve()
    if not (root / ".trellis" / "scripts" / "common" / "active_task.py").is_file():
        raise StoreError("install requires an initialized Trellis project with the session resolver")
    if not project_id.strip() or not worktree_id.strip():
        raise StoreError("project_id and worktree_id must not be empty")
    config_path = root / ".codex" / "agent-memory.json"
    hooks_path = root / ".codex" / "hooks.json"
    wrapper_path = root / ".codex" / "hooks" / "agent-memory.py"
    config = read_document(config_path) if config_path.exists() else {
        "schema_version": 1, "enabled": True, "project_id": project_id,
        "worktree_id": worktree_id, "store": store or ".agent-memory", "max_chars": 6000, "sessions": {},
        "collection": {"raw": "metadata_only", "exclude_fields": [], "redact_values": [], "retention_days": None},
    }
    if config.get("schema_version") != 1:
        raise StoreError("unsupported configuration schema")
    if config.get("project_id") != project_id or config.get("worktree_id") != worktree_id:
        raise StoreError("existing project/worktree identity differs; do not reassign existing memory silently")
    if store is not None:
        config["store"] = store
    document = read_document(hooks_path) if hooks_path.exists() else {"hooks": {}}
    hooks = document.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise StoreError("hooks.json hooks must be an object")
    command = shlex.join(["python" if os.name == "nt" else "python3", "-X", "utf8", ".codex/hooks/agent-memory.py"])
    for name in HOOK_KINDS:
        groups = hooks.setdefault(name, [])
        if not isinstance(groups, list):
            raise StoreError(f"invalid hook registration for {name}")
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                raise StoreError(f"invalid hook group for {name}")
            for handler in group["hooks"]:
                if not isinstance(handler, dict) or not isinstance(handler.get("command", ""), str):
                    raise StoreError(f"invalid hook handler for {name}")
            group["hooks"] = [handler for handler in group["hooks"] if "agent-memory.py" not in handler.get("command", "")]
        groups[:] = [group for group in groups if group["hooks"]]
        groups.append({"hooks": [{"type": "command", "command": command, "timeout": 15}]})
    wrapper = (
        '"""Portable project-local AgentMemory hook entrypoint."""\n'
        "from pathlib import Path\n"
        "import sys\n"
        "root = Path(__file__).resolve().parents[2]\n"
        'sys.path.insert(0, str(root / ".trellis" / "scripts"))\n'
        "from agent_memory.__main__ import main\n"
        "raise SystemExit(main(['auto-hook', '--worktree-root', str(root)]))\n"
    )
    backups = []
    for path, content in (
        (config_path, json.dumps(config, ensure_ascii=True, indent=2) + "\n"),
        (wrapper_path, wrapper),
        (hooks_path, json.dumps(document, ensure_ascii=True, indent=2) + "\n"),
    ):
        backup = _replace(path, content)
        if backup:
            backups.append(backup)
    return {"status": "configured_not_host_verified", "worktree_root": str(root), "backups": backups,
            "next": "Enable user-level hooks, trust this project, review /hooks, then reopen Codex."}

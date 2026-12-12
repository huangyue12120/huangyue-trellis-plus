"""Portable project-local AgentMemory hook entrypoint."""

import importlib
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root / ".trellis" / "scripts"))

main = importlib.import_module("agent_memory.__main__").main

raise SystemExit(main(["auto-hook", "--worktree-root", str(root)]))

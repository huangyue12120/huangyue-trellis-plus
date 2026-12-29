"""Opt-in Herdr MCP JSONL entrypoint for the local AgentMemory runtime."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .adapters import CodexTrellisAdapter
from .herdr_facade import HERDR_ADAPTER_VERSION, run_stdio
from .herdr_transport import FakeHerdrTransport, NativeHerdrTransport
from .store import EventScope, MemoryStore, StoreError


def _load_json_object(path: str, label: str) -> dict[str, Any]:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as error:
        raise StoreError(f"could not read {label}: {error}") from error
    if not isinstance(value, dict):
        raise StoreError(f"{label} must contain a JSON object")
    return value


def _build_transport(args: argparse.Namespace) -> Any:
    if args.transport == "disabled":
        return None
    if args.transport == "fake":
        return FakeHerdrTransport(workspace_id=args.workspace_id, tab_id=args.tab_id)
    if not args.socket:
        raise StoreError("--socket is required for the native transport")
    return NativeHerdrTransport(
        executable=args.herdr_executable,
        socket_path=args.socket,
        timeout=args.timeout,
        schema_path=args.schema_path,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", help="project root for an unbound project-level registration")
    parser.add_argument("--store", help="local MemoryStore directory")
    parser.add_argument("--scope", help="JSON file containing all six scope fields")
    parser.add_argument(
        "--transport",
        choices=("disabled", "fake", "native"),
        default="disabled",
        help="optional Herdr transport; disabled is the safe default",
    )
    parser.add_argument("--socket", help="explicit absolute AF_UNIX socket for native Herdr")
    parser.add_argument("--herdr-executable", default="herdr")
    parser.add_argument("--schema-path")
    parser.add_argument("--evidence-dir")
    parser.add_argument("--workspace-id", default="fake-workspace")
    parser.add_argument("--tab-id", default="fake-tab")
    parser.add_argument("--timeout", type=float, default=5.0)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if bool(args.store) != bool(args.scope):
            parser.error("--store and --scope must be supplied together")
        if not args.store and not args.scope and not args.project_root:
            parser.error("provide --project-root for an unbound registration, or --store and --scope")
        adapter = None
        if args.store and args.scope:
            scope = EventScope.from_mapping(_load_json_object(args.scope, "scope"))
            adapter = CodexTrellisAdapter(MemoryStore(args.store), scope)
        transport = _build_transport(args)
        return run_stdio(
            adapter,
            transport=transport,
            evidence_dir=args.evidence_dir,
            project_root=args.project_root,
        )
    except (StoreError, OSError, ValueError, TypeError, ImportError) as error:
        print(
            f"agent-memory: Herdr MCP startup failed ({HERDR_ADAPTER_VERSION}): {error}",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

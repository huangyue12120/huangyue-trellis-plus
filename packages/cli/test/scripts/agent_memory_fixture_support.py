"""Raw local evidence export shared by the controlled v0.3 fixtures."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


GIT_OBSERVATION_TIMEOUT_SECONDS = 30


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )


def file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git_observation(repository: Path, arguments: list[str]) -> dict[str, Any]:
    command = ["git", *arguments]
    try:
        result = subprocess.run(
            command,
            cwd=repository,
            capture_output=True,
            text=True,
            check=False,
            timeout=GIT_OBSERVATION_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as error:
        def _partial_output(value: str | bytes | None) -> str:
            if value is None:
                return ""
            if isinstance(value, bytes):
                return value.decode("utf-8", errors="replace")
            return value

        return {
            "argv": command,
            "cwd": str(repository),
            "exit_code": None,
            "stdout": _partial_output(error.stdout),
            "stderr": _partial_output(error.stderr),
            "timed_out": True,
            "timeout_seconds": GIT_OBSERVATION_TIMEOUT_SECONDS,
        }
    return {
        "argv": command,
        "cwd": str(repository),
        "exit_code": result.returncode,
        "stdout": result.stdout,
        "stderr": result.stderr,
        "timed_out": False,
    }


def export_bundle(
    workspace: Path,
    evidence_dir: Path | None,
    *,
    fixture: str,
    result: dict[str, Any],
    commands: list[dict[str, Any]],
    assertions: list[dict[str, Any]],
    runtime_root: Path,
    fixture_paths: list[Path],
    repository_root: Path,
) -> Path | None:
    if evidence_dir is None:
        return None
    evidence_dir.mkdir(parents=True, exist_ok=True)
    bundle = evidence_dir / f"{fixture}-{time.time_ns()}-{os.getpid()}"
    bundle.mkdir()
    shutil.copytree(
        workspace,
        bundle / "raw",
        ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"),
    )
    runtime_copy = bundle / "runtime" / "agent_memory"
    runtime_copy.mkdir(parents=True)
    for source in sorted((runtime_root / "agent_memory").glob("*.py")):
        shutil.copy2(source, runtime_copy / source.name)
    fixture_copy = bundle / "fixture"
    fixture_copy.mkdir()
    for source in [*fixture_paths, Path(__file__).resolve()]:
        shutil.copy2(source, fixture_copy / source.name)
    environment = {
        "python": sys.version,
        "executable": sys.executable,
        "platform": platform.platform(),
        "pid": os.getpid(),
        "runtime_root": str(runtime_root),
        "repository_root": str(repository_root),
        "git": [
            _git_observation(repository_root, ["rev-parse", "HEAD"]),
            _git_observation(repository_root, ["branch", "--show-current"]),
            _git_observation(repository_root, ["status", "--short"]),
        ],
        "limitations": [
            "Synthetic structured fixture inputs and approvals, not a real host session.",
            "Local controlled execution only; no installation, trust, hooks, or publication proof.",
        ],
    }
    result["evidence_dir"] = str(bundle)
    write_json(bundle / "result.json", result)
    write_json(bundle / "commands.json", commands)
    write_json(bundle / "assertions.json", assertions)
    write_json(bundle / "environment.json", environment)
    files = [
        {"path": path.relative_to(bundle).as_posix(), "sha256": file_digest(path)}
        for path in sorted(bundle.rglob("*"))
        if path.is_file()
    ]
    write_json(
        bundle / "manifest.json",
        {
            "schema_version": 1,
            "fixture": fixture,
            "synthetic": True,
            "runtime": str(runtime_root),
            "run_id": bundle.name,
            "scenario_ids": [
                scenario.get("scenario", scenario.get("id"))
                for scenario in result.get("scenarios", [])
                if isinstance(scenario, dict)
            ],
            "limitations": environment["limitations"],
            "files": files,
        },
    )
    return bundle

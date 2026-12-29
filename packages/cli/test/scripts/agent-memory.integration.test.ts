import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

const SCRIPTS = path.resolve(__dirname, "../../src/templates/trellis/scripts");
const WRAPPER = path.resolve(__dirname, "../../src/templates/codex/hooks/agent-memory.py");
const PYTHON = process.platform === "win32" ? "python" : "python3";

describe("AgentMemory portable Python runtime", () => {
  let tmpDir: string;

  beforeEach(() => {
    tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "trellis-memory-runtime-"));
  });

  afterEach(() => {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  });

  function runPython(source: string): void {
    const result = spawnSync(PYTHON, ["-c", source, tmpDir], {
      encoding: "utf-8",
      env: { ...process.env, PYTHONPATH: SCRIPTS },
    });
    expect(result.stderr).toBe("");
    expect(result.status).toBe(0);
  }

  it("#16 rejects unsafe v0.3 engineering actions in both runtimes", () => {
    const fixture = path.join(__dirname, "agent-memory-security.py");
    const sourceScripts = path.resolve(SCRIPTS, "../../../../../..", ".trellis/scripts");
    for (const scripts of [SCRIPTS, sourceScripts]) {
      const result = spawnSync(PYTHON, [fixture], {
        encoding: "utf-8",
        env: { ...process.env, PYTHONPATH: scripts },
        timeout: 30000,
        maxBuffer: 8 * 1024 * 1024,
      });
      expect(result.stderr, `${scripts} stderr`).toBe("");
      expect(result.status, `${scripts} stdout=${result.stdout}`).toBe(0);
    }
  }, 65000);

  it("#15 covers the v0.3 engineering, E1/E2, and handoff fixtures in both runtimes", () => {
    const sourceScripts = path.resolve(SCRIPTS, "../../../../../..", ".trellis/scripts");
    const fixtures = [
      ["agent-memory-engineering.py"],
      ["agent-memory-faults.py", "validated-snapshot"],
      ["agent-memory-e2e.py"],
      ["agent-memory-handoff.py"],
    ];
    for (const scripts of [SCRIPTS, sourceScripts]) {
      for (const fixtureArgs of fixtures) {
        const fixture = path.join(__dirname, fixtureArgs[0]);
        const result = spawnSync(PYTHON, [fixture, ...fixtureArgs.slice(1)], {
          encoding: "utf-8",
          env: { ...process.env, PYTHONPATH: scripts },
          timeout: 30000,
        });
        expect(result.stderr, `${fixtureArgs.join(" ")} stderr`).toBe("");
        expect(result.status, `${fixtureArgs.join(" ")} stdout=${result.stdout}`).toBe(0);
      }
    }
  }, 120000);

  it("#9 durable duplicate retries and ambiguity survive both runtime copies", () => {
    const fixture = path.join(__dirname, "agent-memory-faults.py");
    const sourceScripts = path.resolve(SCRIPTS, "../../../../../..", ".trellis/scripts");
    for (const scripts of [SCRIPTS, sourceScripts]) {
      for (const scenario of ["durability", "ambiguity"]) {
        const result = spawnSync(PYTHON, [fixture, scenario], {
          encoding: "utf-8",
          env: { ...process.env, PYTHONPATH: scripts },
          timeout: 10000,
        });
        expect(result.stderr).toBe("");
        expect(result.status).toBe(0);
      }
    }
  });

  it("#10 correlates failures and preserves unknown outcomes after host kills", () => {
    const fixture = path.join(__dirname, "agent-memory-diagnostics.py");
    const sourceScripts = path.resolve(SCRIPTS, "../../../../../..", ".trellis/scripts");
    for (const scripts of [SCRIPTS, sourceScripts]) {
      const result = spawnSync(PYTHON, [fixture], {
        encoding: "utf-8",
        env: { ...process.env, PYTHONPATH: scripts },
        timeout: 20000,
      });
      expect(result.stderr, result.stderr).toBe("");
      expect(result.status, result.stderr).toBe(0);
    }
  }, 45000);

  it("#12 recovers compaction, disabled hooks, offline catch-up, and stale documents", () => {
    const fixture = path.join(__dirname, "agent-memory-recovery-matrix.py");
    const sourceScripts = path.resolve(SCRIPTS, "../../../../../..", ".trellis/scripts");
    for (const scripts of [SCRIPTS, sourceScripts]) {
      const result = spawnSync(PYTHON, [fixture], {
        encoding: "utf-8",
        env: { ...process.env, PYTHONPATH: scripts },
        timeout: 10000,
      });
      expect(result.stderr, result.stderr).toBe("");
      expect(result.status, result.stderr).toBe(0);
    }
  });

  it("#13 defers SessionEnd derived work inside a separate three-second budget", () => {
    const fixture = path.join(__dirname, "agent-memory-session-end.py");
    const sourceScripts = path.resolve(SCRIPTS, "../../../../../..", ".trellis/scripts");
    for (const scripts of [SCRIPTS, sourceScripts]) {
      const result = spawnSync(PYTHON, [fixture], {
        encoding: "utf-8",
        env: { ...process.env, PYTHONPATH: scripts },
        timeout: 10000,
      });
      expect(result.stderr, result.stderr).toBe("");
      expect(result.status, result.stderr).toBe(0);
    }
  });

  it("#14 keeps the independent semantic oracle conservative", () => {
    const fixture = path.join(__dirname, "agent-memory-semantic-oracle.py");
    const sourceScripts = path.resolve(SCRIPTS, "../../../../../..", ".trellis/scripts");
    for (const scripts of [SCRIPTS, sourceScripts]) {
      const result = spawnSync(PYTHON, [fixture], {
        encoding: "utf-8",
        env: { ...process.env, PYTHONPATH: scripts },
        timeout: 10000,
      });
      expect(result.stderr, result.stderr).toBe("");
      expect(result.status, result.stderr).toBe(0);
    }
  });

  it("#11 replays structured gaps, empty evidence, and explicit source scopes in both runtimes", () => {
    const sourceScripts = path.resolve(SCRIPTS, "../../../../../..", ".trellis/scripts");
    for (const [index, scripts] of [SCRIPTS, sourceScripts].entries()) {
      const result = spawnSync(PYTHON, ["-c", `
from pathlib import Path
import json
import sys
from agent_memory.adapters import CodexTrellisAdapter
from agent_memory.semantic import project_events
from agent_memory.store import EventScope, MemoryStore

root = Path(sys.argv[1]) / ("semantic-" + sys.argv[3])
store = MemoryStore(root)
def scope(session):
    return EventScope("project", "worktree", "task", session, "agent-" + session, "run-" + session)

source_scope = scope("source")
destination_scope = scope("destination")
source = CodexTrellisAdapter(store, source_scope)
destination = CodexTrellisAdapter(store, destination_scope)
source.capture(source="manual", kind="gap", payload={"gap_kind": "structured", "details": {"field": "value"}}, idempotency_key="source-gap")
source.sync_checkpoint(gaps=({"reason": "prior", "details": {"nested": ["value"]}},))
destination.capture(source="manual", kind="observation", payload={}, idempotency_key="destination-observation")
destination.sync_checkpoint()
empty = project_events([], scope=scope("empty"))
assert empty.cursor == 0
assert empty.entries == ()
assert empty.gaps[0]["reason"] == "no_evidence"

projection = destination.replay_semantics(source_scope=source_scope)
assert projection.scope == source_scope
assert any(gap["reason"] == "structured" for gap in projection.gaps), projection.gaps
assert any(gap["reason"] == "prior" for gap in store.load_checkpoint(source_scope).gaps)
assert store.load_checkpoint(source_scope).last_semantic_cursor == 1
destination_checkpoint = store.load_checkpoint(destination_scope)
assert destination_checkpoint.last_semantic_cursor == 0
assert destination_checkpoint.last_persisted_event_cursor == 2
destination.replay_semantics(source_scope=scope("empty"))
assert store.load_checkpoint(scope("empty")).last_semantic_cursor == 0

def record_user_action(key, action):
    source.capture(source="manual", kind="user_message", payload={"hook": {
        "hook_event_name": "UserPromptSubmit", "semantic_action": action,
    }}, idempotency_key=key)

record_user_action("approval", {"type": "approval", "revision": "A", "scope": "implementation"})
record_user_action("answer", {"type": "answer", "value": "No network access"})
record_user_action("question", {"type": "question", "id": "q1", "value": "Which local test?"})
source.capture(source="manual", kind="task_memory", payload={"actor": "agent",
    "semantic_action": {"type": "proposal", "value": "Run the focused fixture."}},
    idempotency_key="agent-proposal")
record_user_action("tradeoff", {"type": "tradeoff", "question": "Which design?",
    "alternatives": ["A", "B"], "consequences": "A is simpler; B is more flexible",
    "decision": "A", "evidence": ["event-1"], "gaps": ["needs review"]})
source.capture(source="manual", kind="task_memory", payload={"actor": "agent",
    "semantic_action": {"type": "tradeoff", "question": "Agent suggestion",
    "alternatives": ["A", "B"], "consequences": "unknown"}},
    idempotency_key="agent-tradeoff")
source.capture(source="manual", kind="tool_result", payload={"hook": {
    "hook_event_name": "PostToolUse", "tool_name": "test", "tool_response": {"exit_code": 2},
}}, idempotency_key="failed-test")
source.capture(source="manual", kind="user_message", payload={"hook": {
    "hook_event_name": "UserPromptSubmit", "prompt": "continue",
}}, idempotency_key="continue")
projection = source.replay_semantics()
approval = next(entry for entry in projection.entries if entry["kind"] == "approval")
answer = next(entry for entry in projection.entries if entry["kind"] == "answer")
failed = next(entry for entry in projection.entries if entry["kind"] == "verification")
question = next(entry for entry in projection.entries if entry["kind"] == "question")
proposal = next(entry for entry in projection.entries if entry["kind"] == "proposal")
candidate = next(entry for entry in projection.entries if entry["kind"] == "dsh_candidate")
assert approval["value"]["revision"] == "A" and approval["value"]["scope"] == "implementation"
assert answer["value"]["value"] == "No network access" and answer["status"] == "confirmed"
assert question["status"] == "open" and question["source"] == "user"
assert proposal["status"] == "proposed" and proposal["source"] == "agent"
assert candidate["promotion"] == "requires_separate_human_review"
assert candidate["alternatives"] == ["A", "B"] and candidate["consequences"]
assert candidate["decision_status"] == "proposed"
assert all(entry["source_event_ids"] and entry["source_adapter"] == "manual"
           for entry in projection.entries)
assert {item["outcome"] for item in projection.processing} >= {"processed", "unsupported"}
assert failed["result"] == "failed" and failed["status"] == "terminal"
assert any(gap["reason"] == "ambiguous_continuation" for gap in projection.gaps)
assert not any(entry["kind"] == "approval" for entry in projection.entries if entry["event_id"] != approval["event_id"])
source.replay_semantics()
source_checkpoint = store.load_checkpoint(source_scope)
assert source_checkpoint.last_semantic_cursor == 10
gap_records = [json.dumps(gap, sort_keys=True) for gap in source_checkpoint.gaps]
assert len(gap_records) == len(set(gap_records))
`, tmpDir, scripts, index], {
        encoding: "utf-8",
        env: { ...process.env, PYTHONPATH: scripts },
        timeout: 10000,
      });
      expect(result.stderr, result.stderr).toBe("");
      expect(result.status, result.stderr).toBe(0);
    }
  });

  it("#1 Windows imports avoid fcntl and acquire/release one-byte locks even on failure", () => {
    runPython(`
import builtins
import importlib.util
import os
import sys
import agent_memory.store
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

calls = []
windows = SimpleNamespace(
    LK_LOCK=1,
    LK_NBLCK=3,
    LK_UNLCK=2,
    locking=lambda descriptor, mode, length: calls.append((mode, length)),
)
original_import = builtins.__import__
def platform_import(name, *args, **kwargs):
    if name == "fcntl":
        raise AssertionError("Windows must not import fcntl")
    return original_import(name, *args, **kwargs)

source = Path(os.environ["PYTHONPATH"]) / "agent_memory" / "store.py"
spec = importlib.util.spec_from_file_location("windows_memory_store", source)
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
with patch.dict(sys.modules, {"msvcrt": windows}), patch.object(os, "name", "nt"), patch.object(builtins, "__import__", platform_import):
    spec.loader.exec_module(module)
module.os = SimpleNamespace(name="nt", SEEK_END=os.SEEK_END)
store = module.MemoryStore(Path(sys.argv[1]) / "memory")
calls.clear()
try:
    with store.transaction():
        with store.transaction():
            raise RuntimeError("interrupted")
except RuntimeError:
    pass
assert calls == [(windows.LK_NBLCK, 1), (windows.LK_UNLCK, 1)], calls
assert (store.root / ".store.lock").read_bytes() == b"\\0"
module._sync_directory(store.root)
`);
  });

  it("#2 the installed wrapper resolves its own project from another working directory", () => {
    const project = path.join(tmpDir, "project with spaces");
    const hooks = path.join(project, ".codex/hooks");
    fs.mkdirSync(hooks, { recursive: true });
    fs.cpSync(SCRIPTS, path.join(project, ".trellis/scripts"), { recursive: true });
    const wrapper = path.join(hooks, "agent-memory.py");
    fs.copyFileSync(WRAPPER, wrapper);
    fs.writeFileSync(path.join(project, ".codex/agent-memory.json"), JSON.stringify({
      schema_version: 1,
      enabled: true,
      project_id: "explicit-project",
      worktree_id: "explicit-worktree",
      store: ".agent-memory",
      sessions: {},
    }));
    fs.mkdirSync(path.join(project, ".trellis/tasks/recent-task"), { recursive: true });
    fs.writeFileSync(path.join(project, ".trellis/tasks/recent-task/task.json"), '{"id":"recent-task"}');
    fs.writeFileSync(path.join(project, ".trellis/tasks/recent-task/prd.md"), "Unbound task");

    const result = spawnSync(PYTHON, [wrapper], {
      cwd: tmpDir,
      encoding: "utf-8",
      env: { ...process.env, AGENT_MEMORY_STORE: "" },
      input: JSON.stringify({
        hook_event_name: "SessionStart",
        source: "startup",
        session_id: "unbound-session",
        event_id: "start-1",
        cwd: project,
      }),
    });

    expect(result.status, result.stderr).toBe(0);
    expect(result.stderr).toContain("no explicit task");
    const output = JSON.parse(result.stdout) as {
      hookSpecificOutput: { additionalContext: string };
    };
    expect(output.hookSpecificOutput.additionalContext).toContain("task_binding_missing");
    const records = fs.readFileSync(path.join(project, ".agent-memory/events.jsonl"), "utf-8")
      .trim().split("\n").map((line) => JSON.parse(line) as {
        scope: { task_id: string; project_id: string; worktree_id: string };
      });
    expect(records.length).toBeGreaterThan(0);
    for (const record of records) {
      expect(record.scope).toMatchObject({
        project_id: "explicit-project",
        worktree_id: "explicit-worktree",
        task_id: "__unassigned__",
      });
    }
    expect(fs.existsSync(path.join(tmpDir, ".agent-memory"))).toBe(false);
  });

  it("#3 neutral envelope round-trips, captures once, preserves v1 events and rejects conflicts", () => {
    runPython(`
import json
import sys
from pathlib import Path
from agent_memory import EventEnvelope, EventScope, MemoryStore, ScopeBinding, SourceRef, StoreError

scope = EventScope("project", "worktree", "task", "session", "agent", "run")
source = SourceRef("codex", "1", event_name="UserPromptSubmit", native_event_id="host-1")
envelope = EventEnvelope(scope, ScopeBinding(scope, 3, "confirmed", source), source,
                         "user_message", observation={"authority": "observation"},
                         correlation={"turn": "turn-1"}, idempotency_key="key-1",
                         payload={"hook": {"prompt": "hello"}})
assert EventEnvelope.from_payload(envelope.to_payload()).to_payload() == envelope.to_payload()
store = MemoryStore(Path(sys.argv[1]) / "store")
first = store.capture(envelope)
retry = EventEnvelope(scope, ScopeBinding(scope, 3, "confirmed", source), source,
                      "user_message", observation={"authority": "observation"},
                      correlation={"turn": "turn-1"}, idempotency_key="key-1",
                      payload={"hook": {"prompt": "hello"}})
second = store.capture(retry)
assert first.status == "persisted" and second.status == "duplicate"
assert first.event_id == second.event_id and len(store.read_events(scope)) == 1
try:
    conflict = EventEnvelope(scope, ScopeBinding(scope, 3, "confirmed", source), source,
                             "user_message", idempotency_key="key-1", payload={"hook": {"prompt": "different"}})
    store.capture(conflict)
except StoreError:
    pass
else:
    raise AssertionError("conflicting idempotency key was accepted")
legacy = {"event_id":"legacy", "schema_version":1, "scope":scope.as_dict(),
          "parent_agent_id":None, "source_adapter":"manual", "kind":"note",
          "occurred_at":"2026-12-01T00:00:00Z", "captured_at":"2026-12-01T00:00:00Z",
          "sequence":None, "store_sequence":2, "idempotency_key":"legacy-key",
          "payload":{"text":"legacy"}, "payload_digest":""}
import hashlib
legacy["payload_digest"] = hashlib.sha256(b'{"text":"legacy"}').hexdigest()
(store.events_path).open("a", encoding="utf-8").write(json.dumps(legacy) + "\\n")
assert store.read_events(scope)[-1].payload["text"] == "legacy"
assert EventEnvelope.from_payload({"legacy": True}) is None
`);
  });

  it("#4 manifest is stable and keeps unobserved host behavior unknown", () => {
    const result = spawnSync(PYTHON, ["-m", "agent_memory", "manifest"], {
      encoding: "utf-8",
      env: { ...process.env, PYTHONPATH: SCRIPTS },
    });
    expect(result.status, result.stderr).toBe(0);
    const manifest = JSON.parse(result.stdout) as {
      capabilities: Record<string, string>;
      events: string[];
      mode: string;
    };
    expect(manifest.events).toEqual([...manifest.events].sort());
    expect(manifest.mode).toBe("unknown");
    expect(manifest.capabilities.session_start).toBe("unknown");
    expect(manifest.capabilities.codex_hooks).toBe("configured");
  });

  it("#5 source runtime and shipped template modules stay byte-equivalent", () => {
    const source = path.resolve(__dirname, "../../../../.trellis/scripts/agent_memory");
    for (const name of ["__init__.py", "__main__.py", "adapters.py", "contracts.py", "install.py", "runtime.py", "store.py"]) {
      expect(fs.readFileSync(path.join(SCRIPTS, "agent_memory", name), "utf-8"))
        .toBe(fs.readFileSync(path.join(source, name), "utf-8"));
    }
  });

  it("#6 rejects malformed contracts and keeps unassigned coverage explicit", () => {
    runPython(`
from agent_memory import Coverage, EventEnvelope, EventScope, ScopeBinding, SourceRef

scope = EventScope("project", "worktree", "__unassigned__", "session", "agent", "run")
source = SourceRef("codex", "1", event_name="SessionStart")
binding = ScopeBinding(scope, 2, "unassigned", source)
envelope = EventEnvelope(scope, binding, source, "hook", coverage=Coverage(gaps=("missing-original",), ordering="unknown"), idempotency_key="late-1")
assert envelope.to_payload()["_envelope"]["binding"]["status"] == "unassigned"
assert envelope.to_payload()["_envelope"]["coverage"]["gaps"] == ["missing-original"]
try:
    ScopeBinding(scope, 0, "confirmed", source)
except ValueError:
    pass
else:
    raise AssertionError("zero binding revision was accepted")
try:
    EventEnvelope.from_payload({"_envelope": {"schema_version": 1}})
except ValueError:
    pass
else:
    raise AssertionError("malformed envelope was accepted")
try:
    Coverage(gaps=("",))
except ValueError:
    pass
else:
    raise AssertionError("empty coverage gap was accepted")
`);
  });

  it("#7 marks key-only retries ambiguous and exposes coverage gaps in recovery", () => {
    runPython(`
from pathlib import Path
from agent_memory import Coverage, EventEnvelope, EventScope, MemoryStore, ScopeBinding, SourceRef
from agent_memory.adapters import CodexTrellisAdapter

scope = EventScope("project", "worktree", "task", "session", "agent", "run")
source = SourceRef("manual", "1", event_name="late-event")
store = MemoryStore(Path(__import__("sys").argv[1]) / "store")
adapter = CodexTrellisAdapter(store, scope)
first = adapter.capture_receipt(
    source="manual", kind="late-event", payload={"value": 1}, idempotency_key="key-only",
    coverage=Coverage(gaps=("out-of-order",), ordering="source"),
)
retry = adapter.capture_receipt(
    source="manual", kind="late-event", payload={"value": 1}, idempotency_key="key-only",
    coverage=Coverage(gaps=("out-of-order",), ordering="source"),
)
assert first.quality == "ambiguous" and retry.status == "duplicate"
assert retry.quality == "ambiguous"
view = adapter.recovery_view()
assert "coverage:out-of-order" in view.gaps
assert "coverage:out-of-order" in view.render(max_chars=6000)

conflict_source = SourceRef("manual", "1", event_name="conflict")
conflict = EventEnvelope(scope, ScopeBinding(scope, 2, "conflict", conflict_source), conflict_source,
                         "conflict", idempotency_key="conflict-key", payload={"value": 3})
store.capture(conflict)
bound_view = adapter.recovery_view()
assert all(event.kind != "conflict" for event in bound_view.recent_events)
assert "binding_not_projected:conflict" in bound_view.gaps

native = SourceRef("codex", "1", event_name="hook", native_event_id="native-1")
envelope = EventEnvelope(scope, ScopeBinding(scope, 1, "confirmed", native), native,
                         "hook", idempotency_key="native-key", payload={"value": 2})
assert store.capture(envelope).quality == "exact"
`);
  });

  it("#8 surfaces coverage flags without explicit gap labels and validates deserialization", () => {
    runPython(`
from pathlib import Path
import sys
from agent_memory import Coverage, EventScope, MemoryStore, PlatformManifest, SourceRef
from agent_memory.adapters import CodexTrellisAdapter
from agent_memory.contracts import codex_manifest

source = SourceRef("manual", "1")
assert SourceRef.from_record(source.to_record()) == source
manifest = codex_manifest().to_record()
assert PlatformManifest.from_record(manifest).to_record() == manifest
for invalid_source in ({"adapter_version": "1"}, {"adapter_id": "manual"}, {"adapter_id": 1, "adapter_version": "1"}):
    try:
        SourceRef.from_record(invalid_source)
    except ValueError:
        pass
    else:
        raise AssertionError("invalid source was accepted")
for invalid_os in (None, "", 1):
    try:
        PlatformManifest.from_record({**manifest, "os": invalid_os})
    except ValueError:
        pass
    else:
        raise AssertionError("invalid manifest OS was accepted")

scope = EventScope("project", "worktree", "task", "session", "agent", "run")
adapter = CodexTrellisAdapter(MemoryStore(Path(sys.argv[1]) / "store"), scope)
adapter.capture_receipt(
    source="manual", kind="partial", payload={}, idempotency_key="partial",
    coverage=Coverage(truncated=True, original_available=False, ordering="unknown"),
)
expected = {"coverage:truncated", "coverage:original_unavailable", "coverage:ordering_unknown"}
view = adapter.recovery_view()
assert expected.issubset(view.gaps), view.gaps
assert all(gap in view.render(max_chars=6000) for gap in expected)

complete_scope = EventScope("project", "worktree", "complete-task", "session", "agent", "run")
complete = CodexTrellisAdapter(adapter.store, complete_scope)
complete.capture_receipt(source="manual", kind="complete", payload={}, idempotency_key="complete",
                         coverage=Coverage(original_available=True))
assert expected.isdisjoint(complete.recovery_view().gaps)
`);
  });
});

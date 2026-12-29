"""Manual fallback and opt-in hook entrypoint: python -m agent_memory."""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path
from .adapters import AdapterCapabilities, CodexTrellisAdapter
from .contracts import codex_manifest
from .store import EventScope, MemoryStore, StoreError
from .runtime import HookSettings, automatic_hook, doctor
from .install import install
from .diagnostics import diagnostic_summary
from .executor import EngineeringExecutor, ExecutorResult
from .project_cli import PROJECT_COMMANDS, register_project_commands, run_project_command
from .verification import VerificationLedger
from .deliberation import DeliberationLedger
from .workflow_trace import traced_memory_main

def _document(path: str) -> dict:
    value = json.load(sys.stdin) if path == "-" else json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict): raise StoreError("input must be a JSON object")
    return value

def _release_state_disabled(worktree_root: Path) -> bool:
    try:
        state = json.loads((worktree_root / ".trellis" / ".release-state.json").read_text(encoding="utf-8"))
    except (OSError, TypeError, ValueError):
        return False
    return isinstance(state, dict) and state.get("schemaVersion") == 1 and state.get("disabled") is True

@traced_memory_main
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store")
    parser.add_argument("--scope", help="JSON file containing all six scope fields")
    commands = parser.add_subparsers(dest="command", required=True)
    capture = commands.add_parser("capture"); capture.add_argument("--input", default="-"); capture.add_argument("--key", required=True); capture.add_argument("--kind", required=True)
    commands.add_parser("sync")
    commands.add_parser("semantic")
    checkpoint = commands.add_parser("checkpoint"); checkpoint.add_argument("--input", default="-")
    auto = commands.add_parser("auto-hook"); auto.add_argument("--worktree-root", required=True); auto.add_argument("--input", default="-")
    diagnose = commands.add_parser("doctor"); diagnose.add_argument("--worktree-root", default="."); diagnose.add_argument("--session-id")
    report = commands.add_parser("diagnostics"); report.add_argument("--worktree-root", default=".")
    setup = commands.add_parser("install"); setup.add_argument("--worktree-root", default="."); setup.add_argument("--project-id", required=True); setup.add_argument("--worktree-id", required=True)
    capabilities = commands.add_parser("capabilities"); capabilities.add_argument("--input", default="-")
    commands.add_parser("manifest")
    engineering = commands.add_parser("engineering-record")
    engineering.add_argument("--input", default="-"); engineering.add_argument("--evidence-type", required=True)
    engineering.add_argument("--key", required=True); engineering.add_argument("--state")
    transition = commands.add_parser("engineering-transition")
    transition.add_argument("--input", default="-"); transition.add_argument("--target-state", required=True); transition.add_argument("--key", required=True)
    handoff = commands.add_parser("engineering-handoff")
    handoff.add_argument("--input", default="-"); handoff.add_argument("--action", required=True); handoff.add_argument("--target-agent-id"); handoff.add_argument("--key", required=True)
    resume = commands.add_parser("engineering-resume")
    resume.add_argument("--input", default="-"); resume.add_argument("--key", required=True)
    commands.add_parser("engineering-status")
    commands.add_parser("engineering-recover")
    for name in ("verification-start", "verification-terminal", "verification-failure",
                 "verification-assess", "verification-reevaluate"):
        verification = commands.add_parser(name)
        verification.add_argument("--input", default="-")
        if name in {"verification-start", "verification-terminal", "verification-failure"}:
            verification.add_argument("--key", required=True)
    register_project_commands(commands)
    deliberation = commands.add_parser("deliberation-record")
    deliberation.add_argument("--operation", required=True)
    deliberation.add_argument("--input", default="-")
    deliberation.add_argument("--key", required=True)
    deliberation.add_argument("--worktree-root")
    for name in ("intent-view", "correction-view"):
        view = commands.add_parser(name)
        view.add_argument("--max-items", type=int)
        view.add_argument("--omit-source", action="store_true")
        view.add_argument("--worktree-root")
    for name in ("intent-render", "correction-render"):
        render = commands.add_parser(name)
        render.add_argument("--max-chars", type=int, default=6000)
        render.add_argument("--worktree-root")
    snapshot = commands.add_parser("trellis"); snapshot.add_argument("--worktree-root", required=True); snapshot.add_argument("--task-path", required=True)
    recover = commands.add_parser("recover"); recover.add_argument("--source-scope"); recover.add_argument("--max-chars", type=int, default=6000); recover.add_argument("--recent-limit", type=int, default=12)
    hook = commands.add_parser("hook"); hook.add_argument("--input", default="-"); hook.add_argument("--key", required=True); hook.add_argument("--worktree-root", required=True); hook.add_argument("--source-scope"); hook.add_argument("--parent-agent-id"); hook.add_argument("--max-chars", type=int, default=6000)
    args = parser.parse_args(argv)
    if args.command == "manifest":
        print(json.dumps(codex_manifest().to_record(), ensure_ascii=True, sort_keys=True)); return 0
    if args.command not in {"auto-hook", "doctor", "diagnostics", "install"} and (not args.store or not args.scope):
        parser.error("manual commands require --store and --scope")
    try:
        if args.command == "install":
            result = install(args.worktree_root, project_id=args.project_id, worktree_id=args.worktree_id, store=args.store)
            print(json.dumps(result, ensure_ascii=True, sort_keys=True)); return 0
        if args.command in {"auto-hook", "doctor", "diagnostics"}:
            settings = HookSettings.load(args.worktree_root, args.store)
            if args.command == "diagnostics":
                result = diagnostic_summary(settings.store)
            else:
                result = automatic_hook(settings, _document(args.input)) if args.command == "auto-hook" else doctor(settings, args.session_id)
            if args.command != "auto-hook" or not _release_state_disabled(settings.root):
                print(json.dumps(result, ensure_ascii=True, sort_keys=True))
            return 0
        scope = EventScope.from_mapping(_document(args.scope)); adapter = CodexTrellisAdapter(MemoryStore(args.store), scope)
        executor = EngineeringExecutor(adapter)
        if args.command in PROJECT_COMMANDS:
            result = run_project_command(args, adapter, _document)
        elif args.command == "deliberation-record":
            ledger = DeliberationLedger(adapter, args.worktree_root)
            result = ledger.record(args.operation, _document(args.input), args.key).to_record()
        elif args.command in {"intent-view", "correction-view", "intent-render", "correction-render"}:
            ledger = DeliberationLedger(adapter, args.worktree_root)
            if args.command == "intent-view":
                result = ledger.intent_view(max_items=args.max_items, include_source=not args.omit_source)
            elif args.command == "correction-view":
                result = ledger.correction_view(max_items=args.max_items, include_source=not args.omit_source)
            elif args.command == "intent-render":
                result = {"rendered": ledger.render_intent(max_chars=args.max_chars)}
            else:
                result = {"rendered": ledger.render_correction(max_chars=args.max_chars)}
        elif args.command.startswith("verification-"):
            ledger = VerificationLedger(adapter)
            fields = _document(args.input)
            if args.command == "verification-start":
                result = ledger.start(fields, idempotency_key=args.key).to_record()
            elif args.command == "verification-terminal":
                result = ledger.terminal(fields, idempotency_key=args.key).to_record()
            elif args.command == "verification-failure":
                result = ledger.record_failure(fields, idempotency_key=args.key).to_record()
            elif args.command == "verification-assess":
                verification_id = fields.get("verification_id")
                inputs = fields.get("inputs")
                plan = fields.get("plan")
                if not isinstance(verification_id, str) or not isinstance(inputs, dict) or not isinstance(plan, dict):
                    raise StoreError("verification-assess requires verification_id, inputs, and plan objects")
                result = ledger.assess(verification_id, inputs, plan, source_scope=fields.get("source_scope"))
            else:
                approach_id = fields.get("approach_id")
                premises = fields.get("premises")
                if not isinstance(approach_id, str) or not isinstance(premises, dict):
                    raise StoreError("verification-reevaluate requires approach_id and premises objects")
                result = ledger.reevaluate(approach_id, premises, source_scope=fields.get("source_scope"))
        elif args.command == "engineering-record":
            result = executor.record(args.evidence_type, _document(args.input), idempotency_key=args.key, state=args.state)
        elif args.command == "engineering-transition":
            result = executor.transition(args.target_state, data=_document(args.input), idempotency_key=args.key)
        elif args.command == "engineering-handoff":
            result = executor.handoff(args.action, target_agent_id=args.target_agent_id,
                                      data=_document(args.input), idempotency_key=args.key)
        elif args.command == "engineering-resume":
            result = executor.resume(idempotency_key=args.key, data=_document(args.input))
        elif args.command == "engineering-status":
            result = executor.status()
        elif args.command == "engineering-recover":
            result = executor.recovery()
        elif args.command == "capture":
            receipt = adapter.capture_receipt(source="manual", kind=args.kind, payload=_document(args.input), idempotency_key=args.key); result = receipt.to_record()
        elif args.command == "sync": result = adapter.sync_checkpoint().to_record()
        elif args.command == "semantic": result = adapter.replay_semantics().to_record()
        elif args.command == "checkpoint":
            fields = _document(args.input)
            allowed = {"confirmed_decisions", "completed", "active", "blocked", "verification", "next_steps", "gaps", "state", "last_semantic_cursor"}
            if set(fields) - allowed: raise StoreError("unsupported checkpoint fields")
            for name in ("confirmed_decisions", "completed", "active", "blocked", "next_steps", "gaps"):
                if name in fields:
                    if not isinstance(fields[name], list): raise StoreError(f"checkpoint {name} must be an array of objects")
                    fields[name] = tuple(fields[name])
            result = adapter.sync_checkpoint(**fields).to_record()
        elif args.command == "capabilities": result = {"gap_event_ids": [e.event_id for e in adapter.record_capabilities(AdapterCapabilities(_document(args.input)))]}
        elif args.command == "trellis":
            event = adapter.capture_trellis_task(worktree_root=args.worktree_root, task_path=args.task_path); result = {"event_id": event.event_id, "cursor": event.store_sequence}
        else:
            source = EventScope.from_mapping(_document(args.source_scope)) if getattr(args, "source_scope", None) else None
            if args.command == "recover": print(adapter.recovery_view(source_scope=source, recent_limit=args.recent_limit).render(max_chars=args.max_chars)); return 0
            result = adapter.handle_hook(_document(args.input), idempotency_key=args.key, worktree_root=args.worktree_root, source_scope=source, parent_agent_id=args.parent_agent_id, max_chars=args.max_chars)
        if isinstance(result, ExecutorResult):
            result = result.to_record()
        print(json.dumps(result, ensure_ascii=True, sort_keys=True)); return 0
    except Exception as error:
        if args.command == "auto-hook":
            print(f"agent-memory: automatic hook failed; error_type={type(error).__name__}", file=sys.stderr)
            return 1
        if isinstance(error, (StoreError, OSError, ValueError, TypeError, ImportError)):
            print(f"agent-memory: {error}", file=sys.stderr)
            return 1
        raise
if __name__ == "__main__": raise SystemExit(main())

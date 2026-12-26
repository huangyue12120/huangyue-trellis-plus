"""Standalone local primitives for durable agent task memory."""

from .store import (
    Checkpoint,
    EventScope,
    MemoryEvent,
    MemoryStore,
    StoreError,
)
from .adapters import AdapterCapabilities, CodexTrellisAdapter, RecoveryView
from .semantic import SemanticProjection, project_events
from .executor import ClaimConflict, EngineeringExecutor, ExecutorError, ExecutorResult
from .project_memory import ProjectMemory, ProjectMemoryError
from .verification import VerificationError, VerificationLedger, collect_inputs
from .contracts import (
    CaptureReceipt,
    Coverage,
    EventEnvelope,
    PlatformManifest,
    ScopeBinding,
    SourceRef,
    codex_manifest,
)

__all__ = [
    "Checkpoint",
    "EventScope",
    "MemoryEvent",
    "MemoryStore",
    "StoreError",
    "AdapterCapabilities",
    "CodexTrellisAdapter",
    "RecoveryView",
    "SemanticProjection",
    "project_events",
    "CaptureReceipt",
    "Coverage",
    "EventEnvelope",
    "PlatformManifest",
    "ScopeBinding",
    "SourceRef",
    "codex_manifest",
    "EngineeringExecutor",
    "ExecutorError",
    "ClaimConflict",
    "ExecutorResult",
    "ProjectMemory",
    "ProjectMemoryError",
    "VerificationError",
    "VerificationLedger",
    "collect_inputs",
]

"""Shared run aggregate, immutable snapshots, and v2 checkpoint projection."""

from .legacy import (
    LEGACY_CHECKPOINT_DB,
    V2_CHECKPOINT_DB,
    LegacyStateWarning,
    detect_legacy_state,
    emit_legacy_warning,
    v2_checkpoint_path,
)
from .model import (
    Run,
    RunIdentity,
    RunSnapshot,
    RunStatus,
    StepAttempt,
    StepAttemptRecord,
    StepOutcome,
    StepResult,
)
from .projection import (
    LOOP_STATE_KEYS,
    loop_state_from_run_snapshot,
    run_snapshot_from_loop_state,
)

__all__ = [
    "Run",
    "RunIdentity",
    "RunSnapshot",
    "RunStatus",
    "StepAttempt",
    "StepAttemptRecord",
    "StepOutcome",
    "StepResult",
    "LOOP_STATE_KEYS",
    "run_snapshot_from_loop_state",
    "loop_state_from_run_snapshot",
    "V2_CHECKPOINT_DB",
    "LEGACY_CHECKPOINT_DB",
    "LegacyStateWarning",
    "detect_legacy_state",
    "emit_legacy_warning",
    "v2_checkpoint_path",
]

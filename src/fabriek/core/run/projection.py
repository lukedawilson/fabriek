"""Lossless mapping between the shared run snapshot and the LoopState shape.

The existing SQLite checkpointer persists a ``LoopState`` mapping. The shared
``Run`` aggregate is an in-memory projection of that shape. These two mappers
are the only conversion points: they preserve unknown keys instead of silently
dropping them, so a v2 field the mapper does not name still survives a round
trip.
"""

from __future__ import annotations

from collections.abc import Mapping

from .model import RunSnapshot, RunStatus, StepAttemptRecord, _now

LOOP_STATE_KEYS: tuple[str, ...] = (
    "subject",
    "pipeline",
    "attempt",
    "max_attempts",
    "failed",
    "failed_step",
    "resume_target",
    "resume_prefix",
    "outcome",
    "step_verdicts",
    "failure_class",
    "mechanical_notes",
    "verified_state",
    "retry_target",
    "thread_id",
    "started_at",
    "finished_at",
    "brief_hashes",
    "brief_retries",
    "verdict_retry_counts",
    "artifacts",
    "state_dir",
    "commit_allowed",
    "tooling_paths",
    "notes",
    "step_attempts",
)

FANOUT_KEYS: tuple[str, ...] = (
    "fanout_id",
    "fanout_repo",
    "fanout_repo_id",
    "fanout_branch",
    "fanout_slug",
)


def _status(value: object) -> RunStatus:
    if value is None:
        return RunStatus.RUNNING
    text = str(value).strip().lower()
    if text in ("success", "succeeded"):
        return RunStatus.SUCCEEDED
    if text in ("failure", "failed", "fail"):
        return RunStatus.FAILED
    if text in ("cancel", "cancelled", "canceled"):
        return RunStatus.CANCELLED
    try:
        return RunStatus(str(value))
    except ValueError:
        return RunStatus.RUNNING


def _record(raw: object) -> StepAttemptRecord:
    if isinstance(raw, StepAttemptRecord):
        return raw
    if isinstance(raw, Mapping):
        return StepAttemptRecord.from_dict(raw)
    raise TypeError(f"unsupported step attempt record: {type(raw)!r}")


def run_snapshot_from_loop_state(state: Mapping) -> RunSnapshot:
    """Build the immutable shared snapshot from the persisted LoopState shape.

    Accepts any mapping (never an engine type). Unknown keys are carried in
    ``extra`` so a later projection writes them back unchanged.
    """
    extra = {k: v for k, v in state.items()
             if k not in LOOP_STATE_KEYS and k not in FANOUT_KEYS}
    fanout = {k[len("fanout_"):]: state[k] for k in FANOUT_KEYS
              if k in state}
    raw_outcome = state.get("outcome")
    run_id = str(state.get("thread_id") or state.get("run_id") or "")
    records = tuple(
        _record(raw) for raw in (state.get("step_attempts") or ()))
    # A persisted checkpoint is by definition an in-progress run: absent a
    # terminal outcome it projects as RUNNING, never as a fresh PENDING. A
    # checkpoint that proves a terminal outcome but carries no finished_at
    # (the qa-e2e shape) gets one here, so terminal hydration is never
    # terminal with an empty timestamp.
    status = (_status(raw_outcome) if raw_outcome else (
        RunStatus.FAILED if state.get("failed") else RunStatus.RUNNING))
    finished_at = str(state.get("finished_at") or "")
    if not finished_at and status.terminal:
        finished_at = _now()
    return RunSnapshot(
        run_id=run_id,
        subject=str(state.get("subject") or ""),
        pipeline=str(state.get("pipeline") or ""),
        status=status,
        attempt=int(state.get("attempt") or 1),
        max_attempts=int(state.get("max_attempts") or 1),
        failed=bool(state.get("failed")),
        step_attempts=records,
        step_results=tuple(
            record.to_step_result() for record in records
            if record.outcome is not None),
        verdicts=dict(state.get("step_verdicts") or {}),
        artifacts=dict(state.get("artifacts") or {}),
        verified_state=dict(state.get("verified_state") or {}),
        brief_hashes=dict(state.get("brief_hashes") or {}),
        brief_retries=dict(state.get("brief_retries") or {}),
        verdict_retry_counts=dict(state.get("verdict_retry_counts") or {}),
        notes=tuple(state.get("notes") or ()),
        mechanical_notes=tuple(state.get("mechanical_notes") or ()),
        failure_class=state.get("failure_class"),
        failed_step=state.get("failed_step"),
        retry_target=state.get("retry_target"),
        outcome=raw_outcome,
        resume_target=state.get("resume_target"),
        resume_prefix=tuple(state.get("resume_prefix") or ()),
        commit_allowed=bool(state.get("commit_allowed")),
        state_dir=str(state.get("state_dir") or ""),
        started_at=str(state.get("started_at") or ""),
        finished_at=finished_at,
        tooling_paths=tuple(state.get("tooling_paths") or ()),
        fanout=fanout,
        extra=extra,
    )


def loop_state_from_run_snapshot(snapshot: RunSnapshot) -> dict:
    """Reverse the projection into the LoopState shape for persistence.

    Unknown keys carried on the snapshot are written back verbatim so no v2
    field is dropped.
    """
    state = dict(snapshot.extra)
    state.update({
        "subject": snapshot.subject,
        "pipeline": snapshot.pipeline,
        "attempt": snapshot.attempt,
        "max_attempts": snapshot.max_attempts,
        "failed": snapshot.failed,
        "failed_step": snapshot.failed_step,
        "resume_target": snapshot.resume_target,
        "resume_prefix": list(snapshot.resume_prefix),
        "outcome": snapshot.outcome,
        "step_verdicts": dict(snapshot.verdicts),
        "failure_class": snapshot.failure_class,
        "mechanical_notes": list(snapshot.mechanical_notes),
        "verified_state": dict(snapshot.verified_state),
        "retry_target": snapshot.retry_target,
        "thread_id": snapshot.run_id,
        "started_at": snapshot.started_at,
        "finished_at": snapshot.finished_at,
        "brief_hashes": dict(snapshot.brief_hashes),
        "brief_retries": dict(snapshot.brief_retries),
        "verdict_retry_counts": dict(snapshot.verdict_retry_counts),
        "artifacts": dict(snapshot.artifacts),
        "state_dir": snapshot.state_dir,
        "commit_allowed": snapshot.commit_allowed,
        "tooling_paths": list(snapshot.tooling_paths),
        "notes": list(snapshot.notes),
        "step_attempts": [record.to_dict()
                          for record in snapshot.step_attempts],
    })
    for key, value in snapshot.fanout.items():
        state["fanout_" + key] = value
    return state

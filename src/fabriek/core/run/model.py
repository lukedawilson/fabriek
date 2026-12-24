"""The shared Run aggregate and its immutable projections (unit-7).

One ``Run`` is one local pipeline execution. It records identity, attempt
bookkeeping, step attempts, verdicts, artifacts, and terminal state. It does
not traverse stages, call a backend, decide retries, or interpret verdicts:
the graph and stage nodes own those decisions, and the backend returns
execution facts only.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from enum import Enum

from fabriek.core.backend import BackendResult


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class RunStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"

    @property
    def terminal(self) -> bool:
        return self in (RunStatus.SUCCEEDED, RunStatus.FAILED,
                        RunStatus.CANCELLED)


class StepOutcome(str, Enum):
    PASSED = "PASSED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    UNVERIFIABLE = "UNVERIFIABLE"


@dataclass(frozen=True)
class RunIdentity:
    """Validated run identity. Empty or missing identity is a loud error."""

    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, str) or not self.value.strip():
            raise ValueError("run identity must be a non-empty string")

    def __str__(self) -> str:
        return self.value


@dataclass(frozen=True)
class StepResult:
    """Immutable step result used by snapshots, projection, and views."""

    step_name: str
    attempt_no: int
    outcome: StepOutcome
    exit_code: int | None = None
    timed_out: bool = False
    failure_class: str | None = None
    verified_facts: Mapping[str, str] = field(default_factory=dict)
    artifact: str | None = None
    backend_name: str = ""
    invocation_no: int = 0
    is_replay: bool = False
    duration_seconds: float = 0.0
    wrote_workspace: bool = False
    started_at: str = ""
    finished_at: str = ""

    def to_dict(self) -> dict:
        return {
            "step_name": self.step_name,
            "attempt_no": self.attempt_no,
            "invocation_no": self.invocation_no,
            "is_replay": self.is_replay,
            "outcome": self.outcome.value,
            "exit_code": self.exit_code,
            "timed_out": self.timed_out,
            "duration_seconds": self.duration_seconds,
            "wrote_workspace": self.wrote_workspace,
            "failure_class": self.failure_class,
            "verified_facts": dict(self.verified_facts),
            "artifact": self.artifact,
            "backend_name": self.backend_name,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
        }


@dataclass
class StepAttempt:
    """One attempt at one pipeline step, owned by its ``Run``."""

    step_name: str
    attempt_no: int
    invocation_no: int = 0
    is_replay: bool = False
    outcome: StepOutcome | None = None
    backend_result: BackendResult | None = None
    failure_class: str | None = None
    verified_facts: dict[str, str] = field(default_factory=dict)
    artifact: str | None = None
    started_at: str = field(default_factory=_now)
    finished_at: str = ""

    def complete(self, result: BackendResult | None, outcome: StepOutcome,
                 *, failure_class: str | None = None,
                 verified_facts: Mapping[str, str] | None = None,
                 artifact: str | None = None) -> None:
        if self.is_terminal():
            raise ValueError(
                f"step attempt {self.step_name!r}#{self.attempt_no} is terminal")
        if result is not None:
            self.backend_result = result
        self.outcome = outcome
        self.failure_class = failure_class
        if verified_facts:
            self.verified_facts.update(verified_facts)
        self.artifact = artifact
        self.finished_at = _now()

    def cancel(self, reason: str) -> None:
        if self.is_terminal():
            return
        self.outcome = StepOutcome.CANCELLED
        self.finished_at = _now()

    def is_terminal(self) -> bool:
        return self.outcome is not None

    def to_step_result(self) -> StepResult:
        result = self.backend_result
        return StepResult(
            step_name=self.step_name,
            attempt_no=self.attempt_no,
            outcome=self.outcome or StepOutcome.UNVERIFIABLE,
            exit_code=None if result is None else result.exit_code,
            timed_out=False if result is None else result.timed_out,
            failure_class=self.failure_class,
            verified_facts=dict(self.verified_facts),
            artifact=self.artifact,
            backend_name="" if result is None else result.backend_name,
            invocation_no=self.invocation_no,
            is_replay=self.is_replay,
            duration_seconds=(0.0 if result is None
                              else result.duration_seconds),
            wrote_workspace=False if result is None else result.wrote_workspace,
            started_at=self.started_at,
            finished_at=self.finished_at,
        )

    def to_record(self) -> "StepAttemptRecord":
        result = self.backend_result
        return StepAttemptRecord(
            step_name=self.step_name,
            attempt_no=self.attempt_no,
            invocation_no=self.invocation_no,
            is_replay=self.is_replay,
            outcome=None if self.outcome is None else self.outcome.value,
            exit_code=None if result is None else result.exit_code,
            timed_out=False if result is None else result.timed_out,
            duration_seconds=0.0 if result is None else result.duration_seconds,
            wrote_workspace=False if result is None else result.wrote_workspace,
            backend_name="" if result is None else result.backend_name,
            failure_class=self.failure_class,
            verified_facts=dict(self.verified_facts),
            artifact=self.artifact,
            started_at=self.started_at,
            finished_at=self.finished_at,
        )


@dataclass(frozen=True)
class StepAttemptRecord:
    """Immutable, checkpointable form of one step attempt (complete or not)."""

    step_name: str
    attempt_no: int
    invocation_no: int = 0
    is_replay: bool = False
    outcome: str | None = None
    exit_code: int | None = None
    timed_out: bool = False
    duration_seconds: float = 0.0
    wrote_workspace: bool = False
    backend_name: str = ""
    failure_class: str | None = None
    verified_facts: Mapping[str, str] = field(default_factory=dict)
    artifact: str | None = None
    started_at: str = ""
    finished_at: str = ""

    def to_dict(self) -> dict:
        return {
            "step_name": self.step_name,
            "attempt_no": self.attempt_no,
            "invocation_no": self.invocation_no,
            "is_replay": self.is_replay,
            "outcome": self.outcome,
            "exit_code": self.exit_code,
            "timed_out": self.timed_out,
            "duration_seconds": self.duration_seconds,
            "wrote_workspace": self.wrote_workspace,
            "backend_name": self.backend_name,
            "failure_class": self.failure_class,
            "verified_facts": dict(self.verified_facts),
            "artifact": self.artifact,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
        }

    @classmethod
    def from_dict(cls, raw: Mapping) -> "StepAttemptRecord":
        return cls(
            step_name=str(raw.get("step_name") or ""),
            attempt_no=int(raw.get("attempt_no") or 0),
            invocation_no=int(raw.get("invocation_no") or 0),
            is_replay=bool(raw.get("is_replay", False)),
            outcome=raw.get("outcome"),
            exit_code=raw.get("exit_code"),
            timed_out=bool(raw.get("timed_out", False)),
            duration_seconds=float(raw.get("duration_seconds") or 0.0),
            wrote_workspace=bool(raw.get("wrote_workspace", False)),
            backend_name=str(raw.get("backend_name") or ""),
            failure_class=raw.get("failure_class"),
            verified_facts=dict(raw.get("verified_facts") or {}),
            artifact=raw.get("artifact"),
            started_at=str(raw.get("started_at") or ""),
            finished_at=str(raw.get("finished_at") or ""),
        )

    def backend_result(self) -> BackendResult | None:
        if (self.backend_name == "" and self.exit_code is None
                and not self.timed_out and not self.duration_seconds
                and not self.wrote_workspace):
            return None
        return BackendResult(
            exit_code=self.exit_code,
            duration_seconds=self.duration_seconds,
            timed_out=self.timed_out,
            wrote_workspace=self.wrote_workspace,
            backend_name=self.backend_name,
        )

    def to_step_result(self) -> StepResult:
        return StepResult(
            step_name=self.step_name,
            attempt_no=self.attempt_no,
            outcome=StepOutcome(self.outcome) if self.outcome else None,
            exit_code=self.exit_code,
            timed_out=self.timed_out,
            failure_class=self.failure_class,
            verified_facts=dict(self.verified_facts),
            artifact=self.artifact,
            backend_name=self.backend_name,
            invocation_no=self.invocation_no,
            is_replay=self.is_replay,
            duration_seconds=self.duration_seconds,
            wrote_workspace=self.wrote_workspace,
            started_at=self.started_at,
            finished_at=self.finished_at,
        )


@dataclass(frozen=True)
class RunSnapshot:
    """Immutable projection of a ``Run`` for orchestration and views."""

    run_id: str
    subject: str = ""
    pipeline: str = ""
    status: RunStatus = RunStatus.PENDING
    attempt: int = 1
    max_attempts: int = 1
    failed: bool = False
    step_attempts: tuple[StepAttemptRecord, ...] = ()
    step_results: tuple[StepResult, ...] = ()
    verdicts: Mapping[str, str | None] = field(default_factory=dict)
    artifacts: Mapping[str, str] = field(default_factory=dict)
    verified_state: Mapping[str, str] = field(default_factory=dict)
    brief_hashes: Mapping[str, str] = field(default_factory=dict)
    brief_retries: Mapping[str, int] = field(default_factory=dict)
    verdict_retry_counts: Mapping[str, int] = field(default_factory=dict)
    notes: tuple[str, ...] = ()
    mechanical_notes: tuple[str, ...] = ()
    failure_class: str | None = None
    failed_step: str | None = None
    retry_target: str | None = None
    outcome: str | None = None
    resume_target: str | None = None
    resume_prefix: tuple[str, ...] = ()
    commit_allowed: bool = False
    state_dir: str = ""
    tooling_paths: tuple[str, ...] = ()
    fanout: Mapping[str, str] = field(default_factory=dict)
    started_at: str = ""
    finished_at: str = ""
    extra: Mapping[str, object] = field(default_factory=dict)


class Run:
    """The run aggregate root: lifecycle and attempt bookkeeping only."""

    def __init__(self) -> None:
        self.run_id: RunIdentity | None = None
        self.subject = ""
        self.pipeline = ""
        self.status = RunStatus.PENDING
        self.attempt = 1
        self.max_attempts = 1
        self.failed = False
        self.step_attempts: list[StepAttempt] = []
        self.verdicts: dict[str, str | None] = {}
        self.artifacts: dict[str, str] = {}
        self.verified_state: dict[str, str] = {}
        self.brief_hashes: dict[str, str] = {}
        self.brief_retries: dict[str, int] = {}
        self.verdict_retry_counts: dict[str, int] = {}
        self.notes: list[str] = []
        self.mechanical_notes: list[str] = []
        self.failure_class: str | None = None
        self.failed_step: str | None = None
        self.retry_target: str | None = None
        self.outcome: str | None = None
        self.resume_target: str | None = None
        self.resume_prefix: list[str] = []
        self.commit_allowed = False
        self.state_dir = ""
        self.tooling_paths: list[str] = []
        self.fanout: dict[str, str] = {}
        self.started_at = ""
        self.finished_at = ""
        self._step_counters: dict[str, int] = {}
        self._invocations = 0
        self._extra: dict[str, object] = {}
        self.session: object | None = None

    @classmethod
    def start(cls, subject: str, pipeline: str, max_attempts: int, *,
              run_id: str | None = None) -> "Run":
        if max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        run = cls()
        identity = run_id or "run-" + hashlib.sha256(
            f"{subject}:{pipeline}:{_now()}".encode()).hexdigest()[:12]
        run.run_id = RunIdentity(identity)
        run.subject = subject
        run.pipeline = pipeline
        run.max_attempts = max_attempts
        run.attempt = 1
        run.started_at = _now()
        return run

    def _require_started(self) -> None:
        if self.run_id is None:
            raise ValueError("run has not been started")

    def attach_session(self, session: object) -> None:
        """Record the run-scoped backend session on the aggregate.

        The engine entry point opens and drives the session; the aggregate only
        holds its run-scoped handle (one per run, never a per-step global).
        """
        self._require_started()
        self.session = session

    def _require_active(self) -> None:
        if self.status.terminal:
            raise ValueError(
                f"run {self.run_id} is terminal ({self.status.value}); "
                "no new step attempt allowed")

    def begin_step(self, step_name: str, *, is_replay: bool = False) -> StepAttempt:
        self._require_started()
        self._require_active()
        next_no = self._step_counters.get(step_name, 0) + 1
        if any(a.step_name == step_name and a.attempt_no == next_no
               for a in self.step_attempts):
            raise ValueError(
                f"duplicate step attempt {step_name!r}#{next_no}")
        self._step_counters[step_name] = next_no
        self._invocations += 1
        attempt = StepAttempt(
            step_name=step_name,
            attempt_no=next_no,
            invocation_no=self._invocations,
            is_replay=is_replay,
        )
        self.step_attempts.append(attempt)
        if self.status is RunStatus.PENDING:
            self.status = RunStatus.RUNNING
        return attempt

    def record_step_result(self, result: StepAttempt) -> None:
        self._require_started()
        if result not in self.step_attempts:
            raise ValueError(
                f"step attempt {result.step_name!r}#{result.attempt_no} "
                "does not belong to this run")
        if result.outcome is None:
            raise ValueError("cannot record an incomplete step attempt")
        if result.artifact is not None:
            self.artifacts[result.step_name] = result.artifact
        if result.verified_facts:
            self.verified_state.update(result.verified_facts)
        if result.outcome is StepOutcome.CANCELLED and not self.status.terminal:
            self.status = RunStatus.CANCELLED
            self.outcome = RunStatus.CANCELLED.value
            self.finished_at = _now()

    def record_verdict(self, step_name: str, verdict: str | None) -> None:
        self._require_started()
        self.verdicts[step_name] = verdict

    def request_retry(self, target: str) -> None:
        self._require_started()
        self.retry_target = target

    def fail(self, step_name: str | None = None,
             failure_class: str | None = None) -> None:
        self._require_started()
        self.status = RunStatus.FAILED
        self.failed = True
        self.outcome = RunStatus.FAILED.value
        self.failed_step = step_name
        self.failure_class = failure_class
        self.finished_at = _now()

    def succeed(self) -> None:
        self._require_started()
        if self.status.terminal:
            raise ValueError(
                f"run {self.run_id} is already terminal ({self.status.value})")
        self.status = RunStatus.SUCCEEDED
        self.outcome = RunStatus.SUCCEEDED.value
        self.finished_at = _now()

    def cancel(self, reason: str) -> None:
        if self.status.terminal:
            return
        self.status = RunStatus.CANCELLED
        self.outcome = RunStatus.CANCELLED.value
        for attempt in self.step_attempts:
            attempt.cancel(reason)
        self.finished_at = _now()

    def to_checkpoint_state(self) -> dict:
        from .projection import loop_state_from_run_snapshot
        return loop_state_from_run_snapshot(self.snapshot())

    @classmethod
    def from_checkpoint_state(cls, state: Mapping) -> "Run":
        from .projection import run_snapshot_from_loop_state
        snapshot = run_snapshot_from_loop_state(state)
        return cls._from_snapshot(snapshot)

    @classmethod
    def resume_from(cls, checkpoint: Mapping | None, *,
                    entry_point: str | None = None) -> "Run":
        if checkpoint is None:
            raise ValueError(
                "cannot resume: no v2 checkpoint state supplied")
        run = cls.from_checkpoint_state(checkpoint)
        run.resume_target = entry_point
        run.resume_prefix = list(
            checkpoint.get("resume_prefix") or [])
        run.status = RunStatus.RUNNING
        return run

    @classmethod
    def _from_snapshot(cls, snapshot: RunSnapshot) -> "Run":
        run = cls()
        run.run_id = RunIdentity(snapshot.run_id)
        run.subject = snapshot.subject
        run.pipeline = snapshot.pipeline
        run.status = snapshot.status
        run.attempt = snapshot.attempt
        run.max_attempts = snapshot.max_attempts
        run.failed = snapshot.failed
        run.verdicts = dict(snapshot.verdicts)
        run.artifacts = dict(snapshot.artifacts)
        run.verified_state = dict(snapshot.verified_state)
        run.brief_hashes = dict(snapshot.brief_hashes)
        run.brief_retries = dict(snapshot.brief_retries)
        run.verdict_retry_counts = dict(snapshot.verdict_retry_counts)
        run.notes = list(snapshot.notes)
        run.mechanical_notes = list(snapshot.mechanical_notes)
        run.failure_class = snapshot.failure_class
        run.failed_step = snapshot.failed_step
        run.retry_target = snapshot.retry_target
        run.outcome = snapshot.outcome
        run.resume_target = snapshot.resume_target
        run.resume_prefix = list(snapshot.resume_prefix)
        run.commit_allowed = snapshot.commit_allowed
        run.state_dir = snapshot.state_dir
        run.tooling_paths = list(snapshot.tooling_paths)
        run.fanout = dict(snapshot.fanout)
        run.started_at = snapshot.started_at
        run.finished_at = snapshot.finished_at
        run._extra = dict(snapshot.extra)
        # The checkpoint carrier is step_attempts; older v2 checkpoints only
        # carry completed step_results, so fall back to those.
        records = list(snapshot.step_attempts)
        if not records:
            records = [StepAttemptRecord(
                step_name=r.step_name,
                attempt_no=r.attempt_no,
                invocation_no=r.invocation_no,
                is_replay=r.is_replay,
                outcome=r.outcome.value,
                exit_code=r.exit_code,
                timed_out=r.timed_out,
                duration_seconds=r.duration_seconds,
                wrote_workspace=r.wrote_workspace,
                backend_name=r.backend_name,
                failure_class=r.failure_class,
                verified_facts=dict(r.verified_facts),
                artifact=r.artifact,
                started_at=r.started_at,
                finished_at=r.finished_at,
            ) for r in snapshot.step_results]
        for record in records:
            outcome = (StepOutcome(record.outcome)
                       if record.outcome is not None else None)
            attempt = StepAttempt(
                step_name=record.step_name,
                attempt_no=record.attempt_no,
                invocation_no=record.invocation_no,
                is_replay=record.is_replay,
                outcome=outcome,
                backend_result=record.backend_result(),
                failure_class=record.failure_class,
                verified_facts=dict(record.verified_facts),
                artifact=record.artifact,
                started_at=record.started_at,
                finished_at=record.finished_at,
            )
            run.step_attempts.append(attempt)
            run._step_counters[record.step_name] = max(
                run._step_counters.get(record.step_name, 0), record.attempt_no)
            run._invocations = max(run._invocations, record.invocation_no)
        return run

    @classmethod
    def hydrate_from_state(cls, state: Mapping, *,
                           live: "Run | None" = None) -> "Run":
        """Rebuild the terminal run from the final state, without ever losing
        a field the projection carries. A live run's attempt list is overlaid
        on top of the checkpoint's record."""
        run = cls.from_checkpoint_state(state)
        if live is not None:
            run.step_attempts = list(live.step_attempts)
            run._step_counters = dict(live._step_counters)
            run._invocations = max(live._invocations, run._invocations)
            if live.session is not None:
                run.session = live.session
        return run

    def snapshot(self, *, include_extra: bool = True) -> RunSnapshot:
        return RunSnapshot(
            run_id=str(self.run_id) if self.run_id else "",
            subject=self.subject,
            pipeline=self.pipeline,
            status=self.status,
            attempt=self.attempt,
            max_attempts=self.max_attempts,
            failed=self.failed,
            step_attempts=tuple(a.to_record() for a in self.step_attempts),
            step_results=tuple(a.to_step_result() for a in self.step_attempts
                               if a.outcome is not None),
            verdicts=dict(self.verdicts),
            artifacts=dict(self.artifacts),
            verified_state=dict(self.verified_state),
            brief_hashes=dict(self.brief_hashes),
            brief_retries=dict(self.brief_retries),
            verdict_retry_counts=dict(self.verdict_retry_counts),
            notes=tuple(self.notes),
            mechanical_notes=tuple(self.mechanical_notes),
            failure_class=self.failure_class,
            failed_step=self.failed_step,
            retry_target=self.retry_target,
            outcome=self.outcome,
            resume_target=self.resume_target,
            resume_prefix=tuple(self.resume_prefix),
            commit_allowed=self.commit_allowed,
            state_dir=self.state_dir,
            tooling_paths=tuple(self.tooling_paths),
            fanout=dict(self.fanout),
            started_at=self.started_at,
            finished_at=self.finished_at,
            extra=dict(self._extra) if include_extra else {},
        )

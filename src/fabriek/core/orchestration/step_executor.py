"""One execution path for every sandbox-executed step.

Agent, brief, command, and sandbox-action stage nodes all call this service so
they share the same provision-and-execute sequence. It contains no routing
rule: it calls the active session, normalizes the backend result, and owns the
single mechanical step-outcome rule that the stage recorder applies. The stage
node still decides routing, retries, and verdict policy.
"""

from __future__ import annotations

from collections.abc import Mapping

from fabriek.core.backend import (
    BackendResult,
    BackendSession,
    ExecutionRequest,
)
from fabriek.core.run import StepAttempt, StepOutcome, StepResult


def outcome_from_update(
        step_name: str,
        update: Mapping) -> tuple[StepOutcome, str | None, str | None]:
    """Classify a stage update into the aggregate's step outcome.

    This is the single authoritative rule: production stage recording and
    the tests both call it. A failed verified fact (the host-side commit
    action) counts as FAILED, never PASSED, and an unverifiable or
    environment-failure verdict is UNVERIFIABLE, never PASSED.
    """
    failure_class = update.get("failure_class")
    if update.get("failed"):
        return StepOutcome.FAILED, failure_class, None
    verdict = (update.get("step_verdicts") or {}).get(step_name)
    if verdict == "fail":
        return StepOutcome.FAILED, failure_class, None
    if verdict in ("unverifiable", "env"):
        return StepOutcome.UNVERIFIABLE, failure_class, None
    verified = update.get("verified_state") or {}
    for key in (step_name, "commit"):
        fact = verified.get(key)
        if isinstance(fact, str) and fact.startswith("failed:"):
            return StepOutcome.FAILED, failure_class, None
    if verdict is None and (
            update.get("retry_target")
            or any(int(v) > 0 for v in
                   (update.get("verdict_retry_counts") or {}).values())):
        return StepOutcome.UNVERIFIABLE, failure_class, None
    artifact = (update.get("artifacts") or {}).get(step_name)
    return StepOutcome.PASSED, failure_class, artifact


class StepExecutor:
    """Call a live backend session for one prepared step."""

    async def provision(self, session: BackendSession, setup_cmd: str | None,
                        env: Mapping[str, str] | None = None) -> None:
        if not setup_cmd:
            return
        # Provision is a lifecycle method gated only on whether setup work
        # exists; it is not an advertised capability.
        await session.provision(setup_cmd, env or {})

    async def execute(self, session: BackendSession,
                      request: ExecutionRequest) -> BackendResult:
        return await session.execute(request)

    def to_step_result(self, step_name: str, result: BackendResult,
                       attempt: StepAttempt) -> StepResult:
        attempt.backend_result = result
        return StepResult(
            step_name=step_name,
            attempt_no=attempt.attempt_no,
            outcome=attempt.outcome or StepOutcome.UNVERIFIABLE,
            exit_code=result.exit_code,
            timed_out=result.timed_out,
            failure_class=attempt.failure_class,
            verified_facts=dict(attempt.verified_facts),
            artifact=attempt.artifact,
            backend_name=result.backend_name,
            invocation_no=attempt.invocation_no,
            is_replay=attempt.is_replay,
            duration_seconds=result.duration_seconds,
            wrote_workspace=result.wrote_workspace,
            started_at=attempt.started_at,
            finished_at=attempt.finished_at,
        )

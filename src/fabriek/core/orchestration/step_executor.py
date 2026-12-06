"""One execution path for every sandbox-executed step.

Agent, brief, command, and sandbox-action stage nodes all call this service so
they share the same provision-and-execute sequence. It contains no business
rule: it calls the active session, normalizes the backend result, and computes
the mechanical step outcome from execution facts. The stage node still decides
routing, retries, and verdict policy.
"""

from __future__ import annotations

from collections.abc import Mapping

from fabriek.core.backend import (
    BackendResult,
    BackendSession,
    ExecutionRequest,
)
from fabriek.core.run import StepAttempt, StepOutcome, StepResult


def compute_outcome(result: BackendResult, *, cancelled: bool = False,
                    verdict: str | None = None,
                    has_verdict: bool = False,
                    retry_target: str | None = None) -> StepOutcome:
    """Derive the step outcome from execution facts and the verdict decision.

    ``PASSED`` only under the approved conditions: exit code 0, no timeout, no
    unresolved retry target, and either no verdict or a pass/unverifiable one.

    A configured but missing/ambiguous verdict yields ``UNVERIFIABLE``, which is
    never ``PASSED``; the stage layer's existing retry path treats it as an
    unclear attempt (the safe, non-passing outcome required by the algorithm).
    """
    if cancelled:
        return StepOutcome.CANCELLED
    if result.timed_out or result.exit_code != 0:
        return StepOutcome.FAILED
    if retry_target is not None:
        return StepOutcome.FAILED
    if has_verdict:
        if verdict in ("pass", "unverifiable"):
            return StepOutcome.PASSED
        if verdict == "fail":
            return StepOutcome.FAILED
        return StepOutcome.UNVERIFIABLE
    return StepOutcome.PASSED


class StepExecutor:
    """Call a live backend session for one prepared step."""

    async def provision(self, session: BackendSession, setup_cmd: str | None,
                        env: Mapping[str, str] | None = None) -> None:
        if not setup_cmd:
            return
        caps = getattr(session, "backend_capabilities", None)
        if caps is not None and not caps.provision:
            raise ValueError("backend does not support provisioning")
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

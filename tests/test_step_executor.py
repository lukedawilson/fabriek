"""Unit-7: shared StepExecutor and step outcome invariants."""

from __future__ import annotations

import asyncio

import pytest

from fabriek.core.backend import BackendResult, ExecutionRequest
from fabriek.core.orchestration import StepExecutor, outcome_from_update
from fabriek.core.run import StepAttempt, StepOutcome


class _Session:
    backend_name = "fake"
    backend_capabilities = None

    def __init__(self) -> None:
        self.provisioned: list[tuple[str, dict]] = []
        self.executed: list[ExecutionRequest] = []

    async def provision(self, command, env):
        self.provisioned.append((command, dict(env)))

    async def execute(self, request):
        self.executed.append(request)
        return BackendResult(exit_code=0, stdout="ok", backend_name="fake")


def test_provision_noop_without_setup():
    executor = StepExecutor()
    session = _Session()
    asyncio.run(executor.provision(session, None))
    assert session.provisioned == []


def test_provision_and_execute_go_through_the_session():
    executor = StepExecutor()
    session = _Session()
    asyncio.run(executor.provision(session, "make setup", {"A": "1"}))
    result = asyncio.run(executor.execute(
        session, ExecutionRequest(command="pytest")))
    assert session.provisioned == [("make setup", {"A": "1"})]
    assert session.executed[0].command == "pytest"
    assert result.exit_code == 0


def test_to_step_result_uses_attempt_identity_and_records_backend_result():
    executor = StepExecutor()
    attempt = StepAttempt(step_name="test", attempt_no=2,
                          outcome=StepOutcome.PASSED)
    result = executor.to_step_result(
        "test", BackendResult(exit_code=0, backend_name="fake"), attempt)
    assert result.step_name == "test" and result.attempt_no == 2
    assert result.backend_name == "fake"
    assert attempt.backend_result is not None


def _update(*, verdict=None, failed=False, retry_target=None,
            verified=None, artifacts=None, failure_class=None,
            verdict_retry_counts=None):
    return {
        "failed": failed,
        "failure_class": failure_class,
        "step_verdicts": {} if verdict is None else {"test": verdict},
        "verified_state": dict(verified or {}),
        "artifacts": dict(artifacts or {}),
        "retry_target": retry_target,
        "verdict_retry_counts": dict(verdict_retry_counts or {}),
    }


@pytest.mark.parametrize(
    "verdict,expected",
    [
        (None, StepOutcome.PASSED),
        ("pass", StepOutcome.PASSED),
        ("unverifiable", StepOutcome.UNVERIFIABLE),
        ("env", StepOutcome.UNVERIFIABLE),
        ("fail", StepOutcome.FAILED),
    ],
)
def test_the_single_production_verdict_rule(verdict, expected):
    outcome, _failure_class, _artifact = outcome_from_update(
        "test", _update(verdict=verdict))
    assert outcome is expected


def test_failed_flag_wins_over_a_pass_verdict():
    outcome, failure_class, _artifact = outcome_from_update(
        "test", _update(verdict="pass", failed=True,
                        failure_class="ActionError"))
    assert outcome is StepOutcome.FAILED
    assert failure_class == "ActionError"


def test_a_failed_verified_fact_never_passes():
    outcome, _failure_class, _artifact = outcome_from_update(
        "test", _update(verdict="pass",
                        verified={"commit": "failed: nothing to commit"}))
    assert outcome is StepOutcome.FAILED


def test_unresolved_retry_target_never_passes():
    outcome, _failure_class, _artifact = outcome_from_update(
        "test", _update(retry_target="dev"))
    assert outcome is StepOutcome.UNVERIFIABLE


def test_verdict_retry_update_is_unverifiable_without_retry_target():
    outcome, failure_class, artifact = outcome_from_update(
        "test", _update(verdict_retry_counts={"test": 1}))
    assert outcome is StepOutcome.UNVERIFIABLE
    assert failure_class is None
    assert artifact is None


def test_zero_retry_count_does_not_mark_unverifiable():
    outcome, _failure_class, _artifact = outcome_from_update(
        "test", _update(verdict_retry_counts={"test": 0}))
    assert outcome is StepOutcome.PASSED


def test_terminal_update_with_reset_count_keeps_its_outcome():
    passed, _, _ = outcome_from_update(
        "test", _update(verdict="pass", verdict_retry_counts={"test": 0}))
    failed, _, _ = outcome_from_update(
        "test", _update(verdict="fail", verdict_retry_counts={"test": 0}))
    assert passed is StepOutcome.PASSED
    assert failed is StepOutcome.FAILED


def test_artifact_and_failure_class_flow_through():
    outcome, failure_class, artifact = outcome_from_update(
        "test", _update(verdict="pass", artifacts={"test": "report.md"},
                        failure_class=None))
    assert outcome is StepOutcome.PASSED
    assert failure_class is None
    assert artifact == "report.md"

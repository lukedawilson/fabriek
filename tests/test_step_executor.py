"""Unit-7: shared StepExecutor and step outcome invariants."""

from __future__ import annotations

import asyncio

import pytest

from fabriek.core.backend import BackendResult, ExecutionRequest
from fabriek.core.orchestration import StepExecutor, compute_outcome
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


@pytest.mark.parametrize(
    "kwargs,expected",
    [
        ({"exit_code": 0}, StepOutcome.PASSED),
        ({"exit_code": 1}, StepOutcome.FAILED),
        ({"exit_code": 0, "timed_out": True}, StepOutcome.FAILED),
        ({"exit_code": None}, StepOutcome.FAILED),
    ],
)
def test_outcome_from_exit_and_timeout(kwargs, expected):
    assert compute_outcome(BackendResult(**kwargs)) is expected


def test_cancelled_is_always_cancelled():
    assert compute_outcome(
        BackendResult(exit_code=0), cancelled=True) is StepOutcome.CANCELLED


def test_verdict_gate():
    ok = BackendResult(exit_code=0)
    assert compute_outcome(ok, has_verdict=True,
                           verdict="pass") is StepOutcome.PASSED
    assert compute_outcome(ok, has_verdict=True,
                           verdict="unverifiable") is StepOutcome.PASSED
    assert compute_outcome(ok, has_verdict=True,
                           verdict="fail") is StepOutcome.FAILED
    assert compute_outcome(ok, has_verdict=True,
                           verdict=None) is StepOutcome.UNVERIFIABLE


def test_unresolved_retry_target_never_passes():
    assert compute_outcome(BackendResult(exit_code=0),
                           retry_target="dev") is StepOutcome.FAILED


def test_never_passed_for_nonzero_even_with_pass_verdict():
    assert compute_outcome(BackendResult(exit_code=1), has_verdict=True,
                           verdict="pass") is StepOutcome.FAILED

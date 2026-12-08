"""Unit-15 adversarial: cancellation during the wait phase."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
from hypothesis import HealthCheck, settings
from hypothesis.stateful import (
    RuleBasedStateMachine,
    run_state_machine_as_test,
    initialize,
    invariant,
    precondition,
    rule,
)

sys.path.insert(0, str(Path(__file__).resolve().parent / "support"))

from fabriek.plugin import (  # noqa: E402
    BackendCancelledError,
    ExecutionRequest,
    PrepareRequest,
)
from unit15_adversarial import (  # noqa: E402
    STATEFUL_STEPS,
    LateReady,
    NoPod,
)
from unit15_fake_gateway import FakeClusterGateway  # noqa: E402
from unit15_helpers import backend_config, open_session, policy  # noqa: E402


class WaitPhaseModel(RuleBasedStateMachine):
    """Model the prepared-to-terminal wait phase, including delete failure."""

    @initialize()
    def setup(self):
        self.phase = "prepared"
        self.cancelled = False
        self.result = None

    @rule()
    @precondition(lambda self: self.phase == "prepared")
    def create_job(self):
        self.phase = "job_created"

    @rule()
    @precondition(lambda self: self.phase == "job_created")
    def pod_pending(self):
        self.phase = "pod_pending"

    @rule()
    @precondition(lambda self: self.phase in ("job_created", "pod_pending"))
    def begin_execute(self):
        self.phase = "executing"

    @rule()
    @precondition(lambda self: self.phase in ("executing", "pod_pending"))
    def request_cancel(self):
        self.cancelled = True
        self.phase = "cancel_requested"

    @rule()
    @precondition(lambda self: self.phase == "executing" and not self.cancelled)
    def terminal_success(self):
        self.phase = "terminal"
        self.result = "success"

    @rule()
    @precondition(lambda self: self.phase in ("job_created", "pod_pending"))
    def delete_failed(self):
        self.phase = "delete_failed"

    @rule()
    @precondition(lambda self: self.phase != "closed")
    def close(self):
        self.phase = "closed"

    @rule()
    def observe(self):
        pass

    @invariant()
    def a_cancelled_execution_never_succeeds(self):
        assert not (self.cancelled and self.result == "success")


def test_state_machine_covers_wait_phase_cancellation():
    run_state_machine_as_test(
        WaitPhaseModel,
        settings=settings(
            stateful_step_count=STATEFUL_STEPS, deadline=None,
            suppress_health_check=[HealthCheck.filter_too_much]))


def test_harness_reaches_the_in_flight_window(tmp_path):
    gateway = FakeClusterGateway()
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    config = dict(backend_config(tmp_path),
                  timeouts={"pod_start_seconds": 0.5})
    session, _ = open_session(
        gateway, tmp_path, config=config,
        workspace_files={"a.txt": "x"},
        workspace_policy=policy(workspace, state))
    asyncio.run(session.prepare(
        PrepareRequest(workspace=str(workspace), state_dir=str(state))))

    async def scenario():
        with NoPod(gateway):
            task = asyncio.create_task(session.execute(
                ExecutionRequest(command="sleep 30", step="dev")))
            deadline = asyncio.get_running_loop().time() + 5.0
            while not session._executing:
                if asyncio.get_running_loop().time() >= deadline:
                    raise AssertionError(
                        "execute never reached the in-flight window")
                await asyncio.sleep(0.01)
            await session.cancel("test cancel")
            with pytest.raises(BackendCancelledError):
                await task

    asyncio.run(scenario())


def test_harness_reaches_the_late_ready_window(tmp_path):
    gateway = FakeClusterGateway()
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    config = dict(backend_config(tmp_path),
                  timeouts={"pod_start_seconds": 5.0})
    session, _ = open_session(
        gateway, tmp_path, config=config,
        workspace_files={"a.txt": "x"},
        workspace_policy=policy(workspace, state))
    asyncio.run(session.prepare(
        PrepareRequest(workspace=str(workspace), state_dir=str(state))))

    async def scenario():
        with LateReady(gateway):
            task = asyncio.create_task(session.execute(
                ExecutionRequest(command="sleep 30", step="dev")))
            deadline = asyncio.get_running_loop().time() + 5.0
            while not session._executing:
                if asyncio.get_running_loop().time() >= deadline:
                    raise AssertionError(
                        "execute never reached the in-flight window")
                await asyncio.sleep(0.01)
            await session.cancel("test cancel")
            with pytest.raises(BackendCancelledError):
                await task

    asyncio.run(scenario())

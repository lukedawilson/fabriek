"""Unit-15 adversarial: cancellation during the wait phase."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "support"))

from fabriek.plugin import (  # noqa: E402
    BackendCancelledError,
    ExecutionRequest,
    PrepareRequest,
)
from unit15_adversarial import LateReady, NoPod  # noqa: E402
from unit15_fake_gateway import FakeClusterGateway  # noqa: E402
from unit15_helpers import backend_config, open_session, policy  # noqa: E402


# The real-session harness tests below are the cancellation proof. A model-only
# invariant was removed because it could not fail: every field it checked was
# assigned by the model itself.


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

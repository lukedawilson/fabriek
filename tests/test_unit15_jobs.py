"""Unit-15: one Job per prepared execution and terminal fact mapping."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "support"))

from fabriek.plugin import (  # noqa: E402
    BackendCancelledError,
    BackendExecutionError,
    ExecutionRequest,
    PrepareRequest,
)
from unit15_fake_gateway import FakeClusterGateway  # noqa: E402
from unit15_helpers import open_session, policy  # noqa: E402

_STEPS = {"dev": {"mounts": [{"path": ".", "mode": "rw"}]}}


def _prepared_session(tmp_path, gateway):
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    session, _ = open_session(
        gateway, tmp_path, workspace_files={"a.txt": "x"},
        workspace_policy=policy(workspace, state, steps=_STEPS))
    asyncio.run(session.prepare(
        PrepareRequest(workspace=str(workspace), state_dir=str(state))))
    return session, workspace


def test_execute_before_prepare_fails(tmp_path):
    gateway = FakeClusterGateway()
    session, _ = open_session(gateway, tmp_path,
                              workspace_policy=policy(tmp_path / "workspace",
                                                      tmp_path / "state"))
    with pytest.raises(BackendExecutionError):
        asyncio.run(session.execute(ExecutionRequest(command="true", step="dev")))


def test_successful_execution_returns_facts_and_one_new_job(tmp_path):
    gateway = FakeClusterGateway()
    session, _ = _prepared_session(tmp_path, gateway)
    before = len(gateway.jobs)
    result = asyncio.run(session.execute(
        ExecutionRequest(command="printf conformance-ok", step="dev")))
    assert result.exit_code == 0
    assert "conformance-ok" in result.stdout
    assert result.backend_name == "kubernetes"
    assert result.wrote_workspace is True
    assert len(gateway.jobs) == before + 1


def test_nonzero_exit_is_a_result_not_an_exception(tmp_path):
    gateway = FakeClusterGateway()
    session, _ = _prepared_session(tmp_path, gateway)
    result = asyncio.run(session.execute(
        ExecutionRequest(command="false", step="dev")))
    assert result.succeeded() is False
    assert result.exit_code != 0


def test_deadline_returns_a_timeout_result(tmp_path):
    gateway = FakeClusterGateway()
    session, _ = _prepared_session(tmp_path, gateway)
    result = asyncio.run(session.execute(
        ExecutionRequest(command="sleep 30", step="dev", timeout=1)))
    assert result.timed_out is True
    assert result.exit_code is None
    assert result.succeeded() is False


def test_cancellation_raises_and_never_reports_success(tmp_path):
    gateway = FakeClusterGateway()
    session, _ = _prepared_session(tmp_path, gateway)

    async def scenario():
        task = asyncio.create_task(session.execute(
            ExecutionRequest(command="sleep 30", step="dev", timeout=25)))
        await asyncio.sleep(0.1)
        await session.cancel("test")
        await asyncio.wait_for(task, timeout=5)

    with pytest.raises(BackendCancelledError):
        asyncio.run(scenario())
    assert session.status == "prepared"


def test_no_declaration_step_reports_no_workspace_write(tmp_path):
    gateway = FakeClusterGateway()
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    session, _ = open_session(
        gateway, tmp_path, workspace_files={"a.txt": "x"},
        workspace_policy=policy(workspace, state, steps={}))
    asyncio.run(session.prepare(
        PrepareRequest(workspace=str(workspace), state_dir=str(state))))
    result = asyncio.run(session.execute(
        ExecutionRequest(command="printf conformance-ok", step="dev")))
    assert result.wrote_workspace is False


def test_a_broken_log_stream_fails_the_session_loudly(tmp_path):
    gateway = FakeClusterGateway()
    session, _ = _prepared_session(tmp_path, gateway)

    def broken_log(*args, **kwargs):
        raise RuntimeError("the log stream broke")
        yield ""  # pragma: no cover - makes this a generator

    gateway.read_pod_log = broken_log
    with pytest.raises(BackendExecutionError):
        asyncio.run(session.execute(
            ExecutionRequest(command="printf conformance-ok", step="dev")))

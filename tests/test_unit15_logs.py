"""Unit-15: ordered, retained, mandatory log stream."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "support"))

from fabriek.plugin import ExecutionRequest, PrepareRequest  # noqa: E402
from unit15_fake_gateway import FakeClusterGateway  # noqa: E402
from unit15_helpers import open_session, policy  # noqa: E402


def test_stream_is_ordered_and_retained_through_a_run(tmp_path):
    gateway = FakeClusterGateway()
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    session, _ = open_session(
        gateway, tmp_path, workspace_files={"a.txt": "x"},
        workspace_policy=policy(workspace, state))
    events = []

    async def scenario():
        task = asyncio.create_task(_drain(session, events))
        await session.prepare(
            PrepareRequest(workspace=str(workspace), state_dir=str(state)))
        await session.execute(ExecutionRequest(command="printf conformance-ok",
                                               step="conformance"))
        await session.close()
        await task

    asyncio.run(scenario())
    sequences = [event.sequence for event in events]
    assert sequences == sorted(sequences)
    assert len(set(sequences)) == len(sequences)
    assert any("prepare" in event.message for event in events)
    assert any("job" in event.message for event in events)


async def _drain(session, events):
    async for event in session.logs():
        events.append(event)


def test_redaction_removes_step_env_values():
    from fabriek_kubernetes.execution.logs import LogStreamer

    logs = LogStreamer()
    logs.redact(["s3cret-value"])
    event = logs.emit("token is s3cret-value")
    assert "s3cret-value" not in event.message
    assert "<redacted>" in event.message


def test_fail_surfaces_the_error_on_the_stream():
    from fabriek_kubernetes.execution.logs import LogStreamer
    from fabriek.plugin import BackendExecutionError

    logs = LogStreamer()
    logs.fail(BackendExecutionError("broken stream"))
    logs.finish()

    async def read():
        collected = []
        async for event in logs.stream():
            collected.append(event)
        return collected

    try:
        asyncio.run(read())
    except BackendExecutionError as error:
        assert "broken stream" in str(error)
    else:  # pragma: no cover
        raise AssertionError("a failed stream must raise")


def test_a_terminal_job_with_zero_lines_returns_empty_stdout(tmp_path):
    gateway = FakeClusterGateway()
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    session, _ = open_session(
        gateway, tmp_path, workspace_files={"a.txt": "x"},
        workspace_policy=policy(workspace, state))
    asyncio.run(session.prepare(
        PrepareRequest(workspace=str(workspace), state_dir=str(state))))
    original = gateway.create_job

    def silence(manifest):
        original(manifest)
        name = manifest["metadata"]["name"]
        gateway.jobs[("fabriek", name)].log_lines = []

    gateway.create_job = silence
    result = asyncio.run(session.execute(
        ExecutionRequest(command="printf conformance-ok", step="conformance")))
    assert result.exit_code == 0
    assert result.stdout == ""


def test_overlapping_secrets_are_redacted_longest_first():
    from fabriek_kubernetes.execution.logs import LogStreamer

    for values in (["abc", "abcdef-secret"], ["abcdef-secret", "abc"]):
        logs = LogStreamer()
        logs.redact(values)
        event = logs.emit("value abcdef-secret and abc")
        assert "abcdef-secret" not in event.message
        assert "def-secret" not in event.message
        assert "abc" not in event.message
        assert event.message == "value <redacted> and <redacted>"


def test_a_later_registration_does_not_rewrite_a_retained_event():
    from fabriek_kubernetes.execution.logs import LogStreamer

    logs = LogStreamer()
    first = logs.emit("value abcdef-secret")
    logs.redact(["abcdef-secret"])
    second = logs.emit("value abcdef-secret")
    assert first.message == "value abcdef-secret"
    assert second.message == "value <redacted>"
    assert [event.message for event in logs.retained()] == [
        first.message, second.message]

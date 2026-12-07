"""Unit-14: the bundled local backend plugin, end to end."""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

import pytest

from fabriek.core.backend import BackendOpenRequest, ExecutionRequest, PrepareRequest
from fabriek.engine.compose import build_backend_registry, select_backend
from fabriek.engine.graph import run_pipeline
from fabriek.engine.registry import Registry, load_extensions
from fabriek.plugin import run_conformance
from fabriek.plugins.local import (
    LocalBackendExtension,
    LocalBackendProvider,
    LocalBackendSession,
)


def _request(tmp_path: Path) -> BackendOpenRequest:
    return BackendOpenRequest(run_id="r1", workspace=str(tmp_path),
                              state_dir=str(tmp_path))


def test_extension_registers_and_selects_through_the_real_path(tmp_path):
    registry = Registry()
    load_extensions(["fabriek.plugins.local:LocalBackendExtension"], registry,
                    extensions_dir=tmp_path,
                    workspace=tmp_path / "workspace")
    built = build_backend_registry(
        registry.backend_providers,
        descriptors=registry.backend_descriptors)
    assert "local" in built.names()
    provider = select_backend(built, "local")
    assert isinstance(provider, LocalBackendProvider)
    descriptor = built.descriptor("local")
    assert descriptor.api_version == 1
    assert descriptor.capabilities.workspace_export is True


def test_session_executes_a_real_short_command_and_streams_logs(tmp_path):
    provider = LocalBackendProvider()
    session = provider.open(_request(tmp_path))
    assert isinstance(session, LocalBackendSession)
    prepared = asyncio.run(
        session.prepare(PrepareRequest(str(tmp_path), str(tmp_path))))
    assert Path(prepared.root).is_dir()
    result = asyncio.run(
        session.execute(ExecutionRequest(command="printf local-ok")))
    try:
        assert result.exit_code == 0
        assert result.stdout == "local-ok"
        assert result.backend_name == "local"
        events = asyncio.run(_drain(session))
        assert events
        assert [e.sequence for e in events] == sorted(
            e.sequence for e in events)
        assert all(e.sequence > 0 for e in events)
    finally:
        asyncio.run(session.close())
    assert session._root is None


async def _drain(session):
    return [event async for event in session.logs()]


def test_cancellation_is_bounded(tmp_path):
    provider = LocalBackendProvider()
    session = provider.open(_request(tmp_path))
    asyncio.run(session.prepare(PrepareRequest(str(tmp_path), str(tmp_path))))

    async def scenario():
        from fabriek.plugin import ExecutionRequest

        task = asyncio.create_task(session.execute(
            ExecutionRequest(command="sleep 30", timeout=25.0)))
        await asyncio.sleep(0.05)
        await session.cancel("test")
        return await asyncio.wait_for(task, timeout=8)

    try:
        result = asyncio.run(scenario())
        assert result.exit_code != 0 or result.timed_out
    finally:
        asyncio.run(session.close())


def test_prepare_uses_the_run_workspace_and_close_keeps_it(tmp_path):
    (tmp_path / "keep.txt").write_text("operator data")
    provider = LocalBackendProvider()
    session = provider.open(_request(tmp_path))
    prepared = asyncio.run(
        session.prepare(PrepareRequest(str(tmp_path), str(tmp_path))))
    assert Path(prepared.root).resolve() == tmp_path.resolve()
    asyncio.run(session.close())
    # A local run executes in the operator workspace; close must not delete it.
    assert (tmp_path / "keep.txt").read_text() == "operator data"


def test_prepare_rejects_a_missing_workspace(tmp_path):
    from fabriek.plugin import BackendError

    provider = LocalBackendProvider()
    session = provider.open(_request(tmp_path / "missing"))
    try:
        with pytest.raises(BackendError, match="does not exist"):
            asyncio.run(session.prepare(
                PrepareRequest(str(tmp_path / "missing"), str(tmp_path))))
    finally:
        asyncio.run(session.close())


def test_local_provider_passes_conformance():
    result = run_conformance(LocalBackendProvider())
    assert result.passed, result.failures
    names = {check.name for check in result.checks}
    assert {"registration", "version", "capabilities", "prepare", "execute",
            "log_stream", "export", "cancel", "close"} <= names


def test_extension_is_importable_by_pipeline_ref():
    assert LocalBackendExtension().name == "local"


LOCAL_PIPELINE = """\
name: local-run
llm:
  model: openai/deepseek-flash
  base_url: https://api.deepseek.com
  api_key_env: TEST_LLM_KEY
state_dir: .pr
max_attempts: 2
agents_dir: sdk_agents
deps_policy: open
extensions: [fabriek.plugins.local:LocalBackendExtension]
steps:
  - name: run
    command: printf local-output > local-out.txt
    on_pass: success
"""


def test_local_backend_run_writes_into_the_workspace(tmp_path, monkeypatch):
    """A real run through the production entry point with ``--backend local``
    must materialise command output in the operator workspace, not a throwaway
    temp directory."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pipeline.yaml").write_text(LOCAL_PIPELINE)
    monkeypatch.chdir(repo)
    monkeypatch.setenv("TEST_LLM_KEY", "sk-test")
    args = argparse.Namespace(plan=None, resume=None, max_attempts=None,
                              no_viz=True, backend="local")

    ok, attempts = run_pipeline("pipeline.yaml", args)

    assert (ok, attempts) == (True, 1)
    assert (repo / "local-out.txt").read_text().strip() == "local-output"


def test_execution_honors_a_relative_cwd(tmp_path):
    subdir = tmp_path / "sub"
    subdir.mkdir()
    provider = LocalBackendProvider()
    session = provider.open(_request(tmp_path))
    asyncio.run(session.prepare(PrepareRequest(str(tmp_path), str(tmp_path))))
    try:
        result = asyncio.run(session.execute(ExecutionRequest(
            command="pwd", cwd="sub")))
        assert result.exit_code == 0
        assert Path(result.stdout.strip()).resolve() == subdir.resolve()
    finally:
        asyncio.run(session.close())


def test_cancel_kills_a_sigterm_resistant_process(tmp_path):
    provider = LocalBackendProvider()
    session = provider.open(_request(tmp_path))
    asyncio.run(session.prepare(PrepareRequest(str(tmp_path), str(tmp_path))))

    async def scenario():
        task = asyncio.create_task(session.execute(ExecutionRequest(
            command="trap '' TERM; sleep 30", timeout=25.0)))
        await asyncio.sleep(0.2)
        await session.cancel("test")
        return await asyncio.wait_for(task, timeout=8)

    try:
        result = asyncio.run(scenario())
        assert result.exit_code != 0 or result.timed_out
    finally:
        asyncio.run(session.close())


def test_close_stops_an_active_process(tmp_path):
    provider = LocalBackendProvider()
    session = provider.open(_request(tmp_path))
    asyncio.run(session.prepare(PrepareRequest(str(tmp_path), str(tmp_path))))

    async def scenario():
        task = asyncio.create_task(session.execute(ExecutionRequest(
            command="sleep 30", timeout=25.0)))
        await asyncio.sleep(0.1)
        await session.close()
        return await asyncio.wait_for(task, timeout=8)

    result = asyncio.run(scenario())
    assert result.exit_code != 0 or result.timed_out

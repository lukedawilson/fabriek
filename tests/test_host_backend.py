"""Unit-7: test-only host backend through the real registry/factory."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from fabriek.core.backend import (
    BackendOpenRequest,
    BackendRegistry,
    ExecutionRequest,
    ExportRequest,
    PrepareRequest,
)
from fabriek.engine.compose import build_backend_registry
from tests.support.host_backend import (
    HostProcessBackendProvider,
    HostProcessBackendSession,
)


def _request(workspace: Path) -> BackendOpenRequest:
    return BackendOpenRequest(run_id="r1", workspace=str(workspace),
                              state_dir=str(workspace))


def _session(workspace: Path) -> HostProcessBackendSession:
    session = HostProcessBackendProvider().open(_request(workspace))
    asyncio.run(session.prepare(
        PrepareRequest(str(workspace), str(workspace))))
    return session


def test_registration_and_selection_through_real_registry(tmp_path):
    registry = build_backend_registry([HostProcessBackendProvider()])
    assert "host" in registry.names()
    session = registry.open("host", _request(tmp_path))
    assert isinstance(session, HostProcessBackendSession)


def test_session_lifecycle_prepare_provision_execute_export_close(tmp_path):
    session = _session(tmp_path)
    try:
        asyncio.run(session.provision("printf setup > setup.txt", {}))
        assert (tmp_path / "setup.txt").exists()
        result = asyncio.run(session.execute(
            ExecutionRequest(command="printf hello")))
        assert result.exit_code == 0 and result.stdout == "hello"
        assert result.backend_name == "host"
        report = asyncio.run(session.export(ExportRequest()))
        assert report.exported is True
    finally:
        asyncio.run(session.close())
        assert session._root is None


def test_nonzero_exit_is_reported_not_raised(tmp_path):
    session = _session(tmp_path)
    try:
        result = asyncio.run(session.execute(
            ExecutionRequest(command="exit 3")))
        assert result.exit_code == 3
    finally:
        asyncio.run(session.close())


def test_provision_failure_is_a_typed_backend_error(tmp_path):
    from fabriek.core.backend import BackendError

    session = _session(tmp_path)
    try:
        with pytest.raises(BackendError, match="host provision failed"):
            asyncio.run(session.provision("exit 2", {}))
    finally:
        asyncio.run(session.close())


def test_timeout_is_bounded_and_reported(tmp_path):
    session = _session(tmp_path)
    try:
        result = asyncio.run(session.execute(
            ExecutionRequest(command="sleep 5", timeout=0.2)))
        assert result.timed_out is True
        assert result.exit_code is None
    finally:
        asyncio.run(session.close())


def test_timeout_kills_a_process_that_ignores_sigterm(tmp_path):
    session = _session(tmp_path)

    async def bounded_execute():
        return await asyncio.wait_for(
            session.execute(ExecutionRequest(
                command="trap '' TERM; sleep 10", timeout=0.2)),
            timeout=8)

    try:
        result = asyncio.run(bounded_execute())
        assert result.timed_out is True
        assert result.exit_code is None
    finally:
        asyncio.run(session.close())


def test_close_is_idempotent_and_cancel_cleanup(tmp_path):
    session = _session(tmp_path)
    asyncio.run(session.cancel("ctrl+c"))
    asyncio.run(session.close())
    asyncio.run(session.close())


def test_host_backend_is_not_selected_by_default():
    registry: BackendRegistry = build_backend_registry()
    assert "host" not in registry.names()
    with pytest.raises(ValueError):
        registry.get("host")

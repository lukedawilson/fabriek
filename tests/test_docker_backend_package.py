"""Unit-7: container backend adapter over the shared async contract."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from fabriek.backends.docker import DockerBackendProvider, DockerBackendSession
from fabriek.core.backend import (
    BackendOpenRequest,
    BackendSession,
    ExecutionRequest,
    ExportRequest,
    PrepareRequest,
)


class _FakeSandbox:
    export_root = "/tmp/export"

    def __init__(self) -> None:
        self.provisioned: list[tuple[str, dict]] = []
        self.runs: list[object] = []
        self.closed = 0
        self.cancelled: list[str] = []

    def provision(self, command, env):
        self.provisioned.append((command, dict(env)))

    def run(self, request):
        self.runs.append(request)
        return SimpleNamespace(exit_code=0, stdout="ok", stderr="",
                               duration_seconds=0.2, backend="docker",
                               timed_out=False, wrote_workspace=True)

    def cancel(self, reason):
        self.cancelled.append(reason)

    def close(self):
        self.closed += 1


def _open_request() -> BackendOpenRequest:
    return BackendOpenRequest(run_id="r1", workspace="/w", state_dir="/s")


def test_provider_opens_a_core_session():
    provider = DockerBackendProvider(sandbox_factory=lambda req: _FakeSandbox())
    assert provider.name == "docker"
    assert provider.capabilities.execute is True
    session = provider.open(_open_request())
    assert isinstance(session, DockerBackendSession)
    assert isinstance(session, BackendSession)


def test_session_lifecycle_returns_execution_facts():
    sandbox = _FakeSandbox()
    provider = DockerBackendProvider(sandbox_factory=lambda req: sandbox)
    session = provider.open(_open_request())
    prepared = asyncio.run(session.prepare(PrepareRequest("/w", "/s")))
    assert prepared.root == "/tmp/export"
    asyncio.run(session.provision("make setup", {"A": "1"}))
    result = asyncio.run(session.execute(ExecutionRequest(command="pytest")))
    assert result.exit_code == 0 and result.backend_name == "docker"
    assert result.wrote_workspace is True
    assert sandbox.provisioned == [("make setup", {"A": "1"})]
    report = asyncio.run(session.export(ExportRequest()))
    assert report.exported is False


def test_cancel_and_close_are_idempotent():
    sandbox = _FakeSandbox()
    provider = DockerBackendProvider(sandbox_factory=lambda req: sandbox)
    session = provider.open(_open_request())
    asyncio.run(session.prepare(PrepareRequest("/w", "/s")))
    asyncio.run(session.cancel("ctrl+c"))
    asyncio.run(session.cancel("again"))
    asyncio.run(session.close())
    asyncio.run(session.close())
    assert sandbox.cancelled == ["ctrl+c"]
    assert sandbox.closed == 1

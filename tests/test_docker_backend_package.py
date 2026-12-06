"""Unit-7: peer container backend adapter over the shared async contract."""

from __future__ import annotations

import asyncio
import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from fabriek.backends.docker import DockerBackendProvider, DockerBackendSession
from fabriek.backends.docker import provider as provider_module
from fabriek.core.backend import (
    BackendError,
    BackendOpenRequest,
    BackendSession,
    ExecutionRequest,
    ExportRequest,
    PrepareRequest,
)
from fabriek.core.execution import SandboxExecutionRequest


class _FakeSandbox:
    def __init__(self, export_root: str, *, wrote: bool = False,
                 exit_code: int = 0) -> None:
        self.export_root = export_root
        self.wrote = wrote
        self.exit_code = exit_code
        self.provisioned: list[tuple[str, dict]] = []
        self.runs: list[object] = []
        self.closed = 0
        self.cancelled: list[str] = []

    def provision(self, command, env):
        self.provisioned.append((command, dict(env)))

    def run(self, request):
        self.runs.append(request)
        return SimpleNamespace(exit_code=self.exit_code, stdout="ok", stderr="",
                               duration_seconds=0.2, backend="docker",
                               timed_out=False, wrote_workspace=self.wrote)

    def cancel(self, reason):
        self.cancelled.append(reason)

    def close(self):
        self.closed += 1


def _open_request() -> BackendOpenRequest:
    return BackendOpenRequest(run_id="run-1", workspace="/w", state_dir="/s")


def _session(monkeypatch, sandbox, tmp_path):
    sandbox.export_root = str(tmp_path)
    provider = DockerBackendProvider()
    monkeypatch.setattr(provider_module, "build_peer_backend",
                        lambda request: sandbox)
    return provider.open(_open_request())


def test_provider_constructs_the_peer_backend(monkeypatch):
    provider = DockerBackendProvider()
    assert provider.name == "docker"
    assert provider.capabilities.execute is True
    sandbox = _FakeSandbox("/tmp/does-not-need-to-exist")
    seen = []
    monkeypatch.setattr(provider_module, "build_peer_backend",
                        lambda request: seen.append(request) or sandbox)
    session = provider.open(_open_request())
    assert isinstance(session, DockerBackendSession)
    assert isinstance(session, BackendSession)
    assert session.sandbox is sandbox
    assert seen[0].run_id == "run-1"


def test_backend_package_does_not_import_engine():
    package = Path(provider_module.__file__).parent
    forbidden = ("fabriek.engine", "fabriek.viz", "fabriek.reporting")
    offenders = []
    for path in package.rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if any(alias.name.startswith(f) or alias.name == f
                           for f in forbidden):
                        offenders.append((path.name, alias.name))
            elif isinstance(node, ast.ImportFrom) and node.module:
                if any(node.module.startswith(f)
                       for f in forbidden):
                    offenders.append((path.name, node.module))
    assert offenders == []


def test_prepare_rejects_a_missing_export(monkeypatch, tmp_path):
    missing = tmp_path / "missing"
    sandbox = _FakeSandbox(str(missing))
    provider = DockerBackendProvider()
    monkeypatch.setattr(provider_module, "build_peer_backend",
                        lambda request: sandbox)
    session = provider.open(_open_request())
    with pytest.raises(BackendError, match="run-1"):
        asyncio.run(session.prepare(PrepareRequest(str(tmp_path), "/s")))


def test_prepare_rejects_an_unmaterialised_export(monkeypatch, tmp_path):
    sandbox = _FakeSandbox(None)
    provider = DockerBackendProvider()
    monkeypatch.setattr(provider_module, "build_peer_backend",
                        lambda request: sandbox)
    session = provider.open(_open_request())
    with pytest.raises(BackendError, match="run-1"):
        asyncio.run(session.prepare(PrepareRequest(str(tmp_path), "/s")))


def test_session_uses_the_payload_or_translates_a_payload_free_request(
        monkeypatch, tmp_path):
    sandbox = _FakeSandbox(str(tmp_path))
    session = _session(monkeypatch, sandbox, tmp_path)
    prepared = object()
    request = ExecutionRequest(command="pytest", payload=prepared)
    asyncio.run(session.execute(request))
    assert sandbox.runs == [prepared]

    plain = ExecutionRequest(command="pytest -q", cwd="/w",
                             env={"A": "B"}, timeout=5.0, network=True)
    asyncio.run(session.execute(plain))
    translated = sandbox.runs[1]
    assert isinstance(translated, SandboxExecutionRequest)
    assert translated.argv == ["pytest", "-q"]
    assert translated.cwd == "/w"
    assert translated.env == {"A": "B"}
    assert translated.timeout == 5.0
    assert translated.network is True


def test_export_reports_written_read_only_and_zero_execution_runs(monkeypatch, tmp_path):
    written = _FakeSandbox(str(tmp_path), wrote=True)
    session = _session(monkeypatch, written, tmp_path)
    asyncio.run(session.execute(ExecutionRequest(command="pytest")))
    assert asyncio.run(session.export(ExportRequest())).exported is True

    readonly = _FakeSandbox(str(tmp_path), wrote=False)
    session = _session(monkeypatch, readonly, tmp_path)
    asyncio.run(session.execute(ExecutionRequest(command="pytest")))
    report = asyncio.run(session.export(ExportRequest()))
    assert report.exported is False and "read-only" in report.detail

    zero = _FakeSandbox(str(tmp_path), wrote=False)
    session = _session(monkeypatch, zero, tmp_path)
    report = asyncio.run(session.export(ExportRequest()))
    assert report.exported is False and "no executions" in report.detail


def test_cancel_delegates_to_the_peer_backend(monkeypatch, tmp_path):
    sandbox = _FakeSandbox(str(tmp_path))
    session = _session(monkeypatch, sandbox, tmp_path)
    asyncio.run(session.prepare(PrepareRequest(str(tmp_path), "/s")))
    asyncio.run(session.cancel("ctrl+c"))
    asyncio.run(session.cancel("again"))
    asyncio.run(session.close())
    asyncio.run(session.close())
    assert sandbox.cancelled == ["ctrl+c"]
    assert sandbox.closed == 1

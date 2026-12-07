"""Unit-7: peer container backend adapter over the shared async contract."""

from __future__ import annotations

import asyncio
import ast
import threading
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
from fabriek.engine.compose import LiveBackendSession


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
    assert provider.capabilities.workspace_export is True
    assert provider.api_version == 1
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
    asyncio.run(session.prepare(PrepareRequest(str(tmp_path), "/s")))
    asyncio.run(session.execute(ExecutionRequest(command="pytest")))
    assert asyncio.run(session.export(ExportRequest())).exported is True

    readonly = _FakeSandbox(str(tmp_path), wrote=False)
    session = _session(monkeypatch, readonly, tmp_path)
    asyncio.run(session.prepare(PrepareRequest(str(tmp_path), "/s")))
    asyncio.run(session.execute(ExecutionRequest(command="pytest")))
    report = asyncio.run(session.export(ExportRequest()))
    assert report.exported is False and "read-only" in report.detail

    zero = _FakeSandbox(str(tmp_path), wrote=False)
    session = _session(monkeypatch, zero, tmp_path)
    report = asyncio.run(session.export(ExportRequest()))
    assert report.exported is False and "no executions" in report.detail


def test_live_session_before_host_action_uses_the_docker_export_report(
        monkeypatch, tmp_path):
    sandbox = _FakeSandbox(str(tmp_path), wrote=False)
    session = _session(monkeypatch, sandbox, tmp_path)
    asyncio.run(session.prepare(PrepareRequest(str(tmp_path), "/s")))
    asyncio.run(session.execute(ExecutionRequest(command="pytest")))
    runs_before = len(sandbox.runs)

    live = LiveBackendSession(session)

    assert live.before_host_action() is None
    assert session.status == "exported"
    assert len(sandbox.runs) == runs_before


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


def test_cancel_reaches_the_peer_while_a_provision_is_in_flight(
        monkeypatch, tmp_path):
    """A long provision runs in a worker thread; session.cancel must reach the
    peer's cancel so the provision container can be stopped instead of holding
    the worker until its timeout."""
    started = threading.Event()
    stopped = threading.Event()

    class _SlowProvisionSandbox(_FakeSandbox):
        def provision(self, command, env):
            self.provisioned.append((command, dict(env)))
            started.set()
            assert stopped.wait(timeout=5)

        def cancel(self, reason):
            super().cancel(reason)
            stopped.set()

    sandbox = _SlowProvisionSandbox(str(tmp_path))
    session = _session(monkeypatch, sandbox, tmp_path)

    async def scenario():
        task = asyncio.create_task(session.provision("make setup", {"A": "1"}))
        assert await asyncio.to_thread(started.wait, 5)
        await session.cancel("ctrl+c")
        await task

    asyncio.run(scenario())
    assert sandbox.provisioned == [("make setup", {"A": "1"})]
    assert sandbox.cancelled == ["ctrl+c"]


def test_prepare_establishes_the_export_root_for_payload_free_execution(
        monkeypatch, tmp_path):
    """A payload-free request resolves its container cwd against the prepared
    export root, which is what the container mounts - never the host checkout
    path, which is not mounted."""
    export = tmp_path / "prepared-export"
    export.mkdir()
    sandbox = _FakeSandbox(str(export))
    provider = DockerBackendProvider()
    monkeypatch.setattr(provider_module, "build_peer_backend",
                        lambda request: sandbox)
    open_request = BackendOpenRequest(run_id="run-1",
                                      workspace="/host/checkout",
                                      state_dir="/s")
    session = provider.open(open_request)
    prepared = asyncio.run(session.prepare(
        PrepareRequest("/host/checkout", "/s")))
    assert prepared.root == str(export)

    asyncio.run(session.execute(ExecutionRequest(command="pytest -q")))
    asyncio.run(session.execute(
        ExecutionRequest(command="pytest -q", cwd="src")))
    asyncio.run(session.execute(
        ExecutionRequest(command="pytest -q", cwd="/container/absolute")))

    assert sandbox.runs[0].cwd == str(export)
    assert sandbox.runs[1].cwd == str(export / "src")
    assert sandbox.runs[2].cwd == "/container/absolute"
    assert all("/host/checkout" not in run.cwd for run in sandbox.runs)


def test_payload_free_relative_cwd_requires_a_prepared_export(
        monkeypatch, tmp_path):
    """Without prepare there is no known container-side root; resolving to the
    host checkout would execute outside the mounted export, so fail loudly."""
    sandbox = _FakeSandbox(str(tmp_path))
    session = _session(monkeypatch, sandbox, tmp_path)
    with pytest.raises(BackendError, match="prepare"):
        asyncio.run(session.execute(ExecutionRequest(command="pytest")))
    assert sandbox.runs == []

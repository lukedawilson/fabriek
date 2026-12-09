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


# ---------------------------------------------------------------------------
# 093: run identity threading + per-session resource identity
# ---------------------------------------------------------------------------

import importlib
import json
import os
import re
import subprocess
import sys
import threading
from types import SimpleNamespace

from fabriek.core.execution.egress_policy import EgressPolicy
from fabriek.core.execution.mounts import MountSet

_backend_module = importlib.import_module("fabriek.backends." + "docker.backend")
DockerBackend = _backend_module.DockerBackend
CONTAINER_REGISTRY = _backend_module.CONTAINER_REGISTRY
container_profile_key = _backend_module.container_profile_key
process_start = _backend_module.process_start
reap_orphaned_containers = _backend_module.reap_orphaned_containers
_file_lock = _backend_module._file_lock

MIN_YAML = """\
name: mini
llm:
  model: openai/deepseek-flash
  base_url: https://api.deepseek.com
  api_key_env: TEST_LLM_KEY
state_dir: .pr
max_attempts: 2
agents_dir: sdk_agents
deps_policy: open
steps:
  - name: run
    command: printf ok
    on_pass: success
"""


class _RecordingRunner:
    """Scripted CommandRunner: returns a generic running container result."""

    def __init__(self):
        self.calls: list[list[str]] = []

    def run(self, argv, *, timeout=None, check=False, input=None):
        self.calls.append(argv)
        return SimpleNamespace(exit_code=0, stdout="true", stderr="")


def _new_backend(tmp_path, runner, *, run_id=None, network=False):
    return DockerBackend(
        image="img@sha256:abc", workspace=str(tmp_path / "ws"),
        iso_state_dir=str(tmp_path / "state"),
        profile=_backend_module.EffectiveProfile(
            True, True, True, True, True, "img", "4g", 2.0),
        runner=runner, network=network, run_id=run_id)


def _flag(payload, flag):
    return payload[payload.index(flag) + 1]


def _run_payloads(runner):
    return [call for call in runner.calls if call[:2] == ["docker", "run"]]


def _write(state, entries):
    path = Path(state) / CONTAINER_REGISTRY
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(entry) + "\n" for entry in entries))


def _read(state):
    path = Path(state) / CONTAINER_REGISTRY
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text().splitlines()
            if line.strip()]


def test_build_peer_backend_passes_the_open_request_run_id(tmp_path,
                                                           monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    pipeline = repo / "pipeline.yaml"
    pipeline.write_text(MIN_YAML)
    captured = {}

    def fake(cfg, *, workspace, state_dir, run_id=None):
        captured["run_id"] = run_id
        return object()

    monkeypatch.setattr(_backend_module, "startup_sandbox", fake)
    request = BackendOpenRequest(
        run_id="run-1", workspace=str(repo), state_dir=str(tmp_path / "state"),
        metadata={"pipeline_path": str(pipeline)})
    provider_module.build_peer_backend(request)
    assert captured["run_id"] == "run-1"


def test_backend_uses_a_supplied_run_id(tmp_path):
    runner = _RecordingRunner()
    backend = _new_backend(tmp_path, runner, run_id="run-1", network=True)
    backend._export_root = str(tmp_path / "export")
    backend.create_execution_container()

    assert backend._run_id == "run-1"
    assert re.fullmatch(r"[0-9a-f]{32}", backend._resource_id)
    assert backend._resource_id != "run-1"
    for value in (backend._container, backend._network_container,
                  backend._run_net, backend._provision_container,
                  str(backend._egress_events_path)):
        assert backend._resource_id in value

    network = [c for c in runner.calls if c[:3] == ["docker", "network", "create"]]
    assert network
    assert "fabriek.run=run-1" in network[0]
    assert backend._run_net in network[0]

    exec_payload = _run_payloads(runner)[0]
    assert "fabriek.run=run-1" in exec_payload
    assert _flag(exec_payload, "--name") == backend._container


def test_profile_proxy_and_provision_names_use_the_resource_id(tmp_path,
                                                               monkeypatch):
    runner = _RecordingRunner()
    backend = _new_backend(tmp_path, runner, run_id="run-1")
    backend._export_root = str(tmp_path / "export")
    key = container_profile_key(MountSet(), EgressPolicy())

    backend._start_profile((key, False), MountSet(), EgressPolicy(), False)
    legacy = _run_payloads(runner)[-1]
    legacy_name = f"{backend._resource_id}-exec-{key[:16]}"
    assert _flag(legacy, "--name") == legacy_name

    seen = {}

    def fake_proxy(name, policy, dial_rewrites=None):
        seen["name"] = name
        return "10.0.0.2"

    monkeypatch.setattr(backend, "_start_proxy_container", fake_proxy)
    backend._start_profile((key, True), MountSet(), EgressPolicy(), True)
    networked_name = f"{backend._resource_id}-exec-{key[:16]}-net"
    networked = [c for c in _run_payloads(runner) if networked_name in c][-1]
    assert _flag(networked, "--name") == networked_name
    assert seen["name"] == f"{backend._resource_id}-proxy-{key[:16]}"

    backend.provision("echo hi")
    provision = [c for c in _run_payloads(runner) if "--rm" in c][-1]
    assert _flag(provision, "--name") == backend._provision_container
    assert backend._resource_id in _flag(provision, "--name")


def test_base_export_payload_uses_the_resource_id(tmp_path):
    runner = _RecordingRunner()
    backend = _new_backend(tmp_path, runner, run_id="run-1")
    backend._export_root = str(tmp_path / "export")
    backend._create_base_export_container()

    payload = _run_payloads(runner)[-1]
    assert _flag(payload, "--name") == backend._container
    assert "fabriek.run=run-1" in payload


def test_two_sessions_with_the_same_run_id_use_distinct_resource_names(
        tmp_path):
    runner_a = _RecordingRunner()
    runner_b = _RecordingRunner()
    backend_a = _new_backend(tmp_path / "a", runner_a, run_id="run-1")
    backend_b = _new_backend(tmp_path / "b", runner_b, run_id="run-1")

    assert backend_a._run_id == backend_b._run_id == "run-1"
    for attr in ("_resource_id", "_container", "_network_container",
                 "_run_net", "_provision_container"):
        assert getattr(backend_a, attr) != getattr(backend_b, attr), attr
    assert backend_a._egress_events_path != backend_b._egress_events_path

    backend_a._export_root = str(tmp_path / "a" / "export")
    backend_b._export_root = str(tmp_path / "b" / "export")
    backend_a._create_base_export_container()
    backend_b._create_base_export_container()
    assert "fabriek.run=run-1" in _run_payloads(runner_a)[-1]
    assert "fabriek.run=run-1" in _run_payloads(runner_b)[-1]


def test_backend_without_a_run_id_keeps_a_random_fallback(tmp_path):
    backend = _new_backend(tmp_path, _RecordingRunner())
    assert re.fullmatch(r"[0-9a-f]{32}", backend._run_id)
    assert backend._resource_id == backend._run_id


def test_reaping_a_dead_session_does_not_remove_a_live_sessions_resources(
        tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    dead_name = "a" * 32 + "-exec"
    live_name = "b" * 32 + "-exec"
    _write(state, [
        {"run_id": "run-1", "resource_id": "1" * 32, "name": dead_name,
         "pid": dead.pid, "process_start": None, "created_at": "now"},
        {"run_id": "run-1", "resource_id": "2" * 32, "name": live_name,
         "pid": os.getpid(), "process_start": process_start(os.getpid()),
         "created_at": "now"},
    ])

    runner = _RecordingRunner()
    reaped = reap_orphaned_containers(state, runner)

    assert reaped == [dead_name]
    assert ["docker", "rm", "-f", dead_name] in runner.calls
    assert not any(live_name in call for call in runner.calls)
    assert [entry["name"] for entry in _read(state)] == [live_name]


def test_verify_and_prune_registry_does_not_prune_another_sessions_entries(
        tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    backend = _new_backend(tmp_path, _RecordingRunner(), run_id="run-1")
    own_name = "a" * 32 + "-exec"
    other_name = "b" * 32 + "-exec"
    _write(state, [
        {"run_id": "run-1", "resource_id": backend._resource_id,
         "name": own_name},
        {"run_id": "run-1", "resource_id": "f" * 32, "name": other_name},
    ])

    backend._verify_and_prune_registry()

    assert [entry["name"] for entry in _read(state)] == [other_name]


def test_verify_and_prune_registry_keeps_a_legacy_entry_without_resource_id(
        tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    backend = _new_backend(tmp_path, _RecordingRunner(), run_id="run-1")
    legacy = {"run_id": "run-1", "name": "c" * 32 + "-exec"}
    _write(state, [legacy])

    backend._verify_and_prune_registry()

    assert _read(state) == [legacy]


def test_verify_and_prune_registry_waits_for_the_registry_lock(tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    backend = _new_backend(tmp_path, _RecordingRunner(), run_id="run-1")
    entry = {"run_id": "run-1", "resource_id": backend._resource_id,
             "name": "d" * 32 + "-exec"}
    _write(state, [entry])
    registry = state / CONTAINER_REGISTRY

    done = threading.Event()
    errors = []

    def worker():
        try:
            backend._verify_and_prune_registry()
        except BaseException as exc:  # surfaced below
            errors.append(exc)
        finally:
            done.set()

    with _file_lock(registry):
        thread = threading.Thread(target=worker)
        thread.start()
        assert not done.wait(timeout=0.5)
        assert thread.is_alive()
        assert _read(state) == [entry]

    assert done.wait(timeout=5)
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert errors == []
    assert _read(state) == []

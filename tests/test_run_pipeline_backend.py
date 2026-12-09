"""Unit-7: the production run path selects a backend through the real
registry, opens one run-scoped session, and drives its lifecycle.

No engine sandbox startup is monkeypatched: the host backend is selected by
name through ``build_backend_registry`` and the shared stage path executes the
command through it.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from fabriek.core.backend import (
    BackendAuthenticationError,
    BackendCapabilities,
    BackendExecutionError,
)
from fabriek.core.config import load_config
from fabriek.engine.graph import _run_pipeline, run_pipeline
from fabriek.engine.registry import Registry
from tests.support.host_backend import HostProcessBackendProvider

HOST_YAML = """\
name: host-seam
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
    command: printf ok > host-out.txt
    on_pass: success
"""


MARKED_ACTION_YAML = """\
name: pre-host-action
llm:
  model: openai/deepseek-flash
  base_url: https://api.deepseek.com
  api_key_env: TEST_LLM_KEY
state_dir: .pr
max_attempts: 2
agents_dir: sdk_agents
deps_policy: open
steps:
  - name: mark
    action: mark
    on_pass: success
"""


class _RecordingSession:
    """Delegates to the real host session while counting lifecycle calls."""

    backend_name = "host"
    backend_capabilities = BackendCapabilities()

    def __init__(self, inner):
        self._inner = inner
        self.prepares = 0
        self.executes = 0
        self.exports = 0
        self.closes = 0
        self.commands: list[str] = []

    @property
    def root(self) -> str:
        return self._inner.root

    async def prepare(self, request):
        self.prepares += 1
        return await self._inner.prepare(request)

    async def provision(self, command, env):
        return await self._inner.provision(command, env)

    def logs(self):
        return self._inner.logs()

    async def execute(self, request):
        self.executes += 1
        self.commands.append(request.command)
        return await self._inner.execute(request)

    async def export(self, request):
        self.exports += 1
        return await self._inner.export(request)

    async def cancel(self, reason):
        return await self._inner.cancel(reason)

    async def close(self):
        self.closes += 1
        return await self._inner.close()


class _RecordingProvider:
    name = "host"
    api_version = 1
    capabilities = BackendCapabilities()

    def __init__(self):
        self.session: _RecordingSession | None = None
        self.request = None

    def open(self, request):
        self.request = request
        self.session = _RecordingSession(HostProcessBackendProvider().open(request))
        return self.session


def _args(max_attempts=None, resume=None) -> argparse.Namespace:
    return argparse.Namespace(plan=None, resume=resume,
                              max_attempts=max_attempts, no_viz=True)


def _checkpoint_thread(state_dir, thread_id):
    from langgraph.checkpoint.sqlite import SqliteSaver

    from fabriek.engine.graph import CHECKPOINT_DB
    db = Path(state_dir) / CHECKPOINT_DB
    with SqliteSaver.from_conn_string(str(db)) as saver:
        return saver.get_tuple({"configurable": {"thread_id": thread_id}})


def test_run_pipeline_selects_backend_and_drives_one_session(tmp_path,
                                                             monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pipeline.yaml").write_text(HOST_YAML)
    monkeypatch.chdir(repo)
    monkeypatch.setenv("TEST_LLM_KEY", "sk-test")

    provider = _RecordingProvider()
    ok, attempts = run_pipeline("pipeline.yaml", _args(), backend_name="host",
                                backend_providers=[provider])

    assert (ok, attempts) == (True, 1)
    session = provider.session
    assert session is not None
    assert session.prepares == 1
    assert session.executes >= 1
    assert session.exports == 1
    assert session.closes == 1
    assert any("host-out.txt" in command for command in session.commands)


def test_run_pipeline_sends_a_decodable_workspace_policy(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pipeline.yaml").write_text(HOST_YAML)
    monkeypatch.chdir(repo)
    monkeypatch.setenv("TEST_LLM_KEY", "sk-test")

    provider = _RecordingProvider()
    ok, _attempts = run_pipeline("pipeline.yaml", _args(), backend_name="host",
                                 backend_providers=[provider])

    assert ok is True
    request = provider.request
    assert request is not None
    assert request.metadata["pipeline_path"].endswith("pipeline.yaml")
    policy = json.loads(request.metadata["workspace_policy"])
    assert policy["format"] == 1
    assert policy["state_dir"] == request.state_dir
    assert set(policy["steps"]) == {"run"}
    assert policy["write_paths"] == []
    assert ".git" in policy["exclude_paths"]


def test_run_pipeline_wraps_a_workspace_policy_failure_at_open(
        tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pipeline.yaml").write_text(HOST_YAML)
    (repo / ".git").mkdir()
    monkeypatch.chdir(repo)
    monkeypatch.setenv("TEST_LLM_KEY", "sk-test")

    provider = _RecordingProvider()
    with pytest.raises(BackendExecutionError) as excinfo:
        run_pipeline("pipeline.yaml", _args(), backend_name="host",
                     backend_providers=[provider])
    assert "open failed" in str(excinfo.value)
    assert provider.request is None


def _marked_registry(action_events: list[str]) -> Registry:
    registry = Registry()
    registry.add_action("mark",
                        lambda state, params: action_events.append("action") or {},
                        requires_workspace=True)
    registry.seal_host_actions()
    return registry


def test_run_pipeline_wires_the_pre_action_export_before_the_final_export(
        tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pipeline.yaml").write_text(MARKED_ACTION_YAML)
    monkeypatch.chdir(repo)
    monkeypatch.setenv("TEST_LLM_KEY", "sk-test")

    events: list[str] = []
    provider = _RecordingProvider()
    ok, attempts = run_pipeline(
        "pipeline.yaml", _args(), backend_name="host",
        backend_providers=[provider],
        registry=_marked_registry(events))

    assert (ok, attempts) == (True, 1)
    assert events == ["action"]
    session = provider.session
    assert session is not None
    assert session.exports == 2


class _FailingPreActionExportSession(_RecordingSession):
    async def export(self, request):
        self.exports += 1
        if self.exports == 1:
            raise RuntimeError("pre-action export failed")
        return await self._inner.export(request)


class _FailingPreActionExportProvider(_RecordingProvider):
    def open(self, request):
        self.session = _FailingPreActionExportSession(
            HostProcessBackendProvider().open(request))
        return self.session


def test_run_pipeline_fails_when_the_pre_action_export_raises(
        tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pipeline.yaml").write_text(MARKED_ACTION_YAML)
    monkeypatch.chdir(repo)
    monkeypatch.setenv("TEST_LLM_KEY", "sk-test")

    events: list[str] = []
    provider = _FailingPreActionExportProvider()
    ok, _attempts = run_pipeline(
        "pipeline.yaml", _args(max_attempts=1), backend_name="host",
        backend_providers=[provider],
        registry=_marked_registry(events))

    assert ok is False
    assert events == []
    session = provider.session
    assert session is not None
    assert session.exports == 2
    assert session.closes == 1


def test_run_pipeline_bare_sandbox_leaves_the_hook_unset_and_fails_loudly(
        tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pipeline.yaml").write_text(MARKED_ACTION_YAML)
    monkeypatch.chdir(repo)
    monkeypatch.setenv("TEST_LLM_KEY", "sk-test")
    cfg = load_config("pipeline.yaml")
    state_dir = repo / ".pr"
    events: list[str] = []

    ok, _attempts = _run_pipeline(
        cfg, repo, _marked_registry(events), state_dir, 2, _args(), None,
        SimpleNamespace(export_root=None), {}, [], "direct-thread", None)

    assert ok is False
    assert events == []
    checkpoint = _checkpoint_thread(state_dir, "direct-thread")
    assert checkpoint is not None
    assert checkpoint.checkpoint["channel_values"]["thread_id"] == "direct-thread"


def test_run_pipeline_checkpoint_contains_step_attempts(tmp_path, monkeypatch):
    from fabriek.engine import graph as graph_module

    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pipeline.yaml").write_text(HOST_YAML)
    monkeypatch.chdir(repo)
    monkeypatch.setenv("TEST_LLM_KEY", "sk-test")

    captured = {}
    original = graph_module._terminal_run

    def spy(final, live=None):
        captured["final"] = dict(final)
        captured["live"] = live
        return original(final, live)

    monkeypatch.setattr(graph_module, "_terminal_run", spy)
    provider = _RecordingProvider()
    ok, _ = run_pipeline("pipeline.yaml", _args(), backend_name="host",
                         backend_providers=[provider])
    assert ok is True
    records = captured["final"]["step_attempts"]
    assert [r["step_name"] for r in records] == ["run"]
    assert records[0]["outcome"] == "PASSED"
    assert provider.session.exports == 1
    assert provider.session.closes == 1
    assert (repo / ".pr" / "loop-checkpoints-v2.sqlite").exists()


class _NoOptionalCapabilitiesProvider(_RecordingProvider):
    """Declares no export/cancel support; the session itself still claims it."""

    capabilities = BackendCapabilities(workspace_export=False,
                                       cancellation=False)


def test_run_pipeline_gates_finalization_on_provider_capabilities(
        tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pipeline.yaml").write_text(HOST_YAML)
    monkeypatch.chdir(repo)
    monkeypatch.setenv("TEST_LLM_KEY", "sk-test")

    provider = _NoOptionalCapabilitiesProvider()
    ok, attempts = run_pipeline("pipeline.yaml", _args(), backend_name="host",
                                backend_providers=[provider])

    assert (ok, attempts) == (True, 1)
    # Production must gate on the provider's declared capabilities, not on an
    # undocumented attribute carried by the session fake.
    assert provider.session.exports == 0


class _AuthFailProvider:
    """A provider whose open refuses to start without a credential."""

    name = "host"
    api_version = 1
    capabilities = BackendCapabilities()

    def __init__(self) -> None:
        self.opened = 0

    def open(self, request):
        self.opened += 1
        raise BackendAuthenticationError("no credential for host")


def test_run_pipeline_fails_before_execution_on_open_credentials(
        tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pipeline.yaml").write_text(HOST_YAML)
    monkeypatch.chdir(repo)
    monkeypatch.setenv("TEST_LLM_KEY", "sk-test")

    provider = _AuthFailProvider()
    with pytest.raises(BackendAuthenticationError):
        run_pipeline("pipeline.yaml", _args(), backend_name="host",
                     backend_providers=[provider])

    assert provider.opened == 1
    assert not (repo / ".pr" / "loop-checkpoints-v2.sqlite").exists()


class _AuthFailPrepareSession:
    """Opens and streams logs, then refuses prepare without a credential."""

    backend_name = "host"

    def __init__(self) -> None:
        self.executes = 0
        self.closed = 0

    def logs(self):
        return iter(())

    async def prepare(self, request):
        raise BackendAuthenticationError("no credential for host")

    async def provision(self, command, env):
        raise AssertionError("provision must not run without a credential")

    async def execute(self, request):
        self.executes += 1
        raise AssertionError("execute must not run without a credential")

    async def export(self, request):
        raise AssertionError("export must not run on a failed run")

    async def cancel(self, reason):
        return None

    async def close(self):
        self.closed += 1


class _AuthFailPrepareProvider:
    name = "host"
    api_version = 1
    capabilities = BackendCapabilities(workspace_export=False)

    def __init__(self) -> None:
        self.session = _AuthFailPrepareSession()

    def open(self, request):
        return self.session


def test_run_pipeline_fails_before_execute_on_prepare_credentials(
        tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pipeline.yaml").write_text(HOST_YAML)
    monkeypatch.chdir(repo)
    monkeypatch.setenv("TEST_LLM_KEY", "sk-test")

    provider = _AuthFailPrepareProvider()
    with pytest.raises(BackendAuthenticationError):
        run_pipeline("pipeline.yaml", _args(), backend_name="host",
                     backend_providers=[provider])

    assert provider.session.executes == 0
    assert provider.session.closed == 1


class _BoomOpenProvider:
    name = "host"
    api_version = 1
    capabilities = BackendCapabilities()

    def open(self, request):
        raise RuntimeError("socket exploded")


def test_run_pipeline_wraps_provider_open_failure(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pipeline.yaml").write_text(HOST_YAML)
    monkeypatch.chdir(repo)
    monkeypatch.setenv("TEST_LLM_KEY", "sk-test")

    with pytest.raises(BackendExecutionError) as excinfo:
        run_pipeline("pipeline.yaml", _args(), backend_name="host",
                     backend_providers=[_BoomOpenProvider()])
    assert "open failed" in str(excinfo.value)
    assert "socket exploded" in str(excinfo.value)


def _host_repo(tmp_path, monkeypatch, yaml_text=HOST_YAML):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pipeline.yaml").write_text(yaml_text)
    monkeypatch.chdir(repo)
    monkeypatch.setenv("TEST_LLM_KEY", "sk-test")
    return repo


def test_fresh_run_passes_the_checkpoint_thread_id_to_the_backend(
        tmp_path, monkeypatch):
    _host_repo(tmp_path, monkeypatch)
    provider = _RecordingProvider()
    ok, _ = run_pipeline("pipeline.yaml", _args(), backend_name="host",
                         backend_providers=[provider])

    assert ok is True
    request = provider.request
    assert request is not None
    assert len(request.run_id) == 32
    assert _checkpoint_thread(request.state_dir, request.run_id) is not None


def test_resume_passes_the_supplied_thread_id_to_the_backend(tmp_path,
                                                              monkeypatch):
    _host_repo(tmp_path, monkeypatch)
    provider = _RecordingProvider()
    assert run_pipeline("pipeline.yaml", _args(), backend_name="host",
                        backend_providers=[provider])[0] is True
    first = provider.request.run_id

    provider.request = None
    provider.session = None
    assert run_pipeline("pipeline.yaml", _args(resume=first),
                        backend_name="host",
                        backend_providers=[provider])[0] is True

    assert provider.request is not None
    assert provider.request.run_id == first


def test_a_resume_without_a_checkpoint_does_not_open_the_backend(
        tmp_path, monkeypatch):
    repo = _host_repo(tmp_path, monkeypatch)
    provider = _RecordingProvider()

    with pytest.raises(ValueError, match="No checkpoint found"):
        run_pipeline("pipeline.yaml", _args(resume="missing-thread"),
                     backend_name="host", backend_providers=[provider])

    assert provider.request is None
    assert not (repo / ".pr").exists()
    assert not (repo / ".pr" / "loop-checkpoints-v2.sqlite").exists()


def test_a_resume_with_a_state_dir_but_no_checkpoint_does_not_create_the_db(
        tmp_path, monkeypatch):
    repo = _host_repo(tmp_path, monkeypatch)
    (repo / ".pr").mkdir()
    provider = _RecordingProvider()

    with pytest.raises(ValueError, match="No checkpoint found"):
        run_pipeline("pipeline.yaml", _args(resume="missing-thread"),
                     backend_name="host", backend_providers=[provider])

    assert provider.request is None
    assert not (repo / ".pr" / "loop-checkpoints-v2.sqlite").exists()


def test_a_resume_with_an_existing_db_but_unknown_thread_does_not_open_the_backend(
        tmp_path, monkeypatch):
    _host_repo(tmp_path, monkeypatch)
    provider = _RecordingProvider()
    assert run_pipeline("pipeline.yaml", _args(), backend_name="host",
                        backend_providers=[provider])[0] is True

    provider.request = None
    provider.session = None
    with pytest.raises(ValueError, match="No checkpoint found"):
        run_pipeline("pipeline.yaml", _args(resume="missing-thread"),
                     backend_name="host", backend_providers=[provider])

    assert provider.request is None


def test_the_later_unknown_thread_check_remains(tmp_path, monkeypatch):
    repo = _host_repo(tmp_path, monkeypatch)
    provider = _RecordingProvider()
    assert run_pipeline("pipeline.yaml", _args(), backend_name="host",
                        backend_providers=[provider])[0] is True

    cfg = load_config("pipeline.yaml")
    state_dir = repo / ".pr"
    with pytest.raises(ValueError, match="No checkpoint found"):
        _run_pipeline(
            cfg, repo, Registry(), state_dir, 2, _args(resume="missing-thread"),
            None, SimpleNamespace(export_root=None), {}, [], "missing-thread",
            None)

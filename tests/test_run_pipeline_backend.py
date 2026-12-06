"""Unit-7: the production run path selects a backend through the real
registry, opens one run-scoped session, and drives its lifecycle.

No engine sandbox startup is monkeypatched: the host backend is selected by
name through ``build_backend_registry`` and the shared stage path executes the
command through it.
"""

from __future__ import annotations

import argparse

from fabriek.core.backend import BackendCapabilities
from fabriek.engine.graph import run_pipeline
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


class _RecordingSession:
    """Delegates to the real host session while counting lifecycle calls."""

    backend_name = "host"
    backend_capabilities = BackendCapabilities(export=True)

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
    capabilities = BackendCapabilities(export=True)

    def __init__(self):
        self.session: _RecordingSession | None = None

    def open(self, request):
        self.session = _RecordingSession(HostProcessBackendProvider().open(request))
        return self.session


def _args() -> argparse.Namespace:
    return argparse.Namespace(plan=None, resume=None, max_attempts=None,
                              no_viz=True)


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

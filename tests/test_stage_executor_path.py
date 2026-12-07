"""Unit-7: every sandbox stage kind shares StepExecutor, and the host backend
runs a real stage through the real registry and composition path."""

from __future__ import annotations

import asyncio
import os

import pytest
from openhands.sdk import LLM

from fabriek.core.backend import (
    BackendOpenRequest,
    ExecutionRequest,
    PrepareRequest,
)
from fabriek.core.config import PipelineConfig
from fabriek.core.orchestration import StepExecutor
from fabriek.core.run import Run, StepOutcome
from fabriek.engine import compose
from fabriek.engine.compose import build_backend_registry, select_backend
from fabriek.engine.registry import default_registry
from fabriek.engine.stages import Runtime, make_action_node, make_command_node
from tests.support.host_backend import HostProcessBackendProvider


def _cfg(steps):
    return PipelineConfig.model_validate({
        "name": "t", "llm": {"model": "m", "api_key_env": "K"},
        "agents_dir": "agents", "lockfiles": ["uv.lock"], "steps": steps})


def _runtime(tmp_path, sandbox, cfg, hook=None):
    state_dir = tmp_path / ".state"
    state_dir.mkdir(exist_ok=True)
    return Runtime(cfg=cfg, registry=default_registry(),
                   llm=LLM(model="openai/test-model", api_key="sk-test"),
                   agents_dir=tmp_path / "agents", state_dir=state_dir,
                   workspace=tmp_path, sandbox=sandbox,
                   before_host_action=hook,
                   run=Run.start("plan plan.md", "pipeline.yaml", 3,
                                 run_id="r1"))


class _Recorder:
    def __init__(self, real):
        self.real = real
        self.executes = 0
        self.provisions = 0

    async def execute(self, session, request):
        self.executes += 1
        return await self.real.execute(session, request)

    async def provision(self, session, command, env=None):
        self.provisions += 1
        return await self.real.provision(session, command, env)


def _state(**over):
    state = {"subject": "plan plan.md", "docs": {}, "artifacts": {},
             "attempt": 1, "max_attempts": 3, "notes": [], "failed": False,
             "outcome": None, "commit_allowed": False, "step_verdicts": {},
             "retry_target": None, "thread_id": "t1"}
    state.update(over)
    return state


def test_command_stage_routes_through_shared_executor(tmp_path, fake_sandbox,
                                                      monkeypatch):
    cfg = _cfg([{"name": "test", "command": "true", "on_pass": "success"}])
    runtime = _runtime(tmp_path, fake_sandbox, cfg)
    recorder = _Recorder(StepExecutor())

    def _build():
        return recorder

    monkeypatch.setattr(compose, "StepExecutor", _build)
    node = make_command_node(runtime, cfg.steps[0])
    update = node(_state())
    assert update["step_verdicts"]["test"] == "pass"
    assert recorder.executes == 1
    assert fake_sandbox.requests


def test_action_stage_routes_through_shared_executor(tmp_path, fake_sandbox,
                                                     monkeypatch):
    cfg = _cfg([{"name": "act", "action": "consumer", "on_pass": "success"}])
    registry = default_registry()
    registry.add_sandbox_action("consumer", "echo hi")
    runtime = Runtime(cfg=cfg, registry=registry,
                      llm=LLM(model="openai/test-model", api_key="sk-test"),
                      agents_dir=tmp_path / "agents",
                      state_dir=tmp_path / ".state", workspace=tmp_path,
                      sandbox=fake_sandbox,
                      run=Run.start("plan plan.md", "pipeline.yaml", 3,
                                    run_id="r1"))
    (tmp_path / ".state").mkdir(exist_ok=True)
    recorder = _Recorder(StepExecutor())
    monkeypatch.setattr(compose, "StepExecutor", lambda: recorder)
    node = make_action_node(runtime, cfg.steps[0])
    update = node(_state())
    assert update["step_verdicts"]["act"] == "pass"
    assert recorder.executes == 1
    assert fake_sandbox.requests


class _HostSandboxBridge:
    """A sandbox-shaped object backed by the real host backend session."""

    infra_error = None

    def __init__(self, session):
        self._session = session
        self.export_root = None

    def prepare(self, workspace):
        asyncio.run(self._session.prepare(
            PrepareRequest(workspace=str(workspace),
                           state_dir=str(workspace))))
        self.export_root = self._session.root

    def execute_prepared(self, request):
        return self.run(request)

    def run(self, request):
        argv = list(request.argv)
        if len(argv) >= 3 and argv[0].endswith("sh") and argv[1] == "-c":
            command = argv[2]
        else:
            command = " ".join(argv)
        core = ExecutionRequest(
            command=command, env=dict(request.env),
            cwd=str(request.cwd), timeout=request.timeout)
        return asyncio.run(self._session.execute(core))

    def provision(self, command, env=None):
        asyncio.run(self._session.provision(command, env or {}))

    def close(self):
        asyncio.run(self._session.close())


def test_host_backend_runs_a_real_stage_through_composition(tmp_path):
    registry = build_backend_registry([HostProcessBackendProvider()])
    provider = select_backend(registry, "host")
    session = registry.open(
        "host", BackendOpenRequest(run_id="r1", workspace=str(tmp_path),
                                   state_dir=str(tmp_path)))
    bridge = _HostSandboxBridge(session)
    bridge.prepare(tmp_path)

    cfg = _cfg([{"name": "test", "command": "printf ok > out.txt",
                 "on_pass": "success"}])
    runtime = _runtime(tmp_path, bridge, cfg)
    run = Run.start("plan plan.md", "pipeline.yaml", 2, run_id="r1")
    runtime.run = run
    node = make_command_node(runtime, cfg.steps[0])
    update = node(_state())
    run.succeed()

    try:
        assert update["step_verdicts"]["test"] == "pass"
        assert (tmp_path / "out.txt").exists()
        assert run.snapshot().status.value == "SUCCEEDED"
    finally:
        bridge.close()


def test_agent_terminal_routes_through_shared_executor(fake_sandbox,
                                                      monkeypatch):
    from fabriek.engine.agents import SandboxTerminalExecutor

    recorder = _Recorder(StepExecutor())
    monkeypatch.setattr(compose, "StepExecutor", lambda: recorder)
    executor = SandboxTerminalExecutor(fake_sandbox, workspace="/w",
                                       env={"A": "1"})
    action = type("A", (), {"reset": False, "is_input": False,
                            "command": "echo hi", "timeout": 5})()
    executor(action)
    assert recorder.executes == 1
    assert fake_sandbox.requests


def test_brief_terminal_routes_through_shared_executor(fake_sandbox,
                                                       monkeypatch):
    """Brief steps are agent steps: their sandbox terminal uses the same
    StepExecutor path as every other sandbox step kind."""
    from fabriek.engine.agents import SandboxTerminalExecutor

    recorder = _Recorder(StepExecutor())
    monkeypatch.setattr(compose, "StepExecutor", lambda: recorder)
    executor = SandboxTerminalExecutor(fake_sandbox, workspace="/w",
                                       env={"A": "1"}, step="brief")
    action = type("A", (), {"reset": False, "is_input": False,
                            "command": "echo hi", "timeout": 5})()
    executor(action)
    assert recorder.executes == 1
    assert fake_sandbox.requests


def test_commit_action_never_uses_shared_executor(tmp_path, fake_sandbox,
                                                  monkeypatch):
    """The host-side ``commit`` built-in stays a trusted stage-layer function:
    it never enters StepExecutor and never runs in the sandbox."""
    cfg = _cfg([{"name": "commit", "action": "commit",
                 "params": {"message": "m"}, "on_pass": "success"}])
    hook_calls = []
    runtime = _runtime(tmp_path, fake_sandbox, cfg,
                       hook=lambda: hook_calls.append("hook"))
    calls = []

    class _ExplodingExecutor:
        def __init__(self):
            calls.append("constructed")

        async def execute(self, session, request):  # pragma: no cover
            calls.append("execute")
            raise AssertionError("commit must not use StepExecutor")

        async def provision(self, session, command, env=None):  # pragma: no cover
            calls.append("provision")
            raise AssertionError("commit must not use StepExecutor")

    monkeypatch.setattr(compose, "StepExecutor", _ExplodingExecutor)
    node = make_action_node(runtime, cfg.steps[0])
    node(_state(commit_allowed=False))
    assert hook_calls == ["hook"]
    assert calls == []
    assert fake_sandbox.requests == []


def test_command_stage_records_an_attempt(tmp_path, fake_sandbox):
    cfg = _cfg([{"name": "test", "command": "true", "on_pass": "success"}])
    runtime = _runtime(tmp_path, fake_sandbox, cfg)
    node = make_command_node(runtime, cfg.steps[0])
    update = node(_state())
    record = update["step_attempts"][0]
    assert record["step_name"] == "test"
    assert record["outcome"] == "PASSED"
    assert runtime.run.step_attempts[-1].step_name == "test"


def test_action_stage_records_an_attempt(tmp_path, fake_sandbox):
    cfg = _cfg([{"name": "act", "action": "consumer", "on_pass": "success"}])
    registry = default_registry()
    registry.add_sandbox_action("consumer", "echo hi")
    runtime = Runtime(cfg=cfg, registry=registry,
                      llm=LLM(model="openai/test-model", api_key="sk-test"),
                      agents_dir=tmp_path / "agents",
                      state_dir=tmp_path / ".state", workspace=tmp_path,
                      sandbox=fake_sandbox,
                      run=Run.start("plan plan.md", "pipeline.yaml", 3,
                                    run_id="r1"))
    (tmp_path / ".state").mkdir(exist_ok=True)
    node = make_action_node(runtime, cfg.steps[0])
    update = node(_state())
    record = update["step_attempts"][0]
    assert record["step_name"] == "act"
    assert record["outcome"] == "PASSED"
    assert runtime.run.step_attempts[-1].backend_result is not None


def test_agent_stage_records_an_attempt(tmp_path, fake_sandbox, fake_agents):
    from fabriek.engine.stages import make_agent_node

    fake_agents.set("dev", [("write", "implementation-summary.md", "done")])
    cfg = _cfg([{"name": "dev", "agent": "dev",
                 "produces": "implementation-summary.md",
                 "on_pass": "success"}])
    runtime = _runtime(tmp_path, fake_sandbox, cfg)
    node = make_agent_node(runtime, cfg.steps[0])
    update = node(_state())
    record = update["step_attempts"][0]
    assert record["step_name"] == "dev"
    assert record["outcome"] == "PASSED"
    assert runtime.run.step_attempts[-1].backend_result is None


def test_brief_stage_records_an_attempt(tmp_path, fake_sandbox, fake_agents):
    from fabriek.engine.agents import BRIEF_AGENT_NAME
    from fabriek.engine.stages import make_brief_node

    (tmp_path / "AGENTS.md").write_text("## Repo rules digest\n\nrules\n")
    cfg = _cfg([{"name": "brief",
                 "brief_inputs": {"include": ["AGENTS.md"],
                                  "sections": ["Repo rules digest"]},
                 "on_pass": "success"}])
    fake_agents.set(BRIEF_AGENT_NAME,
                    [("respond", "## Repo rules digest\n\nrules\n")])
    runtime = _runtime(tmp_path, fake_sandbox, cfg)
    node = make_brief_node(runtime, cfg.steps[0])
    update = node(_state(docs={"plan.md": "THE PLAN"}))
    record = update["step_attempts"][0]
    assert record["step_name"] == "brief"
    assert record["outcome"] == "PASSED"


def test_commit_action_records_an_attempt(tmp_path, fake_sandbox):
    from fabriek.engine.registry import Registry

    cfg = _cfg([{"name": "commit", "action": "commit",
                 "params": {"message": "m"}, "on_pass": "success"}])
    runtime = _runtime(tmp_path, fake_sandbox, cfg)
    runtime.registry = Registry()
    runtime.registry.add_action(
        "commit", lambda state, params: {"verified_state": {"commit": "ok"}})
    node = make_action_node(runtime, cfg.steps[0])
    update = node(_state(commit_allowed=True))
    record = update["step_attempts"][0]
    assert record["step_name"] == "commit"
    assert record["outcome"] == "PASSED"

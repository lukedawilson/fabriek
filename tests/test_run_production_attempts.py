"""Unit-7: production stage execution records live step attempts."""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from langgraph.checkpoint.sqlite import SqliteSaver

from fabriek.core.config import PipelineConfig
from fabriek.core.run import Run, StepOutcome
from fabriek.engine import graph as graph_module
from fabriek.engine.graph import build_graph, run_pipeline
from openhands.sdk import LLM
from fabriek.engine.registry import Registry, default_registry
from fabriek.engine.stages import (
    AgentResult,
    Runtime,
    make_action_node,
    make_agent_node,
    make_command_node,
)

PIPELINE = """\
name: production-attempts
llm:
  model: openai/deepseek-flash
  base_url: https://api.deepseek.com
  api_key_env: TEST_LLM_KEY
state_dir: .pr
max_attempts: 3
agents_dir: sdk_agents
deps_policy: open
steps:
  - name: dev
    agent: dev
    produces: implementation-summary.md
    on_pass: test
  - name: test
    command: "true"
    on_pass: commit
  - name: commit
    action: commit
    params: { message: "feat: {subject}" }
    on_pass: success
"""


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True,
                          capture_output=True, text=True).stdout.strip()


def _args(**over):
    base = {"plan": Path("plan.md"), "resume": None, "max_attempts": None}
    base.update(over)
    return argparse.Namespace(**base)


@pytest.fixture
def repo(tmp_path, monkeypatch, fake_sandbox):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pipeline.yaml").write_text(PIPELINE)
    (repo / "plan.md").write_text("THE PLAN")
    _git(repo, "init")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "init")
    monkeypatch.chdir(repo)
    monkeypatch.setenv("TEST_LLM_KEY", "sk-test")
    return repo


def _cfg(steps):
    return PipelineConfig.model_validate({
        "name": "t", "llm": {"model": "m", "api_key_env": "K"},
        "agents_dir": "agents", "deps_policy": "open", "steps": steps})


def _runtime(tmp_path, sandbox, cfg):
    state_dir = tmp_path / ".state"
    state_dir.mkdir(parents=True, exist_ok=True)
    return Runtime(cfg=cfg, registry=default_registry(),
                   llm=LLM(model="openai/test-model", api_key="sk-test"),
                   agents_dir=tmp_path / "agents",
                   state_dir=state_dir, workspace=tmp_path, sandbox=sandbox,
                   run=Run.start("plan plan.md", "pipeline.yaml", 3,
                                 run_id="r1"))


def _state(**over):
    state = {"subject": "plan plan.md", "docs": {}, "artifacts": {},
             "attempt": 1, "max_attempts": 3, "notes": [], "failed": False,
             "outcome": None, "commit_allowed": False, "step_verdicts": {},
             "retry_target": None, "thread_id": "t1", "resume_prefix": []}
    state.update(over)
    return state


def test_graph_records_one_attempt_for_each_production_step(
        repo, fake_agents, monkeypatch):
    fake_agents.set("dev", [("write", "implementation-summary.md", "done")])
    captured = {}
    original = graph_module._terminal_run

    def spy(final, live=None):
        captured["final"] = dict(final)
        captured["live"] = live
        return original(final, live)

    monkeypatch.setattr(graph_module, "_terminal_run", spy)
    ok, attempts = run_pipeline("pipeline.yaml", _args())
    assert ok is True
    final = captured["final"]
    steps = [(r["step_name"], r["outcome"]) for r in final["step_attempts"]]
    assert steps == [("dev", "PASSED"), ("test", "PASSED"),
                     ("commit", "PASSED")]
    live = captured["live"]
    assert [a.step_name for a in live.step_attempts] == ["dev", "test", "commit"]
    assert all(a.invocation_no for a in live.step_attempts)


def test_loop_state_carries_pipeline_and_run_timestamps():
    from fabriek.engine.graph import LoopState

    channels = set(LoopState.__annotations__)
    assert {"pipeline", "started_at", "finished_at"} <= channels


def test_checkpoint_step_attempts_survive_a_resumed_run(
        repo, fake_agents, monkeypatch):
    fake_agents.set("dev", [("write", "implementation-summary.md", "done")])
    captured = {}
    original = graph_module._terminal_run

    def spy(final, live=None):
        captured.setdefault("runs", []).append(live)
        return original(final, live)

    monkeypatch.setattr(graph_module, "_terminal_run", spy)
    ok, _ = run_pipeline("pipeline.yaml", _args())
    assert ok is True
    thread = str(captured["runs"][0].run_id)
    fake_agents.set("dev", [("write", "implementation-summary.md", "again")])
    ok, _ = run_pipeline("pipeline.yaml", _args(resume=thread))
    assert ok is True
    resumed = captured["runs"][-1]
    assert [a.step_name for a in resumed.step_attempts] == \
        ["dev", "test", "commit"]


def test_old_v2_checkpoint_without_step_attempts_resumes_empty():
    from fabriek.core.run import run_snapshot_from_loop_state

    snapshot = run_snapshot_from_loop_state({
        "thread_id": "t", "subject": "s", "step_verdicts": {"dev": "pass"}})
    assert snapshot.step_attempts == ()


def test_commit_action_failure_is_recorded_as_failed(tmp_path, fake_sandbox):
    cfg = _cfg([{"name": "commit", "action": "commit", "on_pass": "success"}])
    runtime = _runtime(tmp_path, fake_sandbox, cfg)
    runtime.registry = Registry()
    runtime.registry.add_action(
        "commit", lambda state, params: {
            "verified_state": {"commit": "failed: add"}})
    node = make_action_node(runtime, cfg.steps[0])
    update = node(_state())
    attempt = runtime.run.step_attempts[-1]
    assert attempt.outcome is StepOutcome.FAILED
    assert update["step_attempts"][0]["outcome"] == "FAILED"


def test_in_place_continuation_is_not_a_replay(tmp_path, fake_sandbox):
    cfg = _cfg([{"name": "test", "command": "true", "on_pass": "success"}])
    runtime = _runtime(tmp_path, fake_sandbox, cfg)
    node = make_command_node(runtime, cfg.steps[0])
    node(_state())
    assert runtime.run.step_attempts[-1].is_replay is False

    runtime = _runtime(tmp_path, fake_sandbox, cfg)
    node = make_command_node(runtime, cfg.steps[0])
    node(_state(resume_prefix=["test"], resume_target="test"))
    assert runtime.run.step_attempts[-1].is_replay is True


def test_agent_and_command_attempt_semantics_are_distinct(
        tmp_path, fake_sandbox, fake_agents):
    fake_agents.set("dev", [("write", "implementation-summary.md", "done")])
    cfg = _cfg([{"name": "dev", "agent": "dev",
                 "produces": "implementation-summary.md",
                 "on_pass": "success"}])
    runtime = _runtime(tmp_path, fake_sandbox, cfg)
    node = make_agent_node(runtime, cfg.steps[0])
    node(_state())
    agent_attempt = runtime.run.step_attempts[-1]
    assert agent_attempt.backend_result is None
    assert agent_attempt.outcome is StepOutcome.PASSED

    runtime = _runtime(tmp_path, fake_sandbox, cfg)
    cfg = _cfg([{"name": "test", "command": "true", "on_pass": "success"}])
    runtime.cfg = cfg
    node = make_command_node(runtime, cfg.steps[0])
    node(_state())
    command_attempt = runtime.run.step_attempts[-1]
    assert command_attempt.backend_result is not None
    assert command_attempt.backend_result.exit_code == 0


def _merge_state(state, update):
    merged = dict(state)
    for key, value in update.items():
        if key in ("artifacts", "brief_hashes", "brief_retries",
                   "verdict_retry_counts"):
            merged[key] = {**state.get(key, {}), **value}
        else:
            merged[key] = value
    return merged


def _locked_cfg(steps):
    return PipelineConfig.model_validate({
        "name": "t", "llm": {"model": "m", "api_key_env": "K"},
        "agents_dir": "agents", "deps_policy": "locked",
        "lockfiles": ["uv.lock"], "steps": steps})


def test_failure_paths_record_attempts(tmp_path, fake_sandbox, fake_agents):
    from fabriek.engine.agents import BRIEF_AGENT_NAME
    from fabriek.engine.stages import make_brief_node

    dev_cfg = _cfg([{"name": "dev", "agent": "dev",
                     "produces": "implementation-summary.md",
                     "on_pass": "success"}])

    # agent failure (run_agent contract: never raises, returns ok=False)
    fake_agents.set("dev", [("raise",)])
    runtime = _runtime(tmp_path, fake_sandbox, dev_cfg)
    update = make_agent_node(runtime, dev_cfg.steps[0])(_state())
    assert update["failed"] is True
    assert runtime.run.step_attempts[-1].outcome is StepOutcome.FAILED

    # structural failure
    fake_agents.set("dev", [("no_actions", "prose")])
    runtime = _runtime(tmp_path, fake_sandbox, dev_cfg)
    update = make_agent_node(runtime, dev_cfg.steps[0])(_state())
    assert update["failed"] is True
    attempt = runtime.run.step_attempts[-1]
    assert attempt.outcome is StepOutcome.FAILED
    assert attempt.failure_class == "no_actions"

    # missing dependency (locked policy fails fast)
    locked_cfg = _locked_cfg([{"name": "dev", "agent": "dev",
                               "on_pass": "success"}])
    fake_agents.set("dev",
                    [("respond", "## Missing dependencies\n\nfoo==1.0")])
    runtime = _runtime(tmp_path, fake_sandbox, locked_cfg)
    update = make_agent_node(runtime, locked_cfg.steps[0])(_state())
    assert update["failed"] is True
    assert runtime.run.step_attempts[-1].outcome is StepOutcome.FAILED

    # capture error: an unclear, unverifiable attempt (never passed)
    fake_agents.set("dev", [("ok",)])
    runtime = _runtime(tmp_path, fake_sandbox, dev_cfg)
    update = make_agent_node(runtime, dev_cfg.steps[0])(_state())
    assert update.get("failed") is not True
    assert runtime.run.step_attempts[-1].outcome is StepOutcome.UNVERIFIABLE

    # command failure
    cmd_cfg = _cfg([{"name": "test", "command": "false",
                     "on_pass": "success"}])
    runtime = _runtime(tmp_path, fake_sandbox, cmd_cfg)
    make_command_node(runtime, cmd_cfg.steps[0])(_state())
    assert runtime.run.step_attempts[-1].outcome is StepOutcome.FAILED

    # brief coverage exhaustion
    (tmp_path / "AGENTS.md").write_text("## Repo rules digest\n\nrules\n")
    brief_cfg = _cfg([{"name": "brief",
                       "brief_inputs": {"include": ["AGENTS.md"],
                                        "sections": ["Repo rules digest",
                                                     "Open risks"]},
                       "on_pass": "success"}])
    fake_agents.set(BRIEF_AGENT_NAME,
                    [("respond", "## Repo rules digest\n\nrules\n")])
    runtime = _runtime(tmp_path, fake_sandbox, brief_cfg)
    node = make_brief_node(runtime, brief_cfg.steps[0])
    state = _state(docs={"plan.md": "THE PLAN"})
    for _ in range(3):
        state = _merge_state(state, node(state))
    update = node(state)
    assert update["failed"] is True
    assert runtime.run.step_attempts[-1].outcome is StepOutcome.FAILED


def _failed_prep_pipeline(repo):
    (repo / "pipeline.yaml").write_text(
        "name: prep-fail\n"
        "llm:\n"
        "  model: openai/deepseek-flash\n"
        "  base_url: https://api.deepseek.com\n"
        "  api_key_env: TEST_LLM_KEY\n"
        "state_dir: .pr\n"
        "max_attempts: 2\n"
        "agents_dir: sdk_agents\n"
        "deps_policy: open\n"
        "steps:\n"
        "  - name: prepare\n"
        "    command: \"exit 3\"\n"
        "    on_pass: success\n")
    _git(repo, "add", "pipeline.yaml")
    _git(repo, "commit", "-m", "prep-fail pipeline")


def test_failed_prep_command_ends_run_without_failed_marker_or_resume(
        repo, fake_sandbox, monkeypatch):
    from fabriek.core.config import load_config
    from fabriek.core.run import RunStatus, run_snapshot_from_loop_state
    from fabriek.engine.run_status import collect as collect_run_status

    _failed_prep_pipeline(repo)
    captured = {}
    original = graph_module._terminal_run

    def spy(final, live=None):
        captured["final"] = dict(final)
        captured["live"] = live
        return original(final, live)

    monkeypatch.setattr(graph_module, "_terminal_run", spy)
    ok, attempts = run_pipeline("pipeline.yaml", _args())
    assert ok is False
    final = captured["final"]
    assert final["step_verdicts"]["prepare"] == "fail"
    assert final.get("outcome") == "FAILED"
    assert final.get("failed") is not True
    assert not final.get("failed_step")
    assert not (repo / ".pr" / "last-error.md").exists()
    snapshot = run_snapshot_from_loop_state(final)
    assert snapshot.status is RunStatus.FAILED
    assert snapshot.failed is False
    run_status = collect_run_status(load_config(repo / "pipeline.yaml"))
    assert run_status.status == "FAILED"
    assert run_status.current == "prepare"
    assert run_status.failed is True
    assert run_status.failed_step == "prepare"
    terminal = original(final, captured["live"])
    assert terminal.status is RunStatus.FAILED
    assert terminal.outcome == "FAILED"

    runs_before = len(fake_sandbox.requests)
    thread = str(captured["live"].run_id)
    ok_again, _ = run_pipeline("pipeline.yaml", _args(resume=thread))
    assert ok_again is False
    assert len(fake_sandbox.requests) == runs_before


def test_persist_terminal_failure_keeps_final_when_checkpoint_access_fails(
        tmp_path, fake_sandbox):
    cfg = _cfg([{"name": "prepare", "command": "true",
                 "on_pass": "success"}])
    runtime = _runtime(tmp_path, fake_sandbox, cfg)
    with SqliteSaver.from_conn_string(
            str(tmp_path / "checkpoints.sqlite")) as saver:
        graph = build_graph(runtime, saver)
    final = {"step_verdicts": {"prepare": "fail"}}
    assert graph_module._persist_terminal_failure(
        graph, {"configurable": {"thread_id": "t1"}}, final) is final


def test_terminal_run_hydrates_from_the_final_state():
    final = {
        "thread_id": "r1", "subject": "s", "pipeline": "pipeline.yaml",
        "attempt": 2, "max_attempts": 4,
        "failed": False, "outcome": "success",
        "step_verdicts": {"review": "pass"}, "artifacts": {"dev": "body"},
        "notes": ["n"], "mechanical_notes": ["m"],
        "verified_state": {"test": "exit 0"},
        "brief_hashes": {"brief": "h"}, "brief_retries": {"brief": 1},
        "verdict_retry_counts": {"review": 2},
        "retry_target": "dev", "failure_class": None,
        "commit_allowed": True, "state_dir": "/s", "tooling_paths": ["docs/"],
        "resume_target": None, "resume_prefix": [], "failed_step": None,
        "docs": {"plan": "p"},
    }
    live = Run.start("s", "p", 4, run_id="r1")
    attempt = live.begin_step("dev")
    attempt.complete(None, StepOutcome.PASSED)
    live.record_step_result(attempt)
    run = Run.hydrate_from_state(final, live=live)
    assert run.pipeline == "pipeline.yaml"
    assert run.snapshot().extra["docs"] == {"plan": "p"}
    assert run.verdicts == {"review": "pass"}
    assert run.artifacts == {"dev": "body"} and run.notes == ["n"]
    assert run.verified_state == {"test": "exit 0"}
    assert run.brief_hashes == {"brief": "h"} and run.brief_retries == {"brief": 1}
    assert run.verdict_retry_counts == {"review": 2}
    assert run.retry_target == "dev"
    assert [a.step_name for a in run.step_attempts] == ["dev"]


def test_bump_node_updates_the_run_retry_attempt(tmp_path, fake_sandbox):
    from fabriek.engine.stages import make_bump_node

    cfg = _cfg([{"name": "test", "command": "true", "on_pass": "success"}])
    runtime = _runtime(tmp_path, fake_sandbox, cfg)
    runtime.run.attempt = 1
    update = make_bump_node(runtime)(_state(attempt=1))
    assert update["attempt"] == 2
    assert runtime.run.attempt == 2

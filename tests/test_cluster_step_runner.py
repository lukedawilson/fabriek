"""The cluster worker's engine step runner (unit 6, worker lifecycle)."""

from __future__ import annotations

import pytest

from fabriek.cluster.step_runner import EngineStepRunner
from fabriek.cluster.workers import StepSpec
from fabriek.core.config import load_config

PIPELINE = """\
name: cluster-step-runner
agents_dir: sdk_agents
deps_policy: open
llm:
  model: openai/test
  base_url: https://example.test
  api_key_env: TEST_KEY
steps:
  - name: dev
    agent: dev
    on_pass: review
  - name: review
    agent: review
    artifact: review-findings.md
    verdicts: {pass: APPROVED, fail: NEEDS CHANGES}
    on_pass: success
"""


@pytest.fixture()
def runner(tmp_path, fake_sandbox):
    path = tmp_path / "pipeline.yaml"
    path.write_text(PIPELINE)
    cfg = load_config(path)
    return EngineStepRunner(
        cfg=cfg, base=tmp_path, workspace=tmp_path / "workspace",
        sandbox=fake_sandbox, state_dir=tmp_path / "state", llm=object())


def test_agent_step_runs_through_the_engine_node(runner, fake_agents):
    fake_agents.set("dev", [("ok",)])
    result = runner.run_step(StepSpec(name="dev", kind="agent"))
    assert result.succeeded and result.gate_ok
    assert fake_agents.agents_called() == ["dev"]


def test_verdict_step_is_decided_by_the_record_verdict_channel(
        runner, fake_agents):
    fake_agents.set("review", [("respond", "VERDICT: APPROVED")])
    result = runner.run_step(StepSpec(name="review", kind="agent"))
    assert result.succeeded and result.gate_ok
    assert result.gate_verdict == "APPROVED"


def test_failing_verdict_turns_the_step_into_a_failure(runner, fake_agents):
    fake_agents.set("review", [("respond", "VERDICT: NEEDS CHANGES")])
    result = runner.run_step(StepSpec(name="review", kind="agent"))
    assert not result.gate_ok
    assert result.exit_code == 1
    assert result.gate_verdict == "NEEDS CHANGES"

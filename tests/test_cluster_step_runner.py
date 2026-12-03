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


def test_state_persists_between_steps(runner, fake_agents):
    fake_agents.set("review", [("respond", "VERDICT: APPROVED")])
    runner.run_step(StepSpec(name="review", kind="agent"))
    persisted = runner._load_state()
    assert persisted["step_verdicts"]["review"] == "pass"
    # A fresh runner over the same state dir sees the same state (re-adoption).
    clone = EngineStepRunner(
        cfg=runner.cfg, base=runner.base, workspace=runner.workspace,
        sandbox=runner.sandbox, state_dir=runner.state_dir,
        llm=object())
    assert clone._load_state()["step_verdicts"]["review"] == "pass"


def test_retry_reset_drops_later_artifacts(runner, fake_agents):
    fake_agents.set("review", [("respond", "VERDICT: APPROVED")])
    runner.run_step(StepSpec(name="review", kind="agent"))
    state = runner._load_state()
    state["artifacts"]["dev"] = "implementation"
    state["artifacts"]["review"] = "findings"
    runner._save_state(state)
    runner.reset_steps(["dev", "review"])
    reset = runner._load_state()
    assert reset["artifacts"] == {}
    assert "review" not in reset["step_verdicts"]


def test_per_step_llm_profile_is_selected(tmp_path, fake_sandbox):
    path = tmp_path / "pipeline.yaml"
    path.write_text(
        PIPELINE.replace(
            "steps:\n",
            "llms:\n  review:\n    model: openai/other\n"
            "    base_url: https://example.test\n"
            "    api_key_env: TEST_KEY\nsteps:\n")
        .replace("  - name: review\n", "  - name: review\n    llm: review\n"))
    from fabriek.core.config import load_config

    cfg = load_config(path)
    sentinel = object()
    runner = EngineStepRunner(
        cfg=cfg, base=tmp_path, workspace=tmp_path / "workspace",
        sandbox=fake_sandbox, state_dir=tmp_path / "state", llm=object(),
        llms={"review": sentinel})
    step = next(step for step in cfg.steps if step.name == "review")
    assert runner._runtime_for(step).llm is sentinel


def test_docs_resolve_from_the_clone(tmp_path, fake_sandbox):
    clone = tmp_path / "clone"
    (clone / "fabriek").mkdir(parents=True)
    (clone / "plan.md").write_text("# the plan\n")
    pipeline = clone / "fabriek" / "pipeline.yaml"
    pipeline.write_text(PIPELINE)
    runner = EngineStepRunner.for_run(
        {"run_id": "r1", "repo_url": "u", "git_ref": "main",
         "overrides": {"pipeline_relpath": "fabriek/pipeline.yaml",
                       "doc_paths": ["plan.md"],
                       "subject": "unit 3"}},
        backend=fake_sandbox, workspace=clone, llm=object())
    assert runner.docs["plan.md"] == "# the plan\n"
    assert runner.subject == "unit 3"


def test_unverifiable_agent_verdict_advances(tmp_path, fake_sandbox,
                                             fake_agents):
    path = tmp_path / "pipeline.yaml"
    path.write_text(PIPELINE.replace(
        "verdicts: {pass: APPROVED, fail: NEEDS CHANGES}",
        "verdicts: {pass: APPROVED, fail: NEEDS CHANGES, "
        "unverifiable: UNKNOWN}"))
    cfg = load_config(path)
    runner = EngineStepRunner(
        cfg=cfg, base=tmp_path, workspace=tmp_path / "workspace",
        sandbox=fake_sandbox, state_dir=tmp_path / "state", llm=object())
    fake_agents.set("review", [("respond", "VERDICT: UNKNOWN")])
    result = runner.run_step(StepSpec(name="review", kind="agent"))
    assert result.gate_ok
    assert result.decision == "unverifiable"
    assert result.gate_verdict == "UNKNOWN"


def test_a_missing_plan_doc_fails_loudly(tmp_path, fake_sandbox):
    import pytest

    clone = tmp_path / "clone"
    (clone / "fabriek").mkdir(parents=True)
    (clone / "fabriek" / "pipeline.yaml").write_text(PIPELINE)
    with pytest.raises((FileNotFoundError, RuntimeError), match="missing.md"):
        EngineStepRunner.for_run(
            {"run_id": "r1", "repo_url": "u", "git_ref": "main",
             "overrides": {"pipeline_relpath": "fabriek/pipeline.yaml",
                           "doc_paths": ["missing.md"]}},
            backend=fake_sandbox, workspace=clone, llm=object())

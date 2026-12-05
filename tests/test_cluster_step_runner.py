"""The cluster worker's engine step runner (unit 6, worker lifecycle)."""

from __future__ import annotations

from pathlib import Path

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


def test_runtime_carries_the_run_scoped_secret_resolver(tmp_path, fake_sandbox):
    path = tmp_path / "pipeline.yaml"
    path.write_text(PIPELINE)
    cfg = load_config(path)
    resolver = object()
    runner = EngineStepRunner(
        cfg=cfg, base=tmp_path, workspace=tmp_path / "workspace",
        sandbox=fake_sandbox, state_dir=tmp_path / "state", llm=object(),
        secret_resolver=resolver)
    assert runner.runtime.secret_resolver is resolver


def test_reasoning_effort_rebuild_uses_the_run_scoped_resolver(
        tmp_path, fake_sandbox, monkeypatch):
    import fabriek.engine.llm as llm_mod

    path = tmp_path / "pipeline.yaml"
    path.write_text(PIPELINE.replace(
        "  - name: dev\n    agent: dev\n",
        "  - name: dev\n    agent: dev\n    reasoning_effort: high\n"))
    cfg = load_config(path)
    captured: dict[str, object] = {}
    sentinel_llm = object()

    def fake_build_llm(cfg_, *, reasoning_effort=None, environ=None,
                       secret_resolver=None, **_kwargs):
        captured.update(reasoning_effort=reasoning_effort,
                        environ=environ, secret_resolver=secret_resolver)
        return sentinel_llm

    monkeypatch.setattr(llm_mod, "build_llm", fake_build_llm)
    resolver = object()
    runner = EngineStepRunner(
        cfg=cfg, base=tmp_path, workspace=tmp_path / "workspace",
        sandbox=fake_sandbox, state_dir=tmp_path / "state", llm=object(),
        secret_resolver=resolver)
    step = next(item for item in cfg.steps if item.name == "dev")
    runtime = runner._runtime_for(step)
    assert runtime.llm is sentinel_llm
    assert captured["reasoning_effort"] == "high"
    assert captured["environ"] == {}
    assert captured["secret_resolver"] is resolver


def test_docs_resolve_from_the_clone(tmp_path, fake_sandbox):
    clone = tmp_path / "clone"
    (clone / "fabriek").mkdir(parents=True)
    (clone / "plan.md").write_text("# the plan\n")
    pipeline = clone / "fabriek" / "pipeline.yaml"
    pipeline.write_text(PIPELINE)
    runner = EngineStepRunner.for_run(
        {"run_id": "r1", "repo_url": "u", "git_ref": "main",
         "overrides": {"submission_version": 2,
                       "pipeline_relpath": "fabriek/pipeline.yaml",
                       "doc_paths": ["plan.md"],
                       "entry": "unit 3"}},
        backend=fake_sandbox, workspace=clone, llm=object())
    assert runner.docs["plan.md"] == "# the plan\n"
    # The loader-resolved subject wins over the submitted entry label.
    assert runner.subject == "plan plan.md"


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
             "overrides": {"submission_version": 2,
                           "pipeline_relpath": "fabriek/pipeline.yaml",
                           "doc_paths": ["missing.md"]}},
            backend=fake_sandbox, workspace=clone, llm=object())


COMPANIONS_PIPELINE = PIPELINE + """\
companions:
  platform:
    path: /tmp/platform
    description: shared types
"""


def _clone_with(tmp_path, text, name="pipeline.yaml"):
    clone = tmp_path / "clone"
    (clone / "fabriek").mkdir(parents=True)
    (clone / "fabriek" / name).write_text(text)
    return clone


def test_companions_fail_before_execution(tmp_path, fake_sandbox):
    from fabriek.cluster.step_runner import StepRunnerError

    clone = _clone_with(tmp_path, COMPANIONS_PIPELINE)
    with pytest.raises(StepRunnerError, match="companions"):
        EngineStepRunner.for_run(
            {"run_id": "r1", "repo_url": "u", "git_ref": "main",
             "overrides": {"submission_version": 2,
                           "pipeline_relpath": "fabriek/pipeline.yaml"}},
            backend=fake_sandbox, workspace=clone, llm=object())


def test_agents_dir_escape_fails_before_loading(tmp_path, fake_sandbox):
    from fabriek.cluster.step_runner import StepRunnerError

    clone = _clone_with(tmp_path, PIPELINE.replace(
        "agents_dir: sdk_agents", "agents_dir: ../../outside"))
    with pytest.raises(StepRunnerError, match="agents_dir"):
        EngineStepRunner.for_run(
            {"run_id": "r1", "repo_url": "u", "git_ref": "main",
             "overrides": {"submission_version": 2,
                           "pipeline_relpath": "fabriek/pipeline.yaml"}},
            backend=fake_sandbox, workspace=clone, llm=object())


def test_custom_prompt_escape_fails_before_read(tmp_path, fake_sandbox):
    clone = _clone_with(tmp_path, PIPELINE.replace(
        "  - name: dev\n    agent: dev",
        "  - name: dev\n    agent: dev\n    custom_prompt: ../../secret.md"))
    with pytest.raises(ValueError, match="escapes the cluster clone"):
        EngineStepRunner.for_run(
            {"run_id": "r1", "repo_url": "u", "git_ref": "main",
             "overrides": {"submission_version": 2,
                           "pipeline_relpath": "fabriek/pipeline.yaml"}},
            backend=fake_sandbox, workspace=clone, llm=object())


def test_path_shaped_profile_fails_before_resolution(tmp_path, fake_sandbox):
    clone = _clone_with(tmp_path, "profile: ./consumer.yaml\n" + PIPELINE)
    with pytest.raises(ValueError, match="packaged profile name"):
        EngineStepRunner.for_run(
            {"run_id": "r1", "repo_url": "u", "git_ref": "main",
             "overrides": {"submission_version": 2,
                           "pipeline_relpath": "fabriek/pipeline.yaml"}},
            backend=fake_sandbox, workspace=clone, llm=object())


def test_external_extension_fails_before_import(tmp_path, fake_sandbox):
    clone = _clone_with(tmp_path, "extensions: [evil_mod:Evil]\n" + PIPELINE)
    with pytest.raises(ValueError, match="packaged engine extension"):
        EngineStepRunner.for_run(
            {"run_id": "r1", "repo_url": "u", "git_ref": "main",
             "overrides": {"submission_version": 2,
                           "pipeline_relpath": "fabriek/pipeline.yaml"}},
            backend=fake_sandbox, workspace=clone, llm=object())


def test_packaged_extension_is_accepted(tmp_path, fake_sandbox):
    text = ("extensions: [fabriek.engine.extensions.aidlc:AidlcExtension]\n"
            + PIPELINE)
    clone = _clone_with(tmp_path, text)
    (clone / "aidlc-docs").mkdir()
    runner = EngineStepRunner.for_run(
        {"run_id": "r1", "repo_url": "u", "git_ref": "main",
         "overrides": {"submission_version": 2,
                       "pipeline_relpath": "fabriek/pipeline.yaml"}},
        backend=fake_sandbox, workspace=clone, llm=object())
    assert runner.cfg.extensions


# -- state, reducers, gates, retry, and path separation ---------------------

COMMAND_PIPELINE = """\
name: cluster-step-runner-command
agents_dir: sdk_agents
deps_policy: open
llm:
  model: openai/test
  base_url: https://example.test
  api_key_env: TEST_KEY
steps:
  - name: test
    command: "true"
    on_fail: {goto: test, retry: true}
    on_pass: success
"""


def _build_runner(tmp_path, fake_sandbox, text):
    path = tmp_path / "pipeline.yaml"
    path.write_text(text)
    cfg = load_config(path)
    return EngineStepRunner(
        cfg=cfg, base=tmp_path, workspace=Path("/workspace"),
        sandbox=fake_sandbox, state_dir=tmp_path / "state", llm=object())


def test_malformed_state_file_raises_naming_the_path(runner):
    from fabriek.cluster.step_runner import StepRunnerError

    runner.state_path.parent.mkdir(parents=True, exist_ok=True)
    runner.state_path.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(StepRunnerError, match="cluster-loop-state.json"):
        runner._load_state()


def test_atomic_save_preserves_prior_state_on_failure(runner, monkeypatch):
    import os

    state = runner._initial_state()
    state["artifacts"] = {"dev": "one"}
    runner._save_state(state)

    def boom(_src, _dst):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", boom)
    state["artifacts"] = {"dev": "two"}
    with pytest.raises(OSError):
        runner._save_state(state)
    monkeypatch.undo()
    assert runner._load_state()["artifacts"] == {"dev": "one"}


def test_reducers_reuse_the_local_graph_state_helper():
    import operator
    from typing import get_type_hints

    from fabriek.engine import graph

    annotations = get_type_hints(graph.LoopState, include_extras=True)
    merge_keys: set[str] = set()
    append_keys: set[str] = set()
    for key, annotation in annotations.items():
        reducer = getattr(annotation, "__metadata__", (None,))[0]
        if reducer is graph._merge_artifacts or reducer is graph._merge_counts:
            merge_keys.add(key)
        elif reducer is operator.add:
            append_keys.add(key)
    assert merge_keys == set(graph.MERGE_STATE_KEYS)
    assert append_keys == set(graph.APPEND_STATE_KEYS)

    state = {"artifacts": {"a": "1"}, "notes": ["n1"],
             "mechanical_notes": ["m1"], "verified_state": {"v": "1"},
             "brief_hashes": {"b": "1"}, "brief_retries": {"c": 1},
             "attempt": 1, "failed": False}
    update = {"artifacts": {"d": "2"}, "notes": ["n2"],
              "mechanical_notes": ["m2"], "verified_state": {"w": "2"},
              "brief_hashes": {"e": "2"}, "brief_retries": {"f": 2},
              "attempt": 2, "failed": True}
    merged = graph.merge_loop_state(state, update)
    assert merged["artifacts"] == {"a": "1", "d": "2"}
    assert merged["verified_state"] == {"v": "1", "w": "2"}
    assert merged["brief_hashes"] == {"b": "1", "e": "2"}
    assert merged["brief_retries"] == {"c": 1, "f": 2}
    assert merged["notes"] == ["n1", "n2"]
    assert merged["mechanical_notes"] == ["m1", "m2"]
    assert merged["attempt"] == 2
    assert merged["failed"] is True


def test_action_failure_without_a_verdict_config_is_not_passed(
        tmp_path, fake_sandbox):
    runner = _build_runner(tmp_path, fake_sandbox, COMMAND_PIPELINE)
    fake_sandbox.script(lambda _request: (1, "", False))
    result = runner.run_step(StepSpec(name="test", kind="command"))
    assert not result.succeeded
    assert result.exit_code == 1
    assert result.decision == "fail"
    assert not result.gate_ok


def test_command_retry_request_reports_the_engine_retry_target(
        tmp_path, fake_sandbox):
    runner = _build_runner(tmp_path, fake_sandbox, COMMAND_PIPELINE)
    fake_sandbox.script(lambda _request: (1, "", False))
    result = runner.run_step(StepSpec(name="test", kind="command"))
    assert not result.gate_ok
    assert result.retry_target == "test"


CAPTURE_PIPELINE = PIPELINE.replace(
    "  - name: dev\n    agent: dev\n    on_pass: review",
    "  - name: dev\n    agent: dev\n    produces: implementation-summary.md\n"
    "    on_pass: review")


def test_empty_capture_agent_retry_sets_a_retry_target(tmp_path,
                                                       fake_sandbox,
                                                       fake_agents):
    path = tmp_path / "pipeline.yaml"
    path.write_text(CAPTURE_PIPELINE)
    cfg = load_config(path)
    runner = EngineStepRunner(
        cfg=cfg, base=tmp_path, workspace=Path("/workspace"),
        sandbox=fake_sandbox, state_dir=tmp_path / "state", llm=object())
    # The default ("ok",) behaviour produces no final response for a capture
    # step, so the node asks for a retry and the gate must not pass it.
    fake_agents.set("dev", [("ok",)])
    result = runner.run_step(StepSpec(name="dev", kind="agent"))
    assert not result.gate_ok
    assert result.retry_target == "dev"


BRIEF_PIPELINE = """\
name: cluster-step-runner-brief
agents_dir: sdk_agents
deps_policy: open
llm:
  model: openai/test
  base_url: https://example.test
  api_key_env: TEST_KEY
steps:
  - name: brief
    brief_inputs:
      include: [AGENTS.md]
      sections: [Repo rules digest]
    on_pass: success
"""


def test_brief_coverage_retry_is_not_passed(tmp_path, fake_sandbox,
                                            fake_agents):
    from fabriek.engine.agents import BRIEF_AGENT_NAME

    clone = tmp_path / "clone"
    (clone / "fabriek").mkdir(parents=True)
    (clone / "AGENTS.md").write_text("# Repo rules\n", encoding="utf-8")
    (clone / "fabriek" / "pipeline.yaml").write_text(BRIEF_PIPELINE)
    runner = EngineStepRunner.for_run(
        {"run_id": "r1", "repo_url": "u", "git_ref": "main",
         "overrides": {"submission_version": 2,
                       "pipeline_relpath": "fabriek/pipeline.yaml"}},
        backend=fake_sandbox, workspace=clone, llm=object())
    fake_agents.set(BRIEF_AGENT_NAME, [("respond", "no required sections")])
    result = runner.run_step(StepSpec(name="brief", kind="brief"))
    assert not result.gate_ok
    assert result.retry_target == "brief"


def test_max_attempts_uses_the_effective_budget_initial_and_resume(
        tmp_path, fake_sandbox):
    text = COMMAND_PIPELINE.replace(
        "name: cluster-step-runner-command",
        "name: cluster-step-runner-command\nmax_attempts: 3")
    path = tmp_path / "pipeline.yaml"
    path.write_text(text)
    cfg = load_config(path)
    runner = EngineStepRunner(
        cfg=cfg, base=tmp_path, workspace=Path("/workspace"),
        sandbox=fake_sandbox, state_dir=tmp_path / "state", llm=object(),
        max_attempts=7)
    assert runner._initial_state()["max_attempts"] == 7
    # A resumed run reapplies the CLI override to the persisted budget.
    persisted = runner._initial_state()
    persisted["max_attempts"] = 3
    runner._save_state(persisted)
    resumed = EngineStepRunner(
        cfg=cfg, base=tmp_path, workspace=Path("/workspace"),
        sandbox=fake_sandbox, state_dir=tmp_path / "state", llm=object(),
        max_attempts=7, resumed=True)
    assert resumed._load_state()["max_attempts"] == 7


def test_resumed_run_without_a_state_file_fails_naming_the_path(
        tmp_path, fake_sandbox):
    from fabriek.cluster.step_runner import StepRunnerError

    text = COMMAND_PIPELINE
    path = tmp_path / "pipeline.yaml"
    path.write_text(text)
    cfg = load_config(path)
    runner = EngineStepRunner(
        cfg=cfg, base=tmp_path, workspace=Path("/workspace"),
        sandbox=fake_sandbox, state_dir=tmp_path / "state", llm=object(),
        resumed=True)
    with pytest.raises(StepRunnerError, match="cluster-loop-state.json"):
        runner._load_state()


def test_additional_files_only_pipeline_loads_and_missing_file_fails(
        tmp_path, fake_sandbox):
    clone = tmp_path / "clone"
    (clone / "fabriek").mkdir(parents=True)
    (clone / "README.md").write_text("# shared context\n", encoding="utf-8")
    pipeline = clone / "fabriek" / "pipeline.yaml"
    pipeline.write_text(
        PIPELINE.replace(
            "steps:\n",
            "additional_files:\n  - ../README.md\nsteps:\n"))
    runner = EngineStepRunner.for_run(
        {"run_id": "r1", "repo_url": "u", "git_ref": "main",
         "overrides": {"submission_version": 2,
                       "pipeline_relpath": "fabriek/pipeline.yaml"}},
        backend=fake_sandbox, workspace=clone, llm=object())
    assert runner.docs["README.md"] == "# shared context\n"

    pipeline.write_text(
        PIPELINE.replace(
            "steps:\n",
            "additional_files:\n  - ../missing.md\nsteps:\n"))
    with pytest.raises(FileNotFoundError, match="missing.md"):
        EngineStepRunner.for_run(
            {"run_id": "r1", "repo_url": "u", "git_ref": "main",
             "overrides": {"submission_version": 2,
                           "pipeline_relpath": "fabriek/pipeline.yaml"}},
            backend=fake_sandbox, workspace=clone, llm=object())


def test_clone_is_the_host_root_and_workspace_is_the_pod_mount(
        tmp_path, fake_sandbox):
    clone = _clone_with(tmp_path, PIPELINE)
    runner = EngineStepRunner.for_run(
        {"run_id": "r1", "repo_url": "u", "git_ref": "main",
         "overrides": {"submission_version": 2,
                       "pipeline_relpath": "fabriek/pipeline.yaml"}},
        backend=fake_sandbox, workspace=clone, llm=object())
    assert runner.workspace == Path("/workspace")
    assert runner.runtime.clone_root == clone.resolve()
    # State lives beside the clone, never inside the commit-exported tree.
    assert runner.state_dir == clone.parent / "state"
    assert clone.resolve() not in runner.state_dir.resolve().parents


CLUSTER_PROFILE_PIPELINE = PIPELINE.replace(
    "  - name: dev\n    agent: dev\n    on_pass: review\n",
    "  - name: dev\n    agent: dev\n    network: true\n"
    "    egress: {profile: llm-gateway}\n    on_pass: review\n")


def test_custom_operator_profile_skips_local_preset_resolution(
        tmp_path, fake_sandbox):
    """084: a cluster-only profile name must survive _step_sandbox, which
    would otherwise reject it as an unknown local preset."""
    from fabriek.engine.stages import _step_sandbox

    path = tmp_path / "pipeline.yaml"
    path.write_text(CLUSTER_PROFILE_PIPELINE)
    cfg = load_config(path)
    runner = EngineStepRunner(
        cfg=cfg, base=tmp_path, workspace=tmp_path / "workspace",
        sandbox=fake_sandbox, state_dir=tmp_path / "state", llm=object(),
        egress_profile="llm-gateway")
    assert runner.runtime.egress_profile == "llm-gateway"
    step = next(item for item in cfg.steps if item.name == "dev")
    cwd, mount_set, policy, companions = _step_sandbox(runner.runtime, step)
    assert policy is None
    assert mount_set is not None


def test_local_mode_still_resolves_and_rejects_unknown_profiles(
        tmp_path, fake_sandbox):
    from fabriek.engine.stages import _step_sandbox

    path = tmp_path / "pipeline.yaml"
    path.write_text(CLUSTER_PROFILE_PIPELINE)
    cfg = load_config(path)
    runner = EngineStepRunner(
        cfg=cfg, base=tmp_path, workspace=tmp_path / "workspace",
        sandbox=fake_sandbox, state_dir=tmp_path / "state", llm=object())
    step = next(item for item in cfg.steps if item.name == "dev")
    with pytest.raises(ValueError, match="unknown local egress profile"):
        _step_sandbox(runner.runtime, step)


def test_for_run_derives_the_run_scoped_profile_from_the_overrides(
        tmp_path, fake_sandbox):
    clone = tmp_path / "clone"
    (clone / "fabriek").mkdir(parents=True)
    (clone / "fabriek" / "pipeline.yaml").write_text(CLUSTER_PROFILE_PIPELINE)
    runner = EngineStepRunner.for_run(
        {"run_id": "r1", "repo_url": "u", "git_ref": "main",
         "overrides": {"submission_version": 2,
                       "pipeline_relpath": "fabriek/pipeline.yaml",
                       "steps": [{"name": "dev",
                                  "egress_profile": "llm-gateway"}]}},
        backend=fake_sandbox, workspace=clone, llm=object())
    assert runner.runtime.egress_profile == "llm-gateway"


def test_for_run_with_no_profile_has_no_egress(tmp_path, fake_sandbox):
    from fabriek.engine.stages import _step_sandbox

    clone = tmp_path / "clone"
    (clone / "fabriek").mkdir(parents=True)
    (clone / "fabriek" / "pipeline.yaml").write_text(PIPELINE)
    runner = EngineStepRunner.for_run(
        {"run_id": "r1", "repo_url": "u", "git_ref": "main",
         "overrides": {"submission_version": 2,
                       "pipeline_relpath": "fabriek/pipeline.yaml",
                       "steps": [{"name": "dev", "egress_profile": None}]}},
        backend=fake_sandbox, workspace=clone, llm=object())
    assert runner.runtime.egress_profile is None
    step = next(item for item in runner.cfg.steps if item.name == "dev")
    _, _, policy, _ = _step_sandbox(runner.runtime, step)
    assert policy.targets == ()

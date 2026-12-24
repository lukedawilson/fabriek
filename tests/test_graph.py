"""Graph builder + run_pipeline behavioral tests.

The consumer-equivalent YAML below must reproduce the hardcoded loop's behavior:
dev → check → review → qa → commit, retries to dev, failure on
exhaustion/exception. run_agent is stubbed (the SDK network boundary);
everything else - files, git, checkpoints - is real."""

import argparse
import json
import queue
import sqlite3
import subprocess
from pathlib import Path

import pytest
from langgraph.graph import END

from fabriek.core.config import PipelineConfig, load_config
from fabriek.engine.fanout import (
    FANOUT_SLUG_ENV,
    STEP_PREFIX,
    TOKEN_ENV,
    parse_step_line,
)
from fabriek.engine.graph import _build_profile_llms, build_graph, run_pipeline
from fabriek.engine.llm import build_llm
from fabriek.engine.registry import Registry, default_registry, load_extensions
from fabriek.engine.stages import Runtime, make_router
from fabriek.viz import VizBus

REFERENCE_YAML = """\
name: reference-construction
extensions:
  - fabriek.engine.extensions.aidlc:AidlcExtension
additional_files:
  - coding-standards-ddd.yaml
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
    on_pass: check
  - name: check
    agent: check
    artifact: ci-fix.md
    verdicts: { pass: PASS, fail: FAIL }
    on_pass: review
    on_fail: { goto: dev, retry: true }
  - name: review
    agent: review
    artifact: review-findings.md
    verdicts: { pass: APPROVED, fail: NEEDS CHANGES }
    on_pass: qa
    on_fail: { goto: dev, retry: true }
  - name: qa
    agent: qa
    artifact: qa-report.md
    verdicts: { pass: PASS, fail: FAIL }
    max_iterations: 200
    on_pass: commit
  - name: commit
    action: commit
    params: { message: "feat: construct {subject} (agent dev loop)" }
    on_pass: success
"""


# The command step exercises a real subprocess: dev writes `.pr/fix.marker`
# (the marker), the mechanical `test` gate passes only when it exists, and a
# missing marker rewinds to dev with the gate's output in the retry note.
COMMAND_STAGE_YAML = """\
name: command-stage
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
    command: python -c "import sys; import pathlib; print('test output'); sys.exit(0 if pathlib.Path('.pr/fix.marker').exists() else 1)"
    on_pass: commit
    on_fail: { goto: dev, retry: true }
  - name: commit
    action: commit
    params: { message: "feat: construct {subject} (agent dev loop)" }
    on_pass: success
"""


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch, fake_sandbox):
    """A real git repo with the consumer-equivalent pipeline committed clean."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pipeline.yaml").write_text(REFERENCE_YAML)
    (repo / "coding-standards-ddd.yaml").write_text("STANDARDS")
    (repo / "plan.md").write_text("THE PLAN")
    git(repo, "init")
    git(repo, "config", "user.email", "test@example.com")
    git(repo, "config", "user.name", "Test")
    git(repo, "add", "-A")
    git(repo, "commit", "-m", "init")
    monkeypatch.chdir(repo)
    monkeypatch.setenv("TEST_LLM_KEY", "sk-test")
    return repo


def args(**over):
    base = {"plan": Path("plan.md"), "resume": None, "max_attempts": None}
    base.update(over)
    return argparse.Namespace(**base)


def script_all_pass(fake_agents):
    fake_agents.set("dev", [("write", "implementation-summary.md", "built it")])
    fake_agents.set("check", [("write", "ci-fix.md", "VERDICT: PASS")])
    fake_agents.set("review", [("write", "review-findings.md", "VERDICT: APPROVED")])
    fake_agents.set("qa", [("write", "qa-report.md", "VERDICT: PASS")])


class TestTopology:
    def test_reference_pipeline_node_set(self, repo):
        cfg = load_config(Path("pipeline.yaml"))
        registry = default_registry()
        load_extensions(cfg.extensions, registry)
        runtime = Runtime(cfg=cfg, registry=registry, llm=build_llm(cfg.llm),
                          agents_dir=repo / "sdk_agents", state_dir=repo / ".pr",
                          workspace=repo)
        nodes = set(build_graph(runtime).get_graph().nodes)
        assert {"dev", "check", "review", "qa", "commit",
                "bump", "success"} <= nodes

    def test_unknown_action_fails_at_build(self, repo):
        (repo / "bad.yaml").write_text(REFERENCE_YAML.replace(
            "action: commit", "action: no_such_action"))
        cfg = load_config(Path("bad.yaml"))
        runtime = Runtime(cfg=cfg, registry=default_registry(),
                          llm=build_llm(cfg.llm), agents_dir=repo / "sdk_agents",
                          state_dir=repo / ".pr", workspace=repo)
        with pytest.raises(ValueError, match="no_such_action.*commit|commit.*no_such_action"):
            build_graph(runtime)


class TestRunPipeline:
    def test_happy_path_commits(self, repo, fake_agents):
        script_all_pass(fake_agents)
        ok, attempts = run_pipeline("pipeline.yaml", args())
        assert (ok, attempts) == (True, 1)
        assert fake_agents.agents_called() == ["dev", "check", "review", "qa"]
        assert git(repo, "log", "-1", "--pretty=%s") == \
            "feat: construct plan plan.md (agent dev loop)"
        (dev_msg,) = fake_agents.messages_for("dev")
        assert "THE PLAN" in dev_msg and "STANDARDS" in dev_msg
        assert "You are working on plan plan.md." in dev_msg

    def test_test_fail_retries_from_dev(self, repo, fake_agents):
        script_all_pass(fake_agents)
        fake_agents.set("check", [
            ("write", "ci-fix.md", "broken build\nVERDICT: FAIL"),
            ("write", "ci-fix.md", "VERDICT: PASS"),
        ])
        ok, attempts = run_pipeline("pipeline.yaml", args())
        assert (ok, attempts) == (True, 2)
        assert fake_agents.agents_called() == \
            ["dev", "check", "dev", "check", "review", "qa"]
        second_dev = fake_agents.messages_for("dev")[1]
        assert "broken build" in second_dev  # fail note reached the next attempt

    def test_downstream_agent_sees_prior_artifact(self, repo, fake_agents):
        script_all_pass(fake_agents)
        ok, attempts = run_pipeline("pipeline.yaml", args())
        assert (ok, attempts) == (True, 1)
        (dev_msg,) = fake_agents.messages_for("dev")
        (check_msg,) = fake_agents.messages_for("check")
        assert "## Stage artifacts" not in dev_msg  # runs before anything accumulates
        assert "## Stage artifacts" in check_msg
        assert "built it" in check_msg  # dev's captured response reached check

    def test_retry_injects_review_artifact_notes_and_prior_dev(self, repo,
                                                               fake_agents):
        script_all_pass(fake_agents)
        fake_agents.set("review", [
            ("write", "review-findings.md", "VERDICT: NEEDS CHANGES\nfix the thing"),
            ("write", "review-findings.md", "VERDICT: APPROVED"),
        ])
        ok, attempts = run_pipeline("pipeline.yaml", args())
        assert (ok, attempts) == (True, 2)
        second_dev = fake_agents.messages_for("dev")[1]
        assert "## Stage artifacts" in second_dev
        assert "built it" not in second_dev   # own attempt-1 artifact is not a stage artifact for itself
        assert "fix the thing" in second_dev  # review artifact + fail note
        assert "## Previous attempt feedback" in second_dev

    def test_exhaustion_fails(self, repo, fake_agents):
        script_all_pass(fake_agents)
        fake_agents.set("check", [("write", "ci-fix.md", "VERDICT: FAIL")])
        ok, attempts = run_pipeline("pipeline.yaml", args())
        assert (ok, attempts) == (False, 3)
        assert fake_agents.agents_called() == ["dev", "check"] * 3
        assert git(repo, "log", "-1", "--pretty=%s") == "init"  # no commit

    def test_max_attempts_cli_override(self, repo, fake_agents):
        script_all_pass(fake_agents)
        fake_agents.set("check", [("write", "ci-fix.md", "VERDICT: FAIL")])
        ok, attempts = run_pipeline("pipeline.yaml", args(max_attempts=1))
        assert (ok, attempts) == (False, 1)
        assert fake_agents.agents_called() == ["dev", "check"]

    def test_agent_exception_fails_run(self, repo, fake_agents):
        script_all_pass(fake_agents)
        fake_agents.set("review", [("raise",)])
        ok, attempts = run_pipeline("pipeline.yaml", args())
        assert (ok, attempts) == (False, 1)
        assert fake_agents.agents_called() == ["dev", "check", "review"]
        assert git(repo, "log", "-1", "--pretty=%s") == "init"

    def test_missing_verdict_tool_retries_same_step_then_succeeds(
            self, repo, fake_agents):
        script_all_pass(fake_agents)
        fake_agents.set("check", [
            ("write", "ci-fix.md", "undecided prose"),
            ("write", "ci-fix.md", "VERDICT: PASS"),
        ])
        ok, attempts = run_pipeline("pipeline.yaml", args())
        assert (ok, attempts) == (True, 1)
        assert fake_agents.agents_called() == [
            "dev", "check", "check", "review", "qa"]
        retry_msg = fake_agents.messages_for("check")[1]
        assert "no_verdict_tool" in retry_msg
        assert "record_verdict" in retry_msg
        assert "undecided prose" in retry_msg
        assert not (repo / ".pr" / "last-error.md").exists()
        values = _final_values(repo, _thread_id(repo))
        assert values.get("retry_target") is None
        assert values["verdict_retry_counts"] == {
            "check": 0, "review": 0, "qa": 0}

    def test_three_missing_verdicts_exhaust_the_default_and_fail(
            self, repo, fake_agents):
        script_all_pass(fake_agents)
        fake_agents.set("check", [
            ("write", "ci-fix.md", "still undecided"),
        ])
        ok, attempts = run_pipeline("pipeline.yaml", args())
        assert (ok, attempts) == (False, 1)
        assert fake_agents.agents_called() == [
            "dev", "check", "check", "check"]
        err = (repo / ".pr" / "last-error.md").read_text()
        assert "no_verdict_tool" in err
        assert "still undecided" in err
        assert "after 2 verdict retries" in err
        values = _final_values(repo, _thread_id(repo))
        assert values["verdict_retry_counts"]["check"] == 2

    def test_verdict_retries_zero_halts_on_first_missing_verdict(
            self, repo, fake_agents):
        (repo / "zero.yaml").write_text(REFERENCE_YAML.replace(
            "  - name: check\n    agent: check\n",
            "  - name: check\n    agent: check\n    verdict_retries: 0\n", 1))
        git(repo, "add", "-A")
        git(repo, "commit", "-m", "add zero-retry pipeline")
        script_all_pass(fake_agents)
        fake_agents.set("check", [
            ("write", "ci-fix.md", "undecided prose"),
            ("write", "ci-fix.md", "VERDICT: PASS"),
        ])
        ok, attempts = run_pipeline("zero.yaml", args())
        assert (ok, attempts) == (False, 1)
        assert fake_agents.agents_called() == ["dev", "check"]
        err = (repo / ".pr" / "last-error.md").read_text()
        assert "no_verdict_tool" in err
        assert "after 0 verdict retries" in err

    def test_stale_artifact_deleted_between_attempts(self, repo, fake_agents):
        script_all_pass(fake_agents)
        fake_agents.set("check", [
            ("write", "ci-fix.md", "VERDICT: FAIL"),
            ("ok",),  # writes nothing - must be unclear, not a stale FAIL re-read
            ("write", "ci-fix.md", "VERDICT: PASS"),
        ])
        ok, attempts = run_pipeline("pipeline.yaml", args())
        assert (ok, attempts) == (True, 3)
        third_dev = fake_agents.messages_for("dev")[2]
        assert "check agent produced no final response on attempt 2" in third_dev

    def test_dirty_worktree_at_start_skips_commit(self, repo, fake_agents):
        (repo / "dirty.txt").write_text("not mine")
        script_all_pass(fake_agents)
        ok, attempts = run_pipeline("pipeline.yaml", args())
        assert (ok, attempts) == (True, 1)
        assert git(repo, "log", "-1", "--pretty=%s") == "init"
        assert git(repo, "status", "--porcelain")  # dirty file untouched

    def test_missing_additional_file_fails_fast(self, repo, fake_agents):
        # A committed additional file that has been deleted is a *dirty tooling
        # file* (020) - the run-start integrity check names it before the
        # loader ever reads it.
        from fabriek.engine.hostboundary import HostBoundaryError
        (repo / "coding-standards-ddd.yaml").unlink()
        with pytest.raises(HostBoundaryError, match="coding-standards-ddd.yaml"):
            run_pipeline("pipeline.yaml", args())
        assert fake_agents.calls == []

    def test_never_committed_missing_additional_file_fails_fast(self, repo,
                                                                fake_agents):
        # A clean (never-committed) additional file that simply does not exist
        # is not a tooling modification - the loader's missing-file guard is
        # what catches it.
        (repo / "pipeline.yaml").write_text(
            REFERENCE_YAML.replace("coding-standards-ddd.yaml",
                              "no-such-shared-file.yaml"))
        git(repo, "add", "-A")
        git(repo, "commit", "-m", "reference missing additional file")
        with pytest.raises(FileNotFoundError, match="no-such-shared-file.yaml"):
            run_pipeline("pipeline.yaml", args())
        assert fake_agents.calls == []

    def test_empty_loader_docs_fail_fast(self, repo, fake_agents):
        (repo / "empty.yaml").write_text(REFERENCE_YAML.replace(
            "fabriek.engine.extensions.aidlc:AidlcExtension",
            "sample_ext:EmptyLoaderExtension"))
        git(repo, "add", "-A")
        git(repo, "commit", "-m", "add empty-loader pipeline")
        with pytest.raises(RuntimeError, match="refusing to build context"):
            run_pipeline("empty.yaml", args(empty=True, plan=None))
        assert fake_agents.calls == []


LOCKED_YAML = REFERENCE_YAML.replace(
    "deps_policy: open\n",
    "deps_policy: locked\nlockfiles: [uv.lock]\n",
    1)


class TestDependencyDial:
    def _write_locked(self, repo):
        (repo / "locked.yaml").write_text(LOCKED_YAML)
        git(repo, "add", "-A")
        git(repo, "commit", "-m", "add locked pipeline")

    def test_missing_dependency_fails_fast_not_retry_loop(self, repo,
                                                          fake_agents):
        self._write_locked(repo)
        fake_agents.set("dev", [("write", "implementation-summary.md",
            "## Missing dependencies\n\nrequests==2.32.0\n")])
        ok, attempts = run_pipeline("locked.yaml", args())
        assert (ok, attempts) == (False, 1)
        assert fake_agents.agents_called() == ["dev"]
        err = (repo / ".pr" / "last-error.md").read_text()
        assert "Extend `uv.lock`" in err
        assert "requests==2.32.0" in err


class TestCommandStep:
    def _write(self, repo: Path, text: str) -> None:
        (repo / "commandstage.yaml").write_text(text)
        git(repo, "add", "-A")
        git(repo, "commit", "-m", "add command stage")

    def test_dev_writes_marker_then_test_passes(self, repo, fake_agents):
        self._write(repo, COMMAND_STAGE_YAML)
        fake_agents.set("dev", [("write", "fix.marker", "")])
        ok, attempts = run_pipeline("commandstage.yaml", args())
        assert (ok, attempts) == (True, 1)
        assert fake_agents.agents_called() == ["dev"]
        assert git(repo, "log", "-1", "--pretty=%s") == \
            "feat: construct plan plan.md (agent dev loop)"

    def test_test_fail_retries_from_dev(self, repo, fake_agents):
        self._write(repo, COMMAND_STAGE_YAML)
        fake_agents.set("dev", [("respond", "attempt 1 done"),
                                ("write", "fix.marker", "")])
        ok, attempts = run_pipeline("commandstage.yaml", args())
        assert (ok, attempts) == (True, 2)
        assert fake_agents.agents_called() == ["dev", "dev"]
        second_dev = fake_agents.messages_for("dev")[1]
        assert "test output" in second_dev and "attempt 1" in second_dev

    def test_fail_forever_with_cli_max_attempts(self, repo, fake_agents):
        yaml = COMMAND_STAGE_YAML.replace(
            "sys.exit(0 if pathlib.Path('.pr/fix.marker').exists() else 1)",
            "sys.exit(1)")
        self._write(repo, yaml)
        fake_agents.set("dev", [("write", "fix.marker", "")])
        ok, attempts = run_pipeline("commandstage.yaml", args(max_attempts=2))
        assert (ok, attempts) == (False, 2)
        assert fake_agents.agents_called() == ["dev"] * 2
        assert git(repo, "log", "-1", "--pretty=%s") == "add command stage"


class TestResume:
    def sole_thread_id(self, repo) -> str:
        db = repo / ".pr" / "loop-checkpoints-v2.sqlite"
        with sqlite3.connect(db) as conn:
            (tid,) = conn.execute("SELECT DISTINCT thread_id FROM checkpoints").fetchone()
        return tid

    def test_resume_from_crash(self, repo, fake_agents):
        script_all_pass(fake_agents)
        fake_agents.set("review", [
            ("crash",),  # process death mid-run (escapes the graph)
            ("write", "review-findings.md", "VERDICT: APPROVED"),
        ])
        with pytest.raises(KeyboardInterrupt):
            run_pipeline("pipeline.yaml", args())

        ok, attempts = run_pipeline(
            "pipeline.yaml", args(plan=None, resume=self.sole_thread_id(repo)))
        assert (ok, attempts) == (True, 1)
        # dev and test completed before the crash - only review onward re-ran
        assert fake_agents.agents_called() == \
            ["dev", "check", "review", "review", "qa"]
        assert git(repo, "log", "-1", "--pretty=%s") == \
            "feat: construct plan plan.md (agent dev loop)"

    def test_resume_unknown_thread_fails(self, repo):
        run_pipeline_args = args(plan=None, resume="no-such-thread")
        with pytest.raises(ValueError, match="no-such-thread"):
            run_pipeline("pipeline.yaml", run_pipeline_args)

    def test_resume_after_hard_failure_reenters_failed_step(self, repo,
                                                            fake_agents):
        """A stage exception checkpoints failed=True with no pending work;
        resume must re-enter at the failed step, not return the dead state."""
        script_all_pass(fake_agents)
        fake_agents.set("review", [
            ("raise",),
            ("write", "review-findings.md", "VERDICT: APPROVED"),
        ])
        ok, attempts = run_pipeline("pipeline.yaml", args())
        assert (ok, attempts) == (False, 1)

        ok, attempts = run_pipeline(
            "pipeline.yaml", args(plan=None, resume=self.sole_thread_id(repo)))
        assert (ok, attempts) == (True, 1)
        # dev/check/review completed before the failure - only review onward
        # re-ran, this time to completion
        assert fake_agents.agents_called() == \
            ["dev", "check", "review", "review", "qa"]
        assert git(repo, "log", "-1", "--pretty=%s") == \
            "feat: construct plan plan.md (agent dev loop)"


def drain_events(bus: VizBus) -> list[dict]:
    q = bus.subscribe()
    events = []
    while True:
        try:
            events.append(q.get_nowait())
        except queue.Empty:
            return events


class TestVizStream:
    def test_programmatic_bus_never_sweeps(self, repo, fake_agents, monkeypatch):
        script_all_pass(fake_agents)
        swept = []
        monkeypatch.setattr("fabriek.engine.graph.kill_listeners_on_port",
                            lambda *a, **k: swept.append(a))
        ok, attempts = run_pipeline("pipeline.yaml", args(), viz_bus=VizBus())
        assert (ok, attempts) == (True, 1)
        assert swept == []

    def test_stream_path_matches_invoke(self, repo, fake_agents):
        script_all_pass(fake_agents)
        bus = VizBus()
        ok, attempts = run_pipeline("pipeline.yaml", args(), viz_bus=bus)
        assert (ok, attempts) == (True, 1)
        events = drain_events(bus)
        assert [e["type"] for e in events][0] == "run_started"
        assert [e["type"] for e in events][-1] == "run_finished"
        started = [e["node"] for e in events if e["type"] == "node_started"]
        assert started == ["dev", "check", "review", "qa",
                           "commit", "success"]
        assert events[0]["subject"] == "plan plan.md"
        assert events[0]["max_attempts"] == 3
        assert events[-1]["success"] is True
        assert events[-1]["attempts"] == 1

    def test_stream_path_failure_returns_same(self, repo, fake_agents):
        fake_agents.set("check", [("write", "ci-fix.md", "VERDICT: FAIL")])
        bus = VizBus()
        ok, attempts = run_pipeline("pipeline.yaml", args(), viz_bus=bus)
        assert (ok, attempts) == (False, 3)
        events = drain_events(bus)
        assert events[-1]["type"] == "run_finished"
        assert events[-1]["success"] is False
        assert events[-1]["attempts"] == 3

    def test_stream_path_captures_node_console(self, repo, fake_agents):
        script_all_pass(fake_agents)
        bus = VizBus()
        ok, attempts = run_pipeline("pipeline.yaml", args(), viz_bus=bus)
        assert (ok, attempts) == (True, 1)
        events = drain_events(bus)
        dev_console = [e for e in events if e["type"] == "console"
                       and "Running dev agent..." in e["text"]]
        assert dev_console
        assert all(e["node"] == "dev" for e in dev_console)
        assert all(e["stream"] == "stdout" for e in dev_console)

    def test_resume_via_stream_continues(self, repo, fake_agents):
        script_all_pass(fake_agents)
        fake_agents.set("review", [
            ("crash",),  # process death mid-run (escapes the stream)
            ("write", "review-findings.md", "VERDICT: APPROVED"),
        ])
        with pytest.raises(KeyboardInterrupt):
            run_pipeline("pipeline.yaml", args(), viz_bus=VizBus())

        db = repo / ".pr" / "loop-checkpoints-v2.sqlite"
        with sqlite3.connect(db) as conn:
            (tid,) = conn.execute(
                "SELECT DISTINCT thread_id FROM checkpoints").fetchone()

        ok, attempts = run_pipeline(
            "pipeline.yaml", args(plan=None, resume=tid), viz_bus=VizBus())
        assert (ok, attempts) == (True, 1)
        assert fake_agents.agents_called() == \
            ["dev", "check", "review", "review", "qa"]

    def test_resume_applies_max_attempts_override(self, repo, fake_agents):
        """--max-attempts must reach a resumed run, not be dropped in favour of
        the checkpoint's frozen value."""
        script_all_pass(fake_agents)
        fake_agents.set("review", [
            ("crash",),
            ("write", "review-findings.md", "VERDICT: APPROVED"),
        ])
        with pytest.raises(KeyboardInterrupt):
            run_pipeline("pipeline.yaml", args(), viz_bus=VizBus())

        db = repo / ".pr" / "loop-checkpoints-v2.sqlite"
        with sqlite3.connect(db) as conn:
            (tid,) = conn.execute(
                "SELECT DISTINCT thread_id FROM checkpoints").fetchone()

        bus = VizBus()
        ok, attempts = run_pipeline(
            "pipeline.yaml", args(plan=None, resume=tid, max_attempts=99),
            viz_bus=bus)
        assert (ok, attempts) == (True, 1)
        events = drain_events(bus)
        run_started = next(e for e in events if e["type"] == "run_started")
        assert run_started["max_attempts"] == 99


class TestSandboxLifecycle:
    """Guard tests (Q1/Q2/Q3): the commit action never reaches the sandbox,
    and the sandbox is destroyed on success and every error path."""

    def test_commit_never_routed_to_sandbox(self, repo, fake_agents, fake_sandbox):
        script_all_pass(fake_agents)
        ok, attempts = run_pipeline("pipeline.yaml", args())
        assert (ok, attempts) == (True, 1)
        assert git(repo, "log", "-1", "--pretty=%s").startswith("feat: construct")
        # agents are stubbed and the commit action is host-side: nothing ever
        # entered the sandbox (FR-2.6 / BR-1.2)
        assert fake_sandbox.requests == []

    def test_sandbox_closed_on_success(self, repo, fake_agents, fake_sandbox):
        script_all_pass(fake_agents)
        run_pipeline("pipeline.yaml", args())
        assert fake_sandbox.closed

    def test_sandbox_closed_on_error(self, repo, fake_agents, fake_sandbox):
        fake_agents.set("dev", [("raise",)])
        run_pipeline("pipeline.yaml", args())
        assert fake_sandbox.closed

    def test_sandbox_closed_on_keyboard_interrupt(self, repo, fake_agents,
                                                  fake_sandbox):
        fake_agents.set("dev", [("crash",)])
        with pytest.raises(KeyboardInterrupt):
            run_pipeline("pipeline.yaml", args())
        assert fake_sandbox.closed

def test_run_pipeline_registry_param_typed():
    """API-consistency guard: run_pipeline's registry kwarg must carry the
    same Registry | None annotation as dry_run's - an untyped param is how
    this drifted once already."""
    import inspect
    from typing import get_type_hints

    sig = inspect.signature(run_pipeline)
    ann = sig.parameters["registry"].annotation
    assert ann is not inspect.Parameter.empty
    assert get_type_hints(run_pipeline)["registry"] == Registry | None


PROFILE_YAML = """\
name: profile-pipeline
llm:
  model: openai/deepseek-flash
  base_url: https://api.deepseek.com
  api_key_env: TEST_LLM_KEY
llms:
  review:
    model: openai/review-model
    api_key_env: REVIEW_KEY
state_dir: .pr
agents_dir: sdk_agents
deps_policy: open
steps:
  - name: dev
    agent: dev
    produces: implementation-summary.md
    on_pass: review
  - name: review
    agent: review
    llm: review
    artifact: review-findings.md
    verdicts: { pass: APPROVED, fail: NEEDS CHANGES }
    on_pass: success
"""


def _load_yaml(tmp_path, yaml_text):
    p = tmp_path / "pipeline.yaml"
    p.write_text(yaml_text)
    return load_config(p)


class TestLlmProfileEagerBuild:
    """054 (D7): referenced profiles are built eagerly at run start - a
    missing key fails there, not mid-run; unreferenced profiles are not
    checked."""

    def test_referenced_profile_built(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TEST_LLM_KEY", "sk-default")
        monkeypatch.setenv("REVIEW_KEY", "sk-review")
        cfg = _load_yaml(tmp_path, PROFILE_YAML)

        llms = _build_profile_llms(cfg)

        assert list(llms) == ["review"]
        assert llms["review"].model == "openai/review-model"

    def test_referenced_profile_missing_key_fails(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TEST_LLM_KEY", "sk-default")
        monkeypatch.delenv("REVIEW_KEY", raising=False)
        cfg = _load_yaml(tmp_path, PROFILE_YAML)

        with pytest.raises(RuntimeError, match="REVIEW_KEY"):
            _build_profile_llms(cfg)

    def test_unreferenced_profile_key_not_checked(self, tmp_path, monkeypatch):
        monkeypatch.setenv("TEST_LLM_KEY", "sk-default")
        monkeypatch.delenv("REVIEW_KEY", raising=False)
        yaml_text = PROFILE_YAML.replace("    llm: review\n", "")
        cfg = _load_yaml(tmp_path, yaml_text)

        assert _build_profile_llms(cfg) == {}


COMPANION_YAML = """\
name: companion-run
llm:
  model: openai/deepseek-flash
  base_url: https://api.deepseek.com
  api_key_env: TEST_LLM_KEY
state_dir: .pr
agents_dir: sdk_agents
deps_policy: open
companions:
  platform:
    path: ${COMPANION_ROOT}/platform
steps:
  - name: probe
    command: echo hi
    companions: [platform]
    on_pass: success
"""


class TestRunCompanions:
    def _repo(self, tmp_path, monkeypatch):
        repo = tmp_path / "repo"
        repo.mkdir()
        (repo / "pipeline.yaml").write_text(COMPANION_YAML)
        (repo / "plan.md").write_text("THE PLAN")
        git(repo, "init")
        git(repo, "config", "user.email", "test@example.com")
        git(repo, "config", "user.name", "Test")
        git(repo, "add", "-A")
        git(repo, "commit", "-m", "init")
        monkeypatch.chdir(repo)
        monkeypatch.setenv("TEST_LLM_KEY", "sk-test")
        return repo

    def test_run_resolves_and_announces_companions(
            self, tmp_path, monkeypatch, fake_sandbox, capsys):
        repo = self._repo(tmp_path, monkeypatch)
        platform = tmp_path / "companions" / "platform"
        platform.mkdir(parents=True)
        monkeypatch.setenv("COMPANION_ROOT", str(tmp_path / "companions"))
        ok, _ = run_pipeline("pipeline.yaml", args())
        assert ok
        out = capsys.readouterr().out
        assert f"[companions] platform -> /companions/platform" in out
        request = fake_sandbox.requests[-1]
        (companion,) = request.companions.companions
        assert companion.host_path == platform.resolve()

    def test_run_fails_before_start_on_unset_companion_env(
            self, tmp_path, monkeypatch, fake_sandbox):
        self._repo(tmp_path, monkeypatch)
        monkeypatch.delenv("COMPANION_ROOT", raising=False)
        with pytest.raises(ValueError, match="platform.*COMPANION_ROOT"):
            run_pipeline("pipeline.yaml", args())
        assert fake_sandbox.requests == []

RESUME_PRELUDE_YAML = """\
name: resume-prelude
llm:
  model: openai/deepseek-flash
  base_url: https://api.deepseek.com
  api_key_env: TEST_LLM_KEY
state_dir: .pr
max_attempts: 3
agents_dir: sdk_agents
deps_policy: open
steps:
  - name: deps
    command: deps-cmd
    rerun_on_resume: true
    on_pass: dev
  - name: dev
    agent: dev
    produces: implementation-summary.md
    on_pass: test
  - name: test
    command: test-cmd
    on_pass: commit
  - name: commit
    action: commit
    params: { message: "feat: construct {subject} (agent dev loop)" }
    on_pass: success
"""

MULTI_PRELUDE_YAML = RESUME_PRELUDE_YAML.replace(
    "  - name: deps\n"
    "    command: deps-cmd\n"
    "    rerun_on_resume: true\n"
    "    on_pass: dev\n",
    "  - name: deps-one\n"
    "    command: deps-one-cmd\n"
    "    rerun_on_resume: true\n"
    "    on_pass: deps-two\n"
    "  - name: deps-two\n"
    "    command: deps-two-cmd\n"
    "    rerun_on_resume: true\n"
    "    on_pass: dev\n",
)

BUMP_PRELUDE_YAML = """\
name: bump-prelude
llm:
  model: openai/deepseek-flash
  base_url: https://api.deepseek.com
  api_key_env: TEST_LLM_KEY
state_dir: .pr
max_attempts: 3
agents_dir: sdk_agents
deps_policy: open
steps:
  - name: deps
    command: deps-cmd
    rerun_on_resume: true
    on_pass: dev
  - name: dev
    agent: dev
    produces: implementation-summary.md
    on_pass: test
  - name: test
    command: test-cmd
    on_pass: success
    on_fail: { goto: dev, retry: true }
"""


class _PreludeHarness:
    """A scriptable FakeSandbox handler for the resume-prelude pipelines.

    deps commands write a marker; the test command passes only while the
    marker exists (or, in ``bump`` phase, only once deps has re-run). Records
    every command in call order so tests can assert prelude ordering."""

    def __init__(self, first_test: str | None = None):
        self.calls: dict[str, int] = {}
        self.order: list[str] = []
        self.first_test = first_test
        self.phase = "fresh"

    def handler(self, request):
        from fabriek.backends.docker.backend import SandboxError
        joined = " ".join(request.argv)
        for name in ("deps-one", "deps-two", "deps"):
            if f"{name}-cmd" in joined:
                self.calls[name] = self.calls.get(name, 0) + 1
                self.order.append(name)
                marker = Path(".pr/deps.marker")
                marker.parent.mkdir(parents=True, exist_ok=True)
                marker.write_text("built")
                return (0, f"{name} ok", False)
        if "test-cmd" in joined:
            self.calls["test"] = self.calls.get("test", 0) + 1
            self.order.append("test")
            if self.first_test == "crash" and self.calls["test"] == 1:
                raise KeyboardInterrupt()
            if self.first_test == "error" and self.calls["test"] == 1:
                raise SandboxError("AE-SBX-999: boom")
            if self.phase == "bump":
                return (0 if self.calls.get("deps", 0) >= 2 else 1, "test out",
                        False)
            ok = Path(".pr/deps.marker").exists()
            return (0 if ok else 1, "test out", False)
        return (0, "", False)


def _site(repo: Path, name: str, text: str) -> None:
    (repo / name).write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-m", f"add {name}")


def _runtime(repo: Path, name: str):
    cfg = load_config(Path(name))
    registry = default_registry()
    load_extensions(cfg.extensions, registry)
    return Runtime(cfg=cfg, registry=registry, llm=build_llm(cfg.llm),
                   agents_dir=repo / "sdk_agents", state_dir=repo / ".pr",
                   workspace=repo)


def _thread_id(repo: Path) -> str:
    db = repo / ".pr" / "loop-checkpoints-v2.sqlite"
    with sqlite3.connect(db) as conn:
        (tid,) = conn.execute(
            "SELECT DISTINCT thread_id FROM checkpoints").fetchone()
    return tid


def _final_values(repo: Path, tid: str) -> dict:
    from langgraph.checkpoint.sqlite import SqliteSaver
    db = repo / ".pr" / "loop-checkpoints-v2.sqlite"
    with SqliteSaver.from_conn_string(str(db)) as reader:
        return reader.get_tuple(
            {"configurable": {"thread_id": tid}}
        ).checkpoint["channel_values"]


class TestResumePrelude:
    def test_fresh_run_runs_prelude_step_once(self, repo, fake_agents,
                                              fake_sandbox):
        _site(repo, "resume.yaml", RESUME_PRELUDE_YAML)
        harness = _PreludeHarness()
        fake_sandbox.script(harness.handler)
        fake_agents.set("dev", [("write", "implementation-summary.md", "built")])
        ok, attempts = run_pipeline("resume.yaml", args())
        assert (ok, attempts) == (True, 1)
        assert harness.calls["deps"] == 1

    def test_crash_resume_reruns_prelude_step(self, repo, fake_agents,
                                              fake_sandbox):
        _site(repo, "resume.yaml", RESUME_PRELUDE_YAML)
        harness = _PreludeHarness(first_test="crash")
        fake_sandbox.script(harness.handler)
        fake_agents.set("dev", [("write", "implementation-summary.md", "built")])
        with pytest.raises(KeyboardInterrupt):
            run_pipeline("resume.yaml", args())

        (repo / ".pr" / "deps.marker").unlink()
        ok, attempts = run_pipeline(
            "resume.yaml", args(plan=None, resume=_thread_id(repo)))
        assert ok is True
        assert harness.calls["deps"] == 2
        assert harness.calls["test"] == 2
        assert fake_agents.agents_called() == ["dev"]
        assert harness.order[-2:] == ["deps", "test"]
        assert git(repo, "log", "-1", "--pretty=%s") == \
            "feat: construct plan plan.md (agent dev loop)"

    def test_hard_failure_resume_reruns_prelude_step(self, repo, fake_agents,
                                                     fake_sandbox):
        _site(repo, "resume.yaml", RESUME_PRELUDE_YAML)
        harness = _PreludeHarness(first_test="error")
        fake_sandbox.script(harness.handler)
        fake_agents.set("dev", [("write", "implementation-summary.md", "built")])
        ok, attempts = run_pipeline("resume.yaml", args())
        assert ok is False

        (repo / ".pr" / "deps.marker").unlink()
        from langgraph.checkpoint.sqlite import SqliteSaver
        tid = _thread_id(repo)
        runtime = _runtime(repo, "resume.yaml")
        with SqliteSaver.from_conn_string(
                str(repo / ".pr" / "loop-checkpoints-v2.sqlite")) as saver:
            graph = build_graph(runtime, saver)
            graph.update_state(
                {"configurable": {"thread_id": tid}},
                {"notes": ["pre-resume-note"],
                 "mechanical_notes": ["pre-resume-mech"]})

        ok, attempts = run_pipeline(
            "resume.yaml", args(plan=None, resume=tid))
        assert ok is True
        assert harness.calls["deps"] == 2
        assert fake_agents.agents_called() == ["dev"]

        from langgraph.checkpoint.sqlite import SqliteSaver
        db = repo / ".pr" / "loop-checkpoints-v2.sqlite"
        with SqliteSaver.from_conn_string(str(db)) as reader:
            values = reader.get_tuple(
                {"configurable": {"thread_id": tid}}
            ).checkpoint["channel_values"]
        assert values["notes"].count("pre-resume-note") == 1
        assert values["mechanical_notes"].count("pre-resume-mech") == 1

    def test_resume_runs_multiple_prelude_steps_in_order(self, repo, fake_agents,
                                                        fake_sandbox):
        _site(repo, "multi.yaml", MULTI_PRELUDE_YAML)
        harness = _PreludeHarness(first_test="crash")
        fake_sandbox.script(harness.handler)
        fake_agents.set("dev", [("write", "implementation-summary.md", "built")])
        with pytest.raises(KeyboardInterrupt):
            run_pipeline("multi.yaml", args())

        (repo / ".pr" / "deps.marker").unlink()
        before = len(harness.order)
        ok, attempts = run_pipeline(
            "multi.yaml", args(plan=None, resume=_thread_id(repo)))
        assert ok is True
        assert harness.calls["deps-one"] == 2
        assert harness.calls["deps-two"] == 2
        assert harness.order[before:] == ["deps-one", "deps-two", "test"]

    def test_crash_during_bump_resume_reruns_prelude_step(self, repo,
                                                          fake_agents,
                                                          fake_sandbox):
        _site(repo, "bump.yaml", BUMP_PRELUDE_YAML)
        harness = _PreludeHarness()
        fake_sandbox.script(harness.handler)
        fake_agents.set("dev", [("write", "implementation-summary.md", "built")])
        ok, _attempts = run_pipeline("bump.yaml", args())
        assert ok is True
        assert harness.calls["deps"] == 1

        (repo / ".pr" / "deps.marker").unlink()
        from langgraph.checkpoint.sqlite import SqliteSaver
        tid = _thread_id(repo)
        runtime = _runtime(repo, "bump.yaml")
        with SqliteSaver.from_conn_string(
                str(repo / ".pr" / "loop-checkpoints-v2.sqlite")) as saver:
            graph = build_graph(runtime, saver)
            graph.update_state(
                {"configurable": {"thread_id": tid}},
                {"failed": False, "step_verdicts": {"test": "fail"},
                 "retry_target": "dev", "attempt": 1},
                as_node="test")
            assert graph.get_state(
                {"configurable": {"thread_id": tid}}).next == ("bump",)

        harness.phase = "bump"
        ok, _attempts = run_pipeline(
            "bump.yaml", args(plan=None, resume=tid))
        assert ok is True
        assert harness.calls["deps"] == 2
        assert harness.order[-2:] == ["deps", "test"]

        from langgraph.checkpoint.sqlite import SqliteSaver
        db = repo / ".pr" / "loop-checkpoints-v2.sqlite"
        with SqliteSaver.from_conn_string(str(db)) as reader:
            values = reader.get_tuple(
                {"configurable": {"thread_id": tid}}
            ).checkpoint["channel_values"]
        assert values["attempt"] == 2


class TestStepEmission:
    def _steps(self, out: str, token: str) -> list[str]:
        steps = []
        for line in out.splitlines():
            parsed = parse_step_line(line, token)
            if parsed is not None:
                steps.append(parsed["step"])
        return steps

    def test_stream_emits_configured_steps_in_order(self, repo, fake_agents,
                                                    monkeypatch, capsys):
        script_all_pass(fake_agents)
        monkeypatch.setenv(TOKEN_ENV, "tok")
        monkeypatch.setenv(FANOUT_SLUG_ENV, "unit")
        ok, attempts = run_pipeline("pipeline.yaml", args(), viz_bus=VizBus())
        assert (ok, attempts) == (True, 1)
        assert self._steps(capsys.readouterr().out, "tok") == [
            "dev", "check", "review", "qa", "commit"]

    def test_retry_emits_no_internal_bump_or_success_step(
            self, repo, fake_agents, monkeypatch, capsys):
        script_all_pass(fake_agents)
        fake_agents.set("check", [
            ("write", "ci-fix.md", "VERDICT: FAIL"),
            ("write", "ci-fix.md", "VERDICT: PASS"),
        ])
        monkeypatch.setenv(TOKEN_ENV, "tok")
        monkeypatch.setenv(FANOUT_SLUG_ENV, "unit")
        bus = VizBus()
        ok, attempts = run_pipeline("pipeline.yaml", args(), viz_bus=bus)
        assert (ok, attempts) == (True, 2)
        started = [event["node"] for event in drain_events(bus)
                   if event["type"] == "node_started"]
        assert "bump" in started
        steps = self._steps(capsys.readouterr().out, "tok")
        assert steps == ["dev", "check", "dev", "check", "review", "qa",
                         "commit"]
        assert "bump" not in steps and "success" not in steps

    def test_no_slug_emits_no_step_lines(self, repo, fake_agents,
                                         monkeypatch, capsys):
        script_all_pass(fake_agents)
        monkeypatch.setenv(TOKEN_ENV, "tok")
        monkeypatch.delenv(FANOUT_SLUG_ENV, raising=False)
        ok, attempts = run_pipeline("pipeline.yaml", args(), viz_bus=VizBus())
        assert (ok, attempts) == (True, 1)
        emitted = [line for line in capsys.readouterr().out.splitlines()
                   if line.startswith(STEP_PREFIX)]
        assert emitted == []


def _router_runtime(repo: Path, cfg):
    return Runtime(
        cfg=cfg, registry=default_registry(),
        llm=build_llm(cfg.llm), agents_dir=repo / "sdk_agents",
        state_dir=repo / ".pr", workspace=repo)


class TestVerdictRetryRouter:
    def _router(self, repo, cfg=None, step_index=1):
        cfg = cfg or load_config(Path("pipeline.yaml"))
        runtime = _router_runtime(repo, cfg)
        return make_router(runtime, cfg.steps[step_index])

    def _state(self, **over):
        state = {
            "failed": False, "attempt": 1, "max_attempts": 3,
            "step_verdicts": {"check": None},
            "retry_target": None,
            "verdict_retry_counts": {"check": 1},
        }
        state.update(over)
        return state

    def test_pending_retry_self_loops_at_attempt_cap(self, repo):
        router = self._router(repo)
        state = self._state(attempt=3, max_attempts=3)
        assert router(state) == "check"

    def test_failed_at_budget_returns_end(self, repo):
        router = self._router(repo)
        state = self._state(
            failed=True, failure_class="no_verdict_tool")
        assert router(state) == END

    def test_absent_counts_behave_as_zero(self, repo):
        router = self._router(repo)
        state = self._state(verdict_retry_counts={}, retry_target="check")
        assert router(state) == "bump"

    def test_capture_error_retry_on_one_step_verdict_pipeline_does_not_self_loop(
            self, repo):
        cfg = PipelineConfig.model_validate({
            "name": "one", "llm": {"model": "m",
                                      "api_key_env": "TEST_LLM_KEY"},
            "agents_dir": "sdk_agents", "lockfiles": ["uv.lock"],
            "steps": [{
                "name": "check", "agent": "check",
                "artifact": "ci-fix.md",
                "verdicts": {"pass": "PASS", "fail": "FAIL"},
                "on_pass": "success",
                "on_fail": {"goto": "check", "retry": True},
            }]})
        router = self._router(repo, cfg=cfg, step_index=0)
        state = {
            "failed": False, "attempt": 1, "max_attempts": 3,
            "step_verdicts": {"check": None},
            "retry_target": "check",
            "verdict_retry_counts": {},
        }
        assert router(state) == "bump"

    def test_retry_pending_with_stale_retry_target_still_self_loops(
            self, repo):
        router = self._router(repo)
        state = self._state(
            verdict_retry_counts={"check": 1}, retry_target="dev")
        assert router(state) == "check"


class TestVerdictRetryGraphRuns:
    def test_review_verdict_error_once_then_valid_reaches_next_step(
            self, repo, fake_agents):
        script_all_pass(fake_agents)
        fake_agents.set("review", [
            ("write", "review-findings.md", "undecided prose"),
            ("write", "review-findings.md", "VERDICT: APPROVED"),
        ])
        ok, attempts = run_pipeline("pipeline.yaml", args())
        assert (ok, attempts) == (True, 1)
        assert fake_agents.agents_called() == [
            "dev", "check", "review", "review", "qa"]
        assert "review-findings.md" in fake_agents.messages_for("review")[1]

    def test_hard_failed_resume_gets_a_fresh_retry_budget_and_clean_failure_class(
            self, repo, fake_agents):
        script_all_pass(fake_agents)
        missing = ("write", "ci-fix.md", "still undecided")
        fake_agents.set("check", [missing, missing, missing, missing, missing,
                                  ("write", "ci-fix.md", "VERDICT: PASS")])
        ok, attempts = run_pipeline("pipeline.yaml", args())
        assert (ok, attempts) == (False, 1)
        err = repo / ".pr" / "last-error.md"
        assert err.exists() and "no_verdict_tool" in err.read_text()
        values = _final_values(repo, _thread_id(repo))
        assert values["failure_class"] == "no_verdict_tool"
        assert values["verdict_retry_counts"]["check"] == 2

        ok, attempts = run_pipeline(
            "pipeline.yaml", args(plan=None, resume=_thread_id(repo)))
        assert (ok, attempts) == (True, 1)
        assert fake_agents.agents_called() == [
            "dev", "check", "check", "check",
            "check", "check", "check", "review", "qa"]
        values = _final_values(repo, _thread_id(repo))
        assert values["failure_class"] is None
        assert values["verdict_retry_counts"]["check"] == 0
        assert err.exists() and "no_verdict_tool" in err.read_text()

    def test_pending_node_resume_keeps_the_retry_count(
            self, repo, fake_agents):
        script_all_pass(fake_agents)
        fake_agents.set("check", [
            ("verdict_error", "no_verdict_tool", "no call", "prose"),
            ("crash",),
            ("verdict_error", "no_verdict_tool", "no call", "prose"),
            ("write", "ci-fix.md", "VERDICT: PASS"),
        ])
        with pytest.raises(KeyboardInterrupt):
            run_pipeline("pipeline.yaml", args())
        values = _final_values(repo, _thread_id(repo))
        assert values["verdict_retry_counts"]["check"] == 1

        ok, attempts = run_pipeline(
            "pipeline.yaml", args(plan=None, resume=_thread_id(repo)))
        assert (ok, attempts) == (True, 1)
        last_msg = fake_agents.messages_for("check")[-1]
        assert "verdict retry 2 of 2" in last_msg
        assert "verdict retry 1 of 2" in last_msg

"""Stage nodes, routers, context assembly, and the run_agent port.

The consumer hardcoded stages (dev/test/review/qa + bump) become per-step node
and router closures built from the pipeline config; the fixed policies
(hygiene, verdict-first truncation, unclear-verdict retry, notes) stay here."""

import dataclasses
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from langgraph.graph import END
from openhands.sdk import LLM
from openhands.sdk.conversation.state import ConversationExecutionStatus
from openhands.sdk.event.llm_convertible.action import ActionEvent
from openhands.sdk.llm.message import MessageToolCall, TextContent
from openhands.sdk.tool.builtins.finish import FinishAction

from fabriek.core.run import Run
from fabriek.core.config import PipelineConfig
from fabriek.core.execution.companions import Companion, CompanionSet
from fabriek.backends.docker.backend import SandboxError
from fabriek.engine.registry import Registry, default_registry
from fabriek.engine.stages import (
    ARTIFACT_CONTEXT_CAP, Runtime, _provision_step, _run_command, build_context,
    make_action_node, make_agent_node, make_bump_node, make_command_node,
    make_router,
)
from fabriek.engine.visualizer import NoRuleVisualizer


def make_cfg(steps, **over):
    base = {"name": "t", "llm": {"model": "m", "api_key_env": "K"},
            "agents_dir": "agents", "lockfiles": ["uv.lock"], "steps": steps}
    base.update(over)
    return PipelineConfig.model_validate(base)


STEPS = [
    {"name": "dev", "agent": "dev", "produces": ["implementation-summary.md"],
     "on_pass": "check"},
    {"name": "check", "agent": "check", "artifact": "ci-fix.md",
     "verdicts": {"pass": "PASS", "fail": "FAIL"},
     "on_pass": "review", "on_fail": {"goto": "dev", "retry": True}},
    {"name": "review", "agent": "review", "artifact": "review-findings.md",
     "verdicts": {"pass": "APPROVED", "fail": "NEEDS CHANGES"},
     "on_pass": "success"},  # no on_fail - fail is fatal, unclear retries entry
]


@pytest.fixture
def runtime(tmp_path, fake_sandbox):
    state_dir = tmp_path / ".pr"
    state_dir.mkdir()
    return Runtime(cfg=make_cfg(STEPS), registry=default_registry(),
                   llm=LLM(model="openai/test-model", api_key="sk-test"),
                   agents_dir=tmp_path / "agents", state_dir=state_dir,
                   workspace=tmp_path, sandbox=fake_sandbox,
                   run=Run.start("plan plan.md", "pipeline.yaml", 3,
                                 run_id="r1"))


def make_state(**over):
    state = {"subject": "plan plan.md", "docs": {"plan.md": "THE PLAN"},
             "artifacts": {}, "attempt": 1, "max_attempts": 3, "notes": [],
             "failed": False, "outcome": None, "commit_allowed": False,
             "step_verdicts": {}, "retry_target": None, "thread_id": "t1"}
    state.update(over)
    return state


def _stage_view(update):
    """Compare the stage update without the live attempt record."""
    return {k: v for k, v in update.items() if k != "step_attempts"}


class TestBuildContext:
    def test_subject_docs_and_generated_output_paths(self, runtime):
        ctx = build_context(runtime, {"plan.md": "THE PLAN", "std.yaml": "STD"},
                            "plan plan.md", [])
        assert "You are working on plan plan.md." in ctx
        assert "## plan.md\n\nTHE PLAN" in ctx
        assert "## std.yaml\n\nSTD" in ctx
        assert "## Expected output paths" in ctx
        assert "dev agent writes: `.pr/implementation-summary.md`" in ctx
        assert "check agent writes: `.pr/ci-fix.md`" in ctx
        assert "review agent writes: `.pr/review-findings.md`" in ctx
        assert "Previous attempt feedback" not in ctx

    def test_notes_section_only_when_notes(self, runtime):
        ctx = build_context(runtime, {}, "s", ["note one", "note two"])
        assert "## Previous attempt feedback\n\nnote one\n\nnote two" in ctx

    def test_output_paths_workspace_relative_for_subdirectory_pipeline(self, tmp_path):
        """consumer layout: the pipeline YAML lives in a subdirectory while the
        workspace is the repo root - the prompt path must reach the real
        state_dir; state_dir.name alone sends agents to the wrong directory
        (U18 burned 3 attempts on an unfindable ci-fix.md)."""
        state_dir = tmp_path / "fabriek" / ".pr"
        state_dir.mkdir(parents=True)
        rt = Runtime(cfg=make_cfg(STEPS), registry=default_registry(),
                     llm=LLM(model="openai/test-model", api_key="sk-test"),
                     agents_dir=tmp_path / "agents", state_dir=state_dir,
                     workspace=tmp_path)
        ctx = build_context(rt, {}, "s", [])
        assert "check agent writes: `fabriek/.pr/ci-fix.md`" in ctx
        assert "\\" not in ctx  # prompt paths are container-addressed → POSIX

    def test_output_paths_absolute_when_state_dir_outside_workspace(self, tmp_path):
        state_dir = tmp_path / "state" / ".pr"
        state_dir.mkdir(parents=True)
        workspace = tmp_path / "ws"
        workspace.mkdir()
        rt = Runtime(cfg=make_cfg(STEPS), registry=default_registry(),
                     llm=LLM(model="openai/test-model", api_key="sk-test"),
                     agents_dir=tmp_path / "agents", state_dir=state_dir,
                     workspace=workspace)
        ctx = build_context(rt, {}, "s", [])
        assert f"check agent writes: `{state_dir.as_posix()}/ci-fix.md`" in ctx
        assert "\\" not in ctx  # prompt paths are container-addressed → POSIX

    def test_command_step_contributes_no_output_paths(self, runtime):
        cfg = make_cfg([{"name": "dev", "agent": "dev", "produces": ["summary.md"],
                         "on_pass": "test"},
                        {"name": "test", "command": "true", "on_pass": "success"}])
        rt = dataclasses.replace(runtime, cfg=cfg)
        ctx = build_context(rt, {}, "s", [])
        assert "dev agent writes:" in ctx
        assert "test agent writes:" not in ctx

    def test_artifacts_render_one_subsection_per_artifact_in_order(self, runtime):
        ctx = build_context(runtime, {}, "s", [],
                            artifacts={"dev": "summary text",
                                       "review": "findings text"})
        assert "## Stage artifacts" in ctx
        assert "### dev\n\nsummary text" in ctx
        assert "### review\n\nfindings text" in ctx
        assert ctx.index("### dev") < ctx.index("### review")  # dict order

    def test_artifact_content_capped_with_run_state_path_marker(self, runtime):
        big = "x" * (ARTIFACT_CONTEXT_CAP + 100)
        ctx = build_context(runtime, {}, "s", [], artifacts={"dev": big})
        assert "x" * ARTIFACT_CONTEXT_CAP in ctx
        assert "x" * (ARTIFACT_CONTEXT_CAP + 100) not in ctx
        assert ("[... content truncated - full text at "
                "`.pr/implementation-summary.md`]") in ctx

    def test_no_artifacts_renders_no_section(self, runtime):
        ctx = build_context(runtime, {}, "s", [])
        assert "## Stage artifacts" not in ctx

    def test_custom_prompt_section_between_prompt_and_artifacts(self, runtime):
        ctx = build_context(runtime, {"plan.md": "THE PLAN"}, "s", [],
                            artifacts={"dev": "summary"},
                            custom_prompt="verify export first")
        assert "## Run-specific instructions\n\nverify export first" in ctx
        assert ctx.count("## Run-specific instructions") == 1
        assert ctx.index("## plan.md") < ctx.index("## Run-specific instructions")
        assert ctx.index("## Run-specific instructions") < ctx.index("## Stage artifacts")

    def test_no_custom_prompt_leaves_context_unchanged(self, runtime):
        ctx = build_context(runtime, {"plan.md": "THE PLAN"}, "s", [])
        assert "## Run-specific instructions" not in ctx


class TestDepsPolicyContext:
    def test_open_policy_injected(self, runtime):
        cfg = make_cfg(STEPS, deps_policy="open")
        rt = dataclasses.replace(runtime, cfg=cfg)
        ctx = build_context(rt, {}, "s", [])
        assert "## Dependency policy" in ctx
        assert "add the exact-pinned entry to the dependency manifest" in ctx
        assert "## Missing dependencies" not in ctx


class TestMissingDependencyFailFast:
    def _rt(self, runtime, **over):
        cfg = make_cfg(STEPS, **over)
        return dataclasses.replace(runtime, cfg=cfg)

    def test_locked_dev_declaring_missing_dep_fails_fast(self, runtime,
                                                         fake_agents):
        rt = self._rt(runtime, deps_policy="locked", lockfiles=["uv.lock"])
        fake_agents.set("dev", [("write", "implementation-summary.md",
            "Built most of it.\n\n## Missing dependencies\n\n"
            "requests==2.32.0\n")])
        update = make_agent_node(rt, rt.cfg.steps[0])(make_state())
        assert _stage_view(update) == {"failed": True, "failed_step": "dev"}
        err = (rt.state_dir / "last-error.md").read_text()
        assert "Extend `uv.lock`" in err
        assert "requests==2.32.0" in err

    def test_no_header_no_fail(self, runtime, fake_agents):
        rt = self._rt(runtime, deps_policy="locked", lockfiles=["uv.lock"])
        fake_agents.set("dev", [("write", "implementation-summary.md",
                                 "no new deps")])
        update = make_agent_node(rt, rt.cfg.steps[0])(make_state())
        assert update["failed"] is False

    def test_open_policy_does_not_fail_on_header(self, runtime, fake_agents):
        rt = self._rt(runtime, deps_policy="open")
        fake_agents.set("dev", [("write", "implementation-summary.md",
            "## Missing dependencies\n\nrequests==2.32.0\n")])
        update = make_agent_node(rt, rt.cfg.steps[0])(make_state())
        assert update["failed"] is False


class TestAgentNode:
    def test_pass_verdict(self, runtime, fake_agents):
        fake_agents.set("check", [("write", "ci-fix.md", "all good\nVERDICT: PASS\n")])
        update = make_agent_node(runtime, runtime.cfg.steps[1])(make_state())
        assert update["step_verdicts"] == {"check": "pass"}
        assert update["failed"] is False
        assert "notes" not in update

    def test_fail_verdict_surfaces_artifact_and_retry_target(self, runtime, fake_agents):
        fake_agents.set("check", [("write", "ci-fix.md", "broken build\nVERDICT: FAIL\n")])
        update = make_agent_node(runtime, runtime.cfg.steps[1])(make_state(attempt=2))
        assert update["step_verdicts"] == {"check": "fail"}
        assert update["retry_target"] == "dev"
        (note,) = update["notes"]
        assert "broken build" in note and "attempt 2" in note

    def test_no_verdicts_branch_captures_artifact(self, runtime, fake_agents):
        fake_agents.set("dev", [("write", "implementation-summary.md", "MARKER-DEV")])
        update = make_agent_node(runtime, runtime.cfg.steps[0])(make_state())
        assert update["artifacts"] == {"dev": "MARKER-DEV"}

    def test_custom_prompt_reaches_agent_message(self, runtime, fake_agents):
        cfg = make_cfg([{"name": "dev", "agent": "dev",
                         "produces": ["summary.md"],
                         "custom_prompt": "scope note", "on_pass": "success"}])
        rt = dataclasses.replace(runtime, cfg=cfg)
        fake_agents.set("dev", [("write", "summary.md", "done")])
        make_agent_node(rt, rt.cfg.steps[0])(make_state())
        (message,) = fake_agents.messages_for("dev")
        assert "## Run-specific instructions\n\nscope note" in message
        assert message.count("## Run-specific instructions") == 1

    def test_pass_verdict_captures_artifact(self, runtime, fake_agents):
        fake_agents.set("check", [("write", "ci-fix.md", "MARKER-CHECK\nVERDICT: PASS\n")])
        update = make_agent_node(runtime, runtime.cfg.steps[1])(make_state())
        assert update["artifacts"] == {"check": "MARKER-CHECK\nVERDICT: PASS\n"}

    def test_fail_verdict_captures_artifact(self, runtime, fake_agents):
        fake_agents.set("check", [("write", "ci-fix.md", "MARKER-FAIL\nVERDICT: FAIL\n")])
        update = make_agent_node(runtime, runtime.cfg.steps[1])(make_state())
        assert update["artifacts"] == {"check": "MARKER-FAIL\nVERDICT: FAIL\n"}

    def test_unverifiable_verdict_captures_artifact(self, runtime, fake_agents):
        step = make_cfg([
            {"name": "qa", "agent": "qa", "artifact": "qa-report.md",
             "verdicts": {"pass": "PASS", "fail": "FAIL",
                          "unverifiable": "UNVERIFIABLE"},
             "on_pass": "success"}]).steps[0]
        fake_agents.set("qa", [("write", "qa-report.md", "MARKER-UNVER\nVERDICT: UNVERIFIABLE\n")])
        update = make_agent_node(runtime, step)(make_state())
        assert update["artifacts"] == {"qa": "MARKER-UNVER\nVERDICT: UNVERIFIABLE\n"}

    def test_capture_error_branch_returns_no_artifacts(self, runtime, fake_agents):
        update = make_agent_node(runtime, runtime.cfg.steps[1])(make_state())
        assert "artifacts" not in update

    def test_unclear_branch_returns_no_artifacts(self, runtime, fake_agents):
        fake_agents.set("check", [("write", "ci-fix.md", "undecided")])
        update = make_agent_node(runtime, runtime.cfg.steps[1])(make_state())
        assert "artifacts" not in update

    def test_verdicts_merge_with_prior_steps(self, runtime, fake_agents):
        fake_agents.set("check", [("write", "ci-fix.md", "VERDICT: PASS")])
        state = make_state(step_verdicts={"dev": "pass"})
        update = make_agent_node(runtime, runtime.cfg.steps[1])(state)
        assert update["step_verdicts"] == {"dev": "pass", "check": "pass"}

    def test_empty_response_is_unclear(self, runtime, fake_agents):
        update = make_agent_node(runtime, runtime.cfg.steps[1])(make_state())
        assert update["step_verdicts"] == {"check": None}
        (note,) = update["notes"]
        assert "check agent produced no final response on attempt 1" in note
        assert update["retry_target"] == "dev"  # on_fail's goto

    def test_no_verdict_tool_retries_with_corrective_note(
            self, runtime, fake_agents):
        fake_agents.set("check", [("write", "ci-fix.md", "I am undecided")])
        update = make_agent_node(runtime, runtime.cfg.steps[1])(make_state())
        assert update["failed"] is False
        assert "retry_target" not in update
        assert update["step_verdicts"] == {"check": None}
        assert update["verdict_retry_counts"] == {"check": 1}
        (note,) = update["notes"]
        assert "no_verdict_tool" in note
        assert "I am undecided" in note
        assert "record_verdict" in note
        assert "`PASS`" in note and "`FAIL`" in note
        assert "verdict retry 1 of 2" in note
        assert "attempt 1, verdict retry 1 of 2 - no verdict recorded" in note
        assert not (runtime.state_dir / "last-error.md").exists()

    def test_unclear_retries_entry_step_when_no_fail_route(self, runtime, fake_agents):
        # review has no on_fail - the unclear-retry policy targets the entry step
        update = make_agent_node(runtime, runtime.cfg.steps[2])(make_state())
        assert update["retry_target"] == "dev"

    def test_verdict_first_truncation_passes(self, runtime, fake_agents):
        fake_agents.set("check", [("write_truncated", "ci-fix.md", "VERDICT: PASS")])
        update = make_agent_node(runtime, runtime.cfg.steps[1])(make_state())
        assert update["step_verdicts"] == {"check": "pass"}
        assert "notes" not in update

    def test_truncated_without_verdict_retries(self, runtime, fake_agents):
        fake_agents.set("check", [("write_truncated", "ci-fix.md", "partial findings")])
        update = make_agent_node(runtime, runtime.cfg.steps[1])(make_state())
        assert update["failed"] is False
        assert update["verdict_retry_counts"] == {"check": 1}
        (note,) = update["notes"]
        assert "partial findings" in note
        assert "no_verdict_tool" in note

    def test_agent_failure_sets_failed(self, runtime, fake_agents):
        fake_agents.set("check", [("raise",)])
        update = make_agent_node(runtime, runtime.cfg.steps[1])(make_state())
        assert _stage_view(update) == {"failed": True, "failed_step": "check"}

    def test_plain_agent_step_runs_and_continues(self, runtime, fake_agents):
        fake_agents.set("dev", [("write", "implementation-summary.md", "did the work")])
        update = make_agent_node(runtime, runtime.cfg.steps[0])(make_state())
        assert update["failed"] is False
        assert update["step_verdicts"] == {"dev": "pass"}

    def test_max_iterations_from_step(self, runtime, fake_agents):
        step = make_cfg([{"name": "qa", "agent": "qa", "artifact": "qa.md",
                          "verdicts": {"pass": "PASS", "fail": "FAIL"},
                          "max_iterations": 200, "on_pass": "success"}]).steps[0]
        make_agent_node(runtime, step)(make_state())
        assert fake_agents.calls[0]["max_iterations"] == 200

    def test_unverifiable_verdict_records_and_moves_on(self, runtime,
                                                       fake_agents, capsys):
        step = make_cfg([
            {"name": "dev", "agent": "dev", "on_pass": "qa"},
            {"name": "qa", "agent": "qa", "artifact": "qa-report.md",
             "verdicts": {"pass": "PASS", "fail": "FAIL",
                          "unverifiable": "UNVERIFIABLE"},
             "on_pass": "commit", "on_fail": {"goto": "dev", "retry": True},
             "on_unverifiable": "commit"},
            {"name": "commit", "action": "commit", "on_pass": "success"}]).steps[1]
        fake_agents.set("qa", [("write", "qa-report.md", "VERDICT: UNVERIFIABLE")])
        update = make_agent_node(runtime, step)(make_state())
        assert update["step_verdicts"] == {"qa": "unverifiable"}
        assert update["failed"] is False
        assert "notes" not in update
        assert "UNVERIFIABLE (moves on)" in capsys.readouterr().out

    def test_four_verdict_step_without_tool_call_retries(
            self, runtime, fake_agents):
        step = make_cfg([
            {"name": "qa", "agent": "qa", "artifact": "qa-report.md",
             "verdicts": {"pass": "PASS", "fail": "FAIL",
                          "unverifiable": "UNVERIFIABLE", "env": "ENV"},
             "on_pass": "success"}]).steps[0]
        fake_agents.set("qa", [("write", "qa-report.md", "undecided")])
        update = make_agent_node(runtime, step)(make_state())
        assert update["failed"] is False
        assert update["verdict_retry_counts"] == {"qa": 1}
        (note,) = update["notes"]
        assert "`UNVERIFIABLE`" in note and "`ENV`" in note

    def test_env_verdict_hard_fails_and_writes_last_error(self, runtime,
                                                          fake_agents):
        step = make_cfg([
            {"name": "qa", "agent": "qa", "artifact": "qa-report.md",
             "verdicts": {"pass": "PASS", "fail": "FAIL",
                          "unverifiable": "UNVERIFIABLE", "env": "ENV"},
             "on_pass": "success"}]).steps[0]
        fake_agents.set("qa", [("write", "qa-report.md",
                                "probe timeout\nVERDICT: ENV")])
        update = make_agent_node(runtime, step)(make_state())
        assert update["step_verdicts"] == {"qa": "env"}
        assert update["failed"] is True
        assert update["failed_step"] == "qa"
        assert "artifacts" not in update
        err = (runtime.state_dir / "last-error.md").read_text()
        assert "Environmental failure (verdict: ENV)" in err
        assert "probe timeout" in err

    def test_env_verdict_with_on_env_route_moves_without_hard_fail(
            self, runtime, fake_agents):
        step = make_cfg([
            {"name": "qa", "agent": "qa", "artifact": "qa-report.md",
             "verdicts": {"pass": "PASS", "fail": "FAIL",
                          "unverifiable": "UNVERIFIABLE", "env": "ENV"},
             "on_pass": "success", "on_env": "failure"}]).steps[0]
        fake_agents.set("qa", [("write", "qa-report.md",
                                "probe timeout\nVERDICT: ENV")])
        update = make_agent_node(runtime, step)(make_state())
        assert update["step_verdicts"] == {"qa": "env"}
        assert update["failed"] is False
        assert update["artifacts"] == {"qa": "probe timeout\nVERDICT: ENV"}
        assert "failed_step" not in update


class TestCommandNode:
    def _node(self, runtime, steps, idx=0):
        cfg = make_cfg(steps)
        rt = dataclasses.replace(runtime, cfg=cfg)
        return make_command_node(rt, cfg.steps[idx])

    def test_fail_verdict_surfaces_output_and_retry_target(self, runtime):
        node = self._node(runtime, [
            {"name": "dev", "agent": "dev", "on_pass": "test"},
            {"name": "test", "command": "printf 'FAILURE OUTPUT'; exit 1",
             "on_pass": "success", "on_fail": {"goto": "dev", "retry": True}}],
            idx=1)
        update = node(make_state())
        assert update["step_verdicts"] == {"test": "fail"}
        assert update["retry_target"] == "dev"
        (note,) = update["mechanical_notes"]
        assert "FAILURE OUTPUT" in note and "attempt 1" in note

    def test_output_printed_on_pass_and_fail(self, runtime, capsys):
        node = self._node(runtime, [{"name": "test", "command": "echo PASS_OUTPUT",
                                     "on_pass": "success"}])
        node(make_state())
        assert "PASS_OUTPUT" in capsys.readouterr().out

        node = self._node(runtime, [
            {"name": "dev", "agent": "dev", "on_pass": "test"},
            {"name": "test", "command": "echo FAIL_OUTPUT; exit 1",
             "on_pass": "success", "on_fail": "dev"}], idx=1)
        node(make_state())
        assert "FAIL_OUTPUT" in capsys.readouterr().out

    def test_timeout_fails(self, runtime):
        node = self._node(runtime, [
            {"name": "dev", "agent": "dev", "on_pass": "test"},
            {"name": "test",
             "command": f'"{sys.executable}" -c "import time; time.sleep(5)"',
             "timeout": 0.2,
             "on_pass": "success", "on_fail": {"goto": "dev", "retry": True}}],
            idx=1)
        update = node(make_state())
        assert update["step_verdicts"] == {"test": "fail"}
        (note,) = update["mechanical_notes"]
        assert "timed out" in note

    def test_timeout_reaps_the_process_tree(self, tmp_path):
        """The host-path timeout must cut the WHOLE tree short, not just the
        direct child - a shell wrapper's grandchild that survives keeps the
        pipes open and the follow-up communicate() blocks out the full sleep
        (CI-red 9.5s). kill_process_tree is unit-pinned in
        tests/test_proc.py::TestKillProcessTree."""
        _execution = _run_command(
            f'"{sys.executable}" -c "import time; time.sleep(30)"',
            tmp_path, 0.2)
        code, timed_out = _execution.exit_code, _execution.timed_out
        assert timed_out is True and code is None

    def test_workspace_is_cwd(self, runtime, capsys):
        node = self._node(runtime, [
            {"name": "test",
             "command": f'"{sys.executable}" -c "import os; print(os.getcwd())"',
             "on_pass": "success"}])
        node(make_state())
        assert os.path.realpath(runtime.workspace) in capsys.readouterr().out

    def test_run_command_exception_hard_fails(self, runtime, monkeypatch):
        node = self._node(runtime, [{"name": "test", "command": "true",
                                     "on_pass": "success"}])

        def boom(*a, **k):
            raise RuntimeError("boom")

        monkeypatch.setattr("fabriek.engine.stages._run_command", boom)
        assert _stage_view(node(make_state())) == {"failed": True, "failed_step": "test"}

    def test_command_step_passes_resolved_mount_and_egress(self, runtime):
        """unit-5: the command node resolves the step's mounts + egress into a
        MountSet + EgressPolicy and threads them through the sandbox request."""
        node = self._node(runtime, [
            {"name": "test", "command": "true", "network": True,
             "mounts": [{"path": "src", "mode": "rw"}],
             "egress": {"targets": ["pypi.org"]},
             "on_pass": "success"}])
        node(make_state())
        req = runtime.sandbox.requests[-1]
        assert req.mount_set.rw_paths() == ("src",)
        assert [t.host for t in req.egress_policy.targets] == ["pypi.org"]
        assert req.network is True

    def test_command_step_cwd_follows_export_root(self, runtime, tmp_path):
        """BR-2: with an export, the sandbox cwd is the export root (not the
        real workspace), and a `.` rw mount resolves to the whole tree."""
        export = tmp_path / "export"
        export.mkdir()
        rt = dataclasses.replace(runtime, sandbox_cwd=export)
        node = self._node(rt, [{"name": "test", "command": "true",
                                "mounts": [{"path": ".", "mode": "rw"}],
                                "on_pass": "success"}])
        node(make_state())
        req = rt.sandbox.requests[-1]
        assert req.cwd == str(export)
        assert req.mount_set.rw_paths() == (".",)

    def test_command_step_default_strict_empty_mount(self, runtime):
        """BR-1.1: a step with no mounts resolves to an empty mount set."""
        node = self._node(runtime, [{"name": "test", "command": "true",
                                     "on_pass": "success"}])
        node(make_state())
        req = runtime.sandbox.requests[-1]
        assert req.mount_set is not None and req.mount_set.mounts == ()

    def test_plain_fail_route_has_no_retry_target(self, runtime):
        node = self._node(runtime, [
            {"name": "dev", "agent": "dev", "on_pass": "test"},
            {"name": "test", "command": "false",
             "on_pass": "success", "on_fail": "dev"}], idx=1)
        update = node(make_state())
        assert update["step_verdicts"] == {"test": "fail"}
        assert "retry_target" not in update
        (note,) = update["mechanical_notes"]
        assert "attempt 1" in note


class TestRunCommandHybrid:
    """Command steps classify their command string: no shell metacharacters
    → shlex-split argv (shell=False); metacharacters → shell=True (BR-4)."""

    def test_simple_command_runs_argv_style(self, runtime):
        _execution = _run_command(
            "printf '%s' 'hello world'", runtime.workspace, 10)
        exit_code, output, timed_out = (
            _execution.exit_code, _execution.output, _execution.timed_out)
        assert exit_code == 0 and not timed_out
        assert output == "hello world"

    def test_shell_metachar_command_runs_via_shell(self, runtime):
        _execution = _run_command(
            "printf '%s\n' 'A B' | tr a-z A-Z", runtime.workspace, 10)
        exit_code, output, timed_out = (
            _execution.exit_code, _execution.output, _execution.timed_out)
        assert exit_code == 0 and not timed_out
        assert "A B" in output

    def test_shell_variable_expansion(self, runtime):
        _execution = _run_command(
            "printf '%s' $STAGE_TEST_MARKER", runtime.workspace, 10,
            env={"PATH": os.environ.get("PATH", ""),
                 "STAGE_TEST_MARKER": "expanded"})
        exit_code, output, timed_out = (
            _execution.exit_code, _execution.output, _execution.timed_out)
        assert exit_code == 0 and not timed_out
        assert output == "expanded"


class TestRouter:
    def test_failed_goes_to_end(self, runtime):
        router = make_router(runtime, runtime.cfg.steps[0])
        assert router(make_state(failed=True)) == END

    def test_plain_step_routes_on_pass(self, runtime):
        router = make_router(runtime, runtime.cfg.steps[0])
        assert router(make_state()) == "check"

    def test_pass_routes_on_pass(self, runtime):
        router = make_router(runtime, runtime.cfg.steps[1])
        assert router(make_state(step_verdicts={"check": "pass"})) == "review"

    def test_fail_retry_while_attempts_remain(self, runtime):
        router = make_router(runtime, runtime.cfg.steps[1])
        assert router(make_state(attempt=1, step_verdicts={"check": "fail"})) == "bump"

    def test_fail_retry_exhausted_ends(self, runtime):
        router = make_router(runtime, runtime.cfg.steps[1])
        assert router(make_state(attempt=3, step_verdicts={"check": "fail"})) == END

    def test_truncation_retry_requires_retry_target(self, runtime):
        router = make_router(runtime, runtime.cfg.steps[1])
        assert router(make_state(step_verdicts={"check": None})) == END
        retrying = {"check": None, "retry_target": "dev"}
        assert router(make_state(attempt=1, step_verdicts={"check": None},
                           retry_target="dev")) == "bump"
        assert router(make_state(attempt=3, step_verdicts={"check": None},
                           retry_target="dev")) == END

    def test_fail_without_route_ends(self, runtime):
        router = make_router(runtime, runtime.cfg.steps[2])  # review: no on_fail
        assert router(make_state(step_verdicts={"review": "fail"})) == END

    def test_pass_to_success_terminal(self, runtime):
        router = make_router(runtime, runtime.cfg.steps[2])
        assert router(make_state(step_verdicts={"review": "pass"})) == "success"

    def test_default_on_pass_is_next_step(self, runtime):
        cfg = make_cfg([{"name": "a", "agent": "a"}, {"name": "b", "agent": "b"}])
        runtime = dataclasses.replace(runtime, cfg=cfg)
        router = make_router(runtime, cfg.steps[0])
        assert router(make_state()) == "b"

    def test_last_step_default_on_pass_is_success(self, runtime):
        cfg = make_cfg([{"name": "a", "agent": "a"}, {"name": "b", "agent": "b"}])
        runtime = dataclasses.replace(runtime, cfg=cfg)
        router = make_router(runtime, cfg.steps[1])
        assert router(make_state()) == "success"

    def test_plain_goto_on_fail_routes_directly(self, runtime):
        cfg = make_cfg([
            {"name": "a", "agent": "a"},
            {"name": "c", "agent": "c", "artifact": "c.md",
             "verdicts": {"pass": "PASS", "fail": "FAIL"}, "on_fail": "a"},
        ])
        runtime = dataclasses.replace(runtime, cfg=cfg)
        router = make_router(runtime, cfg.steps[1])
        assert router(make_state(step_verdicts={"c": "fail"})) == "a"

    def test_unverifiable_routes_on_unverifiable(self, runtime):
        cfg = make_cfg([
            {"name": "dev", "agent": "dev", "on_pass": "qa"},
            {"name": "qa", "agent": "qa", "artifact": "qa-report.md",
             "verdicts": {"pass": "PASS", "fail": "FAIL",
                          "unverifiable": "UNVERIFIABLE"},
             "on_pass": "commit", "on_fail": {"goto": "dev", "retry": True},
             "on_unverifiable": "commit"},
            {"name": "commit", "action": "commit", "on_pass": "success"},
        ])
        runtime = dataclasses.replace(runtime, cfg=cfg)
        router = make_router(runtime, cfg.steps[1])
        assert router(make_state(step_verdicts={"qa": "unverifiable"})) == "commit"

    def test_unverifiable_falls_back_to_halt_and_never_retries(self, runtime):
        cfg = make_cfg([
            {"name": "dev", "agent": "dev", "on_pass": "qa"},
            {"name": "qa", "agent": "qa", "artifact": "qa-report.md",
             "verdicts": {"pass": "PASS", "fail": "FAIL",
                          "unverifiable": "UNVERIFIABLE"},
             "on_pass": "commit", "on_fail": {"goto": "dev", "retry": True}},
            {"name": "commit", "action": "commit", "on_pass": "success"},
        ])
        runtime = dataclasses.replace(runtime, cfg=cfg)
        router = make_router(runtime, cfg.steps[1])
        # unset on_unverifiable -> END halt; never on_pass or on_fail bump retry
        assert router(make_state(attempt=1,
                                 step_verdicts={"qa": "unverifiable"})) == END

    def test_env_routes_on_env(self, runtime):
        cfg = make_cfg([
            {"name": "dev", "agent": "dev", "on_pass": "qa"},
            {"name": "qa", "agent": "qa", "artifact": "qa-report.md",
             "verdicts": {"pass": "PASS", "fail": "FAIL",
                          "unverifiable": "UNVERIFIABLE", "env": "ENV"},
             "on_pass": "commit", "on_fail": {"goto": "dev", "retry": True},
             "on_env": "dev"},
            {"name": "commit", "action": "commit", "on_pass": "success"},
        ])
        runtime = dataclasses.replace(runtime, cfg=cfg)
        router = make_router(runtime, cfg.steps[1])
        assert router(make_state(step_verdicts={"qa": "env"})) == "dev"

    def test_env_with_on_env_failure_ends(self, runtime):
        cfg = make_cfg([
            {"name": "dev", "agent": "dev", "on_pass": "qa"},
            {"name": "qa", "agent": "qa", "artifact": "qa-report.md",
             "verdicts": {"pass": "PASS", "fail": "FAIL",
                          "unverifiable": "UNVERIFIABLE", "env": "ENV"},
             "on_pass": "commit", "on_env": "failure"},
            {"name": "commit", "action": "commit", "on_pass": "success"},
        ])
        runtime = dataclasses.replace(runtime, cfg=cfg)
        router = make_router(runtime, cfg.steps[1])
        assert router(make_state(step_verdicts={"qa": "env"})) == END

    def test_env_without_on_env_is_defensive_end(self, runtime):
        cfg = make_cfg([
            {"name": "dev", "agent": "dev", "on_pass": "qa"},
            {"name": "qa", "agent": "qa", "artifact": "qa-report.md",
             "verdicts": {"pass": "PASS", "fail": "FAIL",
                          "unverifiable": "UNVERIFIABLE", "env": "ENV"},
             "on_pass": "commit"},
            {"name": "commit", "action": "commit", "on_pass": "success"},
        ])
        runtime = dataclasses.replace(runtime, cfg=cfg)
        router = make_router(runtime, cfg.steps[1])
        assert router(make_state(step_verdicts={"qa": "env"})) == END


class TestBumpNode:
    def test_consumes_attempt_resets_verdicts_rebuilds_cleans(self, runtime):
        for stale in ("ci-fix.md", "implementation-summary.md", "last-error.md"):
            (runtime.state_dir / stale).write_text("stale")
        state = make_state(attempt=1, notes=["N1"], artifacts={"dev": "D1"},
                           step_verdicts={"check": "fail"})
        update = make_bump_node(runtime)(state)
        assert _stage_view(update) == {
            "attempt": 2, "step_verdicts": {}, "failed": False,
            "failure_class": None,
            "verdict_retry_counts": {"dev": 0, "check": 0, "review": 0}}
        assert "context" not in update  # message is rebuilt per run (027)
        for stale in ("ci-fix.md", "implementation-summary.md", "last-error.md"):
            assert not (runtime.state_dir / stale).exists()


class TestVerdictChannelRetry:
    def test_retry_removes_only_the_failed_steps_outputs(
            self, runtime, fake_agents):
        (runtime.state_dir / "implementation-summary.md").write_text("prior")
        (runtime.state_dir / "ci-fix.md").write_text("stale")
        fake_agents.set("check", [(
            "verdict_error", "no_verdict_tool", "no call", "prose")])
        update = make_agent_node(runtime, runtime.cfg.steps[1])(make_state())
        assert update["failed"] is False
        assert not (runtime.state_dir / "ci-fix.md").exists()
        assert (runtime.state_dir / "implementation-summary.md").exists()

    @pytest.mark.parametrize("code", [
        "no_verdict_tool", "invalid_verdict_value", "conflicting_verdict"])
    def test_every_verdict_channel_error_routes_into_retry(
            self, runtime, fake_agents, code):
        fake_agents.set("check", [(
            "verdict_error", code, "bad verdict channel", "prose")])
        update = make_agent_node(runtime, runtime.cfg.steps[1])(make_state())
        assert update["failed"] is False
        assert update["verdict_retry_counts"] == {"check": 1}
        assert code in update["notes"][0]

    def test_second_retry_shows_retry_two_of_two(self, runtime, fake_agents):
        fake_agents.set("check", [(
            "verdict_error", "no_verdict_tool", "no call", "prose")])
        state = make_state(verdict_retry_counts={"check": 1},
                           step_verdicts={"check": None})
        update = make_agent_node(runtime, runtime.cfg.steps[1])(state)
        assert update["failed"] is False
        assert update["verdict_retry_counts"] == {"check": 2}
        assert "verdict retry 2 of 2" in update["notes"][0]

    def test_exhausted_default_budget_halts_with_report(
            self, runtime, fake_agents):
        fake_agents.set("check", [(
            "verdict_error", "no_verdict_tool", "no call", "final prose")])
        state = make_state(verdict_retry_counts={"check": 2},
                           step_verdicts={"check": None})
        update = make_agent_node(runtime, runtime.cfg.steps[1])(state)
        assert update["failed"] is True
        assert update["failure_class"] == "no_verdict_tool"
        assert "retry_target" not in update
        report = (runtime.state_dir / "last-error.md").read_text()
        assert "no_verdict_tool" in report
        assert "final prose" in report
        assert "after 2 verdict retries" in report

    def test_configured_zero_halts_on_first_error(self, runtime, fake_agents):
        step = make_cfg([{
            "name": "review", "agent": "review",
            "artifact": "review-findings.md",
            "verdicts": {"pass": "APPROVED", "fail": "NEEDS CHANGES"},
            "verdict_retries": 0, "on_pass": "success"}]).steps[0]
        rt = dataclasses.replace(runtime, cfg=make_cfg([step]))
        fake_agents.set("review", [(
            "verdict_error", "no_verdict_tool", "no call", "prose")])
        update = make_agent_node(rt, step)(make_state())
        assert update["failed"] is True
        assert update["failure_class"] == "no_verdict_tool"
        assert "after 0 verdict retries" in (
            rt.state_dir / "last-error.md").read_text()

    def test_configured_one_halts_on_second_error(self, runtime, fake_agents):
        step = make_cfg([{
            "name": "review", "agent": "review",
            "artifact": "review-findings.md",
            "verdicts": {"pass": "APPROVED", "fail": "NEEDS CHANGES"},
            "verdict_retries": 1, "on_pass": "success"}]).steps[0]
        rt = dataclasses.replace(runtime, cfg=make_cfg([step]))
        fake_agents.set("review", [(
            "verdict_error", "no_verdict_tool", "no call", "prose")])
        first = make_agent_node(rt, step)(make_state())
        assert first["failed"] is False
        assert first["verdict_retry_counts"] == {"review": 1}
        second = make_agent_node(rt, step)(make_state(
            verdict_retry_counts={"review": 1},
            step_verdicts={"review": None}))
        assert second["failed"] is True

    @pytest.mark.parametrize("text,expected", [
        ("VERDICT: PASS", "pass"),
        ("VERDICT: FAIL", "fail"),
    ])
    def test_terminal_verdict_clears_the_retry_count(
            self, runtime, fake_agents, text, expected):
        fake_agents.set("check", [("write", "ci-fix.md", text)])
        state = make_state(verdict_retry_counts={"check": 1},
                           step_verdicts={"check": None})
        update = make_agent_node(runtime, runtime.cfg.steps[1])(state)
        assert update["step_verdicts"]["check"] == expected
        assert update["verdict_retry_counts"] == {"check": 0}

    def test_unverifiable_and_env_clear_the_retry_count(
            self, runtime, fake_agents):
        step = make_cfg([
            {"name": "qa", "agent": "qa", "artifact": "qa-report.md",
             "verdicts": {"pass": "PASS", "fail": "FAIL",
                          "unverifiable": "UNVERIFIABLE", "env": "ENV"},
             "on_pass": "success", "on_env": "success"}]).steps[0]
        rt = dataclasses.replace(
            runtime, cfg=make_cfg([step]))
        state = make_state(verdict_retry_counts={"qa": 1},
                           step_verdicts={"qa": None})
        fake_agents.set("qa", [("write", "qa-report.md",
                                "VERDICT: UNVERIFIABLE")])
        update = make_agent_node(rt, step)(state)
        assert update["step_verdicts"]["qa"] == "unverifiable"
        assert update["verdict_retry_counts"] == {"qa": 0}
        fake_agents.set("qa", [("write", "qa-report.md", "VERDICT: ENV")])
        update = make_agent_node(rt, step)(state)
        assert update["step_verdicts"]["qa"] == "env"
        assert update["verdict_retry_counts"] == {"qa": 0}

    def test_env_without_on_env_clears_the_retry_count(
            self, runtime, fake_agents):
        step = make_cfg([{
            "name": "qa", "agent": "qa", "artifact": "qa-report.md",
            "verdicts": {"pass": "PASS", "fail": "FAIL", "env": "ENV"},
            "on_pass": "success"}]).steps[0]
        rt = dataclasses.replace(runtime, cfg=make_cfg([step]))
        fake_agents.set("qa", [("write", "qa-report.md", "VERDICT: ENV")])
        update = make_agent_node(rt, step)(make_state(
            verdict_retry_counts={"qa": 1}, step_verdicts={"qa": None}))
        assert update["failed"] is True
        assert update["verdict_retry_counts"] == {"qa": 0}

    def test_capture_error_clears_the_retry_count(self, runtime, fake_agents):
        state = make_state(verdict_retry_counts={"check": 1},
                           step_verdicts={"check": None})
        update = make_agent_node(runtime, runtime.cfg.steps[1])(state)
        assert update["verdict_retry_counts"] == {"check": 0}

    def test_bump_zeroes_every_step_count(self, runtime):
        state = make_state(attempt=1, verdict_retry_counts={
            "dev": 3, "check": 2, "review": 1})
        update = make_bump_node(runtime)(state)
        assert update["verdict_retry_counts"] == {
            "dev": 0, "check": 0, "review": 0}

    def test_no_actions_still_halts_first_time(self, runtime, fake_agents):
        fake_agents.set("check", [("no_actions", "narration")])
        update = make_agent_node(runtime, runtime.cfg.steps[1])(make_state())
        assert update["failed"] is True
        assert update["failure_class"] == "no_actions"
        assert "retry_target" not in update


class TestSandboxActionNode:
    """020: consumer actions are sandbox-executed command-shaped scripts -
    the exit code is the verdict, and no consumer code runs host-side."""

    def _rt(self, runtime, script, **extra):
        reg = Registry()
        reg.add_sandbox_action("consumer", script)
        cfg = make_cfg([{"name": "consumer", "action": "consumer",
                         "on_pass": "success", **extra}])
        return dataclasses.replace(runtime, registry=reg, cfg=cfg), cfg

    def test_runs_via_sandbox_and_records_pass(self, runtime, fake_sandbox):
        rt, cfg = self._rt(runtime, "echo sandboxed")
        update = make_action_node(rt, cfg.steps[0])(make_state())
        assert update["step_verdicts"] == {"consumer": "pass"}
        assert update["failed"] is False
        assert fake_sandbox.requests
        assert fake_sandbox.requests[0].argv == ["echo", "sandboxed"]

    def test_renders_subject_and_params(self, runtime, fake_sandbox):
        rt, cfg = self._rt(runtime, "echo {subject} {greeting}",
                           params={"greeting": "hi"})
        make_action_node(rt, cfg.steps[0])(make_state())
        assert fake_sandbox.requests[0].argv == ["echo", "plan", "plan.md", "hi"]

    def test_nonzero_exit_records_fail(self, runtime, fake_sandbox):
        rt, cfg = self._rt(runtime, 'python -c "import sys; sys.exit(1)"',
                           on_fail={"goto": "success", "retry": False})
        update = make_action_node(rt, cfg.steps[0])(make_state())
        assert update["step_verdicts"] == {"consumer": "fail"}
        assert "failed" not in update
        assert "mechanical_notes" in update
        assert "notes" not in update

    def test_missing_param_fails_loud_not_silent(self, runtime, fake_sandbox):
        rt, cfg = self._rt(runtime, "echo {missing}")
        update = make_action_node(rt, cfg.steps[0])(make_state())
        assert _stage_view(update) == {"failed": True, "failed_step": "consumer"}
        assert fake_sandbox.requests == []

    def test_requires_a_sandbox(self, runtime):
        reg = Registry()
        reg.add_sandbox_action("consumer", "echo hi")
        cfg = make_cfg([{"name": "consumer", "action": "consumer",
                         "on_pass": "success"}])
        rt = dataclasses.replace(runtime, registry=reg, cfg=cfg, sandbox=None)
        with pytest.raises(ValueError, match="requires a sandbox"):
            make_action_node(rt, cfg.steps[0])


def _finish_event(message: str = "done") -> ActionEvent:
    """A real FinishTool ActionEvent (one action, so completion is structural)."""
    return ActionEvent(
        thought=[TextContent(text="wrapping up")],
        tool_name="finish",
        tool_call_id="call-finish-1",
        tool_call=MessageToolCall(
            id="call-finish-1", name="finish",
            arguments=json.dumps({"message": message}), origin="completion"),
        llm_response_id="resp-1",
        action=FinishAction(message=message),
    )


class FakeConversation:
    """Boundary stub for the SDK's network-driving Conversation."""

    def __init__(self, status, events=None, **kwargs):
        self.state = SimpleNamespace(execution_status=status,
                                     events=list(events or []))
        self.kwargs = kwargs
        self.messages = []
        self.closed = False

    def send_message(self, message):
        self.messages.append(message)

    def run(self):
        pass

    def close(self):
        self.closed = True


class TestRunAgent:
    def test_missing_agent_file_reports_last_error(self, runtime):
        result = runtime.run_agent("ghost", "msg")
        assert result.ok is False
        err = (runtime.state_dir / "last-error.md").read_text()
        assert "Agent run failed" in err and "ghost.agent.md" in err

    def _write_agent(self, runtime):
        runtime.agents_dir.mkdir()
        (runtime.agents_dir / "dev.agent.md").write_text(
            "---\nname: dev\ntools: [terminal]\n---\nDo the work.")

    def test_finished_run_is_not_truncated(self, runtime, monkeypatch):
        self._write_agent(runtime)
        convs = []
        monkeypatch.setattr(
            "fabriek.engine.stages.Conversation",
            lambda **kw: convs.append(FakeConversation(ConversationExecutionStatus.FINISHED, **kw)) or convs[-1])
        result = runtime.run_agent("dev", "the task", max_iterations=200)
        assert result.ok and not result.truncated
        (conv,) = convs
        assert conv.messages == ["the task"]
        assert conv.kwargs["max_iteration_per_run"] == 200
        assert conv.kwargs["workspace"] == str(runtime.workspace)
        assert conv.closed

    def test_run_agent_uses_no_rule_visualizer(self, runtime, monkeypatch):
        self._write_agent(runtime)
        convs = []
        monkeypatch.setattr(
            "fabriek.engine.stages.Conversation",
            lambda **kw: convs.append(FakeConversation(ConversationExecutionStatus.FINISHED, **kw)) or convs[-1])
        runtime.run_agent("dev", "the task")
        (conv,) = convs
        assert conv.kwargs["visualizer"] is NoRuleVisualizer

    def test_unfinished_run_is_truncated(self, runtime, monkeypatch):
        self._write_agent(runtime)
        monkeypatch.setattr(
            "fabriek.engine.stages.Conversation",
            lambda **kw: FakeConversation(ConversationExecutionStatus.ERROR, **kw))
        result = runtime.run_agent("dev", "msg")
        assert result.ok and result.truncated

    def test_infra_error_fails_run_without_retry(self, runtime, monkeypatch):
        self._write_agent(runtime)
        runtime.sandbox.infra_error = SandboxError("AE-SBX-019: boom")
        monkeypatch.setattr(
            "fabriek.engine.stages.Conversation",
            lambda **kw: FakeConversation(ConversationExecutionStatus.FINISHED, **kw))
        result = runtime.run_agent("dev", "msg")
        assert result.ok is False
        err = (runtime.state_dir / "last-error.md").read_text()
        assert "AE-SBX-019" in err


class TestSandboxedCommandNode:
    """Command steps route through the Sandbox (BR-1.1); git mutations are
    refused loudly (hard fail, retry loop never consulted); action steps never
    touch the sandbox (FR-2.6)."""

    def _node(self, runtime, command, **extra):
        cfg = make_cfg([{"name": "test", "command": command,
                         "on_pass": "success", **extra}])
        rt = dataclasses.replace(runtime, cfg=cfg)
        return make_command_node(rt, cfg.steps[0])

    def test_routes_through_sandbox(self, runtime, fake_sandbox):
        node = self._node(runtime, "echo routed")
        update = node(make_state())
        assert _stage_view(update) == {"step_verdicts": {"test": "pass"}, "failed": False,
                          "verified_state": {"test": "attempt 1: exit 0"}}
        assert fake_sandbox.requests
        assert fake_sandbox.requests[0].argv == ["echo", "routed"]

    def test_sandbox_env_is_resolved(self, runtime, fake_sandbox):
        cfg = make_cfg([{"name": "test", "command": "echo hi",
                         "env": {"MY_VAR": "declared"}, "on_pass": "success"}])
        rt = dataclasses.replace(runtime, cfg=cfg)
        node = make_command_node(rt, cfg.steps[0])
        node(make_state())
        assert fake_sandbox.requests[0].env["MY_VAR"] == "declared"
        assert fake_sandbox.requests[0].env["PATH"].startswith("/usr/local/bin")

    def test_network_defaults_off(self, runtime, fake_sandbox):
        node = self._node(runtime, "echo routed")
        node(make_state())
        assert fake_sandbox.requests[0].network is False

    def test_network_true_reaches_request(self, runtime, fake_sandbox):
        node = self._node(runtime, "curl https://example.com", network=True)
        node(make_state())
        assert fake_sandbox.requests[0].network is True

    def test_git_mutation_hard_fails_not_retried(self, runtime, fake_sandbox):
        cfg = make_cfg([
            {"name": "dev", "agent": "dev", "on_pass": "test"},
            {"name": "test", "command": "git commit -m x",
             "on_pass": "success", "on_fail": {"goto": "dev", "retry": True}},
        ])
        rt = dataclasses.replace(runtime, cfg=cfg)
        node = make_command_node(rt, cfg.steps[1])
        update = node(make_state())
        # blocked is blocked - a hard failure, never a retry cycle
        assert _stage_view(update) == {"failed": True, "failed_step": "test"}
        assert "notes" not in update

    def test_sandbox_infra_raise_fails_without_retry(self, runtime, fake_sandbox):
        def boom(request):
            raise SandboxError("AE-SBX-019: sandbox infrastructure failure")

        fake_sandbox.script(boom)
        cfg = make_cfg([
            {"name": "dev", "agent": "dev", "on_pass": "test"},
            {"name": "test", "command": "true",
             "on_pass": "success", "on_fail": {"goto": "dev", "retry": True}},
        ])
        rt = dataclasses.replace(runtime, cfg=cfg)
        node = make_command_node(rt, cfg.steps[1])
        update = node(make_state())
        assert _stage_view(update) == {"failed": True, "failed_step": "test"}
        assert "notes" not in update

    def test_commit_action_never_routed(self, runtime, fake_sandbox):
        hook_calls: list[str] = []
        cfg = make_cfg([{"name": "commit", "action": "commit",
                         "params": {"message": "m"}, "on_pass": "success"}])
        rt = dataclasses.replace(runtime, cfg=cfg,
                                 before_host_action=lambda: hook_calls.append("hook"))
        node = make_action_node(rt, cfg.steps[0])
        update = node(make_state(commit_allowed=False))
        assert hook_calls == ["hook"]
        assert update["verified_state"]["commit"] == (
            "skipped: worktree dirty at run start")
        assert fake_sandbox.requests == []

    def test_marked_action_hook_export_lands_in_the_commit(
            self, runtime, tmp_path, monkeypatch):
        repo = tmp_path / "repo"
        repo.mkdir()
        subprocess.run(["git", "init"], cwd=repo, check=True,
                       capture_output=True)
        subprocess.run(["git", "config", "user.email", "test@example.com"],
                       cwd=repo, check=True)
        subprocess.run(["git", "config", "user.name", "Test"], cwd=repo,
                       check=True)
        subprocess.run(["git", "config", "commit.gpgsign", "false"],
                       cwd=repo, check=True)
        (repo / "seed.txt").write_text("seed\n")
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-m", "seed"], cwd=repo, check=True,
                       capture_output=True)
        monkeypatch.chdir(repo)

        registry = Registry()
        registry.add_action("mark", lambda state, params: {},
                            requires_workspace=True)
        registry.add_action("commit", default_registry().actions["commit"],
                            requires_workspace=True)
        cfg = make_cfg([
            {"name": "mark", "action": "mark", "on_pass": "commit"},
            {"name": "commit", "action": "commit",
             "params": {"message": "feat: {subject}"}, "on_pass": "success"},
        ])

        def export_hook() -> None:
            (repo / "from-remote.txt").write_text("exported\n")

        rt = dataclasses.replace(runtime, registry=registry, cfg=cfg,
                                 before_host_action=export_hook)
        make_action_node(rt, cfg.steps[0])(make_state())
        commit_update = make_action_node(rt, cfg.steps[1])(
            make_state(commit_allowed=True))

        assert commit_update["verified_state"]["commit"].startswith("committed ")
        tracked = subprocess.run(["git", "ls-files"], cwd=repo, check=True,
                                 capture_output=True, text=True).stdout
        assert "from-remote.txt" in tracked
        log = subprocess.run(["git", "log", "-1", "--pretty=%s"], cwd=repo,
                             check=True, capture_output=True, text=True).stdout
        assert "feat: plan plan.md" in log


class TestProvisionStep:
    """052: setup runs at the step boundary via ``_provision_step`` - fresh
    every entry, only for agent/command steps with a setup hook, loud on
    failure (AE-SBX-009)."""

    @staticmethod
    def _step(kind, setup=None, env=None):
        return SimpleNamespace(kind=kind, setup=setup, env=env)

    def test_provisions_setup_before_first_turn(self):
        calls = []
        sandbox = SimpleNamespace(
            provision=lambda cmd, env=None: calls.append((cmd, env)))
        _provision_step(
            SimpleNamespace(sandbox=sandbox, sandbox_cwd=None, workspace="/w"),
            self._step("agent", "make warm", {"K": "v"}))
        assert len(calls) == 1
        assert calls[0][0] == "make warm"
        assert calls[0][1]["K"] == "v"

    def test_noop_without_setup(self):
        calls = []
        sandbox = SimpleNamespace(
            provision=lambda cmd, env=None: calls.append((cmd, env)))
        _provision_step(
            SimpleNamespace(sandbox=sandbox, sandbox_cwd=None, workspace="/w"),
            self._step("agent", None))
        assert calls == []

    def test_noop_for_brief_and_action(self):
        calls = []
        sandbox = SimpleNamespace(
            provision=lambda cmd, env=None: calls.append((cmd, env)))
        for kind in ("brief", "action"):
            _provision_step(
                SimpleNamespace(sandbox=sandbox, sandbox_cwd=None,
                                workspace="/w"),
                self._step(kind, "make warm"))
        assert calls == []

    def test_failure_propagates(self):
        def boom(cmd, env=None):
            raise SandboxError("AE-SBX-009: setup failed")

        with pytest.raises(SandboxError, match="AE-SBX-009"):
            _provision_step(
                SimpleNamespace(sandbox=SimpleNamespace(provision=boom),
                                sandbox_cwd=None, workspace="/w"),
                self._step("command", "make warm"))


class TestProvisionNodeIntegration:
    """052: the agent/command nodes run ``_provision_step`` at every entry -
    a goto-dev retry re-enters the node and re-provisions - and a setup
    failure halts the run (``{"failed": True, "failed_step": ...}``) instead
    of routing an on_fail verdict."""

    @staticmethod
    def _rt_with_setup(runtime, kind):
        step = {"name": "dev", "setup": "make warm", "on_pass": "success"}
        if kind == "agent":
            step.update({"agent": "dev", "produces": ["summary.md"]})
        else:
            step.update({"command": "true"})
        cfg = make_cfg([step])
        return dataclasses.replace(runtime, cfg=cfg), cfg.steps[0]

    def test_command_node_reprovisions_on_second_entry(self, runtime,
                                                       fake_sandbox,
                                                       monkeypatch):
        calls = []
        monkeypatch.setattr(fake_sandbox, "provision",
                            lambda cmd, env=None: calls.append((cmd, env)))
        rt, step = self._rt_with_setup(runtime, "command")
        node = make_command_node(rt, step)
        node(make_state())
        node(make_state(attempt=2))
        assert [c[0] for c in calls] == ["make warm", "make warm"]

    def test_command_node_setup_failure_halts(self, runtime, fake_sandbox,
                                              monkeypatch):
        def boom(cmd, env=None):
            raise SandboxError("AE-SBX-009: setup failed")
        monkeypatch.setattr(fake_sandbox, "provision", boom)
        rt, step = self._rt_with_setup(runtime, "command")
        update = make_command_node(rt, step)(make_state())
        assert _stage_view(update) == {"failed": True, "failed_step": "dev"}

    def test_agent_node_setup_failure_halts(self, runtime, fake_sandbox,
                                            monkeypatch):
        def boom(cmd, env=None):
            raise SandboxError("AE-SBX-009: setup failed")
        monkeypatch.setattr(fake_sandbox, "provision", boom)
        rt, step = self._rt_with_setup(runtime, "agent")
        update = make_agent_node(rt, step)(make_state())
        assert _stage_view(update) == {"failed": True, "failed_step": "dev"}


class TestRunAgentProfileSelection:
    """054 (D6/D7): a step's `llm:` selects the named profile's LLM; the
    step's reasoning_effort then overrides that profile's value."""

    def _profile_cfg(self, **step_over):
        return make_cfg(
            [{"name": "dev", "agent": "dev", "on_pass": "success", **step_over}],
            llms={"review": {"model": "review-model", "api_key_env": "REVIEW_KEY"}})

    def _write_agent(self, runtime):
        runtime.agents_dir.mkdir(exist_ok=True)
        (runtime.agents_dir / "dev.agent.md").write_text(
            "---\nname: dev\ntools: [terminal]\n---\nDo the work.")

    def _stub_conversation(self, monkeypatch):
        monkeypatch.setattr(
            "fabriek.engine.stages.Conversation",
            lambda **kw: FakeConversation(
                ConversationExecutionStatus.FINISHED,
                events=[_finish_event()], **kw))

    def test_selects_profile_llm(self, runtime, monkeypatch):
        cfg = self._profile_cfg(llm="review")
        profile_llm = LLM(model="openai/review-model", api_key="sk-review")
        runtime = dataclasses.replace(runtime, cfg=cfg,
                                      llms={"review": profile_llm})
        self._write_agent(runtime)
        self._stub_conversation(monkeypatch)
        captured = {}
        monkeypatch.setattr(
            "fabriek.engine.stages.load_agent",
            lambda agents_dir, name, llm, **kw: (captured.setdefault("llm", llm)
                                           and object()))

        result = runtime.run_agent("dev", "msg", step=cfg.steps[0])

        assert result.ok
        assert captured["llm"] is profile_llm

    def test_default_llm_without_profile(self, runtime, monkeypatch):
        cfg = self._profile_cfg()
        runtime = dataclasses.replace(runtime, cfg=cfg)
        self._write_agent(runtime)
        self._stub_conversation(monkeypatch)
        captured = {}
        monkeypatch.setattr(
            "fabriek.engine.stages.load_agent",
            lambda agents_dir, name, llm, **kw: (captured.setdefault("llm", llm)
                                           and object()))

        result = runtime.run_agent("dev", "msg", step=cfg.steps[0])

        assert result.ok
        assert captured["llm"] is runtime.llm

    def test_step_effort_rebuilds_from_profile_cfg(self, runtime, monkeypatch):
        cfg = self._profile_cfg(llm="review", reasoning_effort="high")
        profile_llm = LLM(model="openai/review-model", api_key="sk-review")
        runtime = dataclasses.replace(runtime, cfg=cfg,
                                      llms={"review": profile_llm})
        self._write_agent(runtime)
        self._stub_conversation(monkeypatch)
        build_calls = []
        monkeypatch.setattr(
            "fabriek.engine.stages.build_llm",
            lambda cfg, reasoning_effort=None: (
                build_calls.append((cfg.model, cfg.api_key_env, reasoning_effort))
                or profile_llm))
        captured = {}
        monkeypatch.setattr(
            "fabriek.engine.stages.load_agent",
            lambda agents_dir, name, llm, **kw: (captured.setdefault("llm", llm)
                                           and object()))

        result = runtime.run_agent("dev", "msg", step=cfg.steps[0])

        assert result.ok
        assert build_calls == [("review-model", "REVIEW_KEY", "high")]
        assert captured["llm"] is profile_llm



def _companion_set():
    return CompanionSet((Companion(
        name="platform", host_path=Path("/host/platform"),
        container_path="/companions/platform",
        description="Canonical request types"),))


def make_companion_runtime(tmp_path, fake_sandbox, steps, **over):
    return Runtime(cfg=make_cfg(steps, companions={
                       "platform": {"path": "/host/platform"}}, **over),
                   registry=default_registry(),
                   llm=LLM(model="openai/test-model", api_key="sk-test"),
                   agents_dir=tmp_path / "agents", state_dir=tmp_path / ".pr",
                   workspace=tmp_path, sandbox=fake_sandbox,
                   companions=_companion_set(),
                   run=Run.start("plan plan.md", "pipeline.yaml", 3,
                                 run_id="r1"))


class TestCompanionThreading:
    def test_command_step_passes_companions_to_sandbox(
            self, tmp_path, fake_sandbox):
        steps = [{"name": "test", "command": "echo hi",
                  "companions": ["platform"], "on_pass": "success"}]
        runtime = make_companion_runtime(tmp_path, fake_sandbox, steps)
        make_command_node(runtime, runtime.cfg.steps[0])(make_state())
        request = fake_sandbox.requests[-1]
        assert [c.name for c in request.companions.companions] == ["platform"]

    def test_sandbox_action_step_passes_companions_to_sandbox(
            self, tmp_path, fake_sandbox):
        steps = [{"name": "gen", "action": "gen",
                  "companions": ["platform"], "on_pass": "success"}]
        registry = default_registry()
        registry.add_sandbox_action("gen", "echo hi")
        runtime = Runtime(
            cfg=make_cfg(steps, companions={
                "platform": {"path": "/host/platform"}}),
            registry=registry,
            llm=LLM(model="openai/test-model", api_key="sk-test"),
            agents_dir=tmp_path / "agents", state_dir=tmp_path / ".pr",
            workspace=tmp_path, sandbox=fake_sandbox,
            companions=_companion_set(),
            run=Run.start("plan plan.md", "pipeline.yaml", 3,
                          run_id="r1"))
        make_action_node(runtime, runtime.cfg.steps[0])(make_state())
        request = fake_sandbox.requests[-1]
        assert [c.name for c in request.companions.companions] == ["platform"]

    def test_agent_context_lists_companion_repositories(self, tmp_path):
        runtime = make_companion_runtime(
            tmp_path, None,
            [{"name": "dev", "agent": "dev", "companions": ["platform"],
              "on_pass": "success"}])
        ctx = build_context(runtime, {}, "s",
                            companions=runtime.companions.for_step(
                                ["platform"]))
        assert "## Companion repositories (read-only)" in ctx
        assert "`/companions/platform`" in ctx
        assert "Canonical request types." in ctx

    def test_agent_context_without_companions_has_no_section(
            self, tmp_path, fake_sandbox):
        runtime = make_companion_runtime(
            tmp_path, fake_sandbox,
            [{"name": "dev", "agent": "dev", "on_pass": "success"}])
        ctx = build_context(runtime, {}, "s")
        assert "Companion repositories" not in ctx

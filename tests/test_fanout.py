"""Fanout command tests: pure planner, status table, stream matchers, and the
CLI usage surface. Child pipelines are never run here - the stream matchers
are exercised over a real pipe, and worktree creation is a real `git worktree
add` against a temp repo."""

import io
import json
import os
import signal
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from fabriek.engine import fanout as fanout_module
from fabriek.engine.extensions.aidlc import AidlcDocumentLoader
from fabriek.engine.fanout import (
    ENTRY_PREFIX, ENTRY_STARTED_PREFIX, FANOUT_LANDING_ENV, FANOUT_SLUG_ENV,
    OUTCOME_PREFIX, PARENT_TOKEN_ENV, PLANNED_PREFIX, REPO_OUTCOME_PREFIX,
    STEP_PREFIX, TOKEN_ENV, emit_step, parse_step_line,
    FanoutEntry, FanoutPlan, FanoutPlanEntry,
    FanoutStatus, FanoutUsageError, _ChildState, _child_env, _execute, _pump,
    _emit_planned_protocol, _emit_repo_protocol, _shared_flags,
    _child_shared_flags, _should_keep_alive, aggregate_exit_code,
    build_fanout_parser,
    classify_outcome, collect_fanout_entries, consume_stream, create_worktree,
    default_slug, extract_viz_url, in_loop_worktree, match_outcome_line,
    plan_fanout, render_plan, render_table, resolve_default_entries,
    resolve_repo_root, run_fanout, validate_entries,
)
from fabriek.engine.loaders import PlanDocumentLoader
from fabriek.engine.registry import Registry
from fabriek.plugin.loaders import PluginUsageError

MINIMAL_YAML = """\
name: fanout-test
llm:
  model: openai/deepseek-flash
  base_url: https://api.deepseek.com
  api_key_env: TEST_LLM_KEY
state_dir: .pr
agents_dir: sdk_agents
deps_policy: open
steps:
  - name: dev
    agent: dev
    produces: implementation-summary.md
    on_pass: success
"""


def _git(repo, *args, check=True):
    result = subprocess.run(
        ["git", "-c", "user.email=test@example.com",
         "-c", "user.name=Fanout Test", *args],
        cwd=repo, capture_output=True, text=True)
    if check and result.returncode != 0:
        raise AssertionError(result.stderr)
    return result


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "fabriek").mkdir()
    (repo / "fabriek" / "pipeline.yaml").write_text(MINIMAL_YAML)
    (repo / "fabriek" / "sdk_agents").mkdir()
    (repo / "fabriek" / "sdk_agents" / "dev.agent.md").write_text(
        "---\nname: dev\ntools: [terminal]\n---\n# Dev\n")
    (repo / "plan-a.md").write_text("# Plan A")
    (repo / "plan-b.md").write_text("# Plan B")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "init")
    return repo


def _registry_with(*loaders):
    registry = Registry()
    for loader in loaders:
        registry.add_document_loader(loader)
    return registry


def _two_entries(repo, *shared):
    return [
        FanoutEntry("a", "plan plan-a.md",
                    ("--plan", str((repo / "plan-a.md").resolve()))),
        FanoutEntry("b", "plan plan-b.md",
                    ("--plan", str((repo / "plan-b.md").resolve()))),
    ]


class TestDefaultSlug:
    def test_sanitizes_runs_to_single_hyphen(self):
        assert default_slug("My Plan (v2)!") == "My-Plan-v2"

    def test_strips_leading_and_trailing_dot_dash(self):
        assert default_slug("..--unit 8--..") == "unit-8"

    def test_collapses_dotdot_for_branch_validity(self):
        assert default_slug("a..b") == "a.b"

    def test_empty_result_is_loud(self):
        with pytest.raises(ValueError, match="slug"):
            default_slug("...")


class TestPlanLoaderFanout:
    def test_multi_registers_append(self):
        parser = build_fanout_parser(_registry_with(PlanDocumentLoader()), [])
        args = parser.parse_args(["--plan", "a.md", "--plan", "b.md"])
        assert args.plan == [Path("a.md"), Path("b.md")]

    def test_single_run_registration_is_single_valued(self):
        import argparse
        parser = argparse.ArgumentParser()
        PlanDocumentLoader().add_cli_args(parser)
        assert parser.parse_args(["--plan", "a.md"]).plan == Path("a.md")

    def test_fanout_entries_build_invocations(self, tmp_path):
        plan_a = tmp_path / "foo.md"
        plan_b = tmp_path / "bar baz.md"
        plan_a.write_text("# A")
        plan_b.write_text("# B")
        import argparse
        args = argparse.Namespace(plan=[plan_a, plan_b])

        entries = PlanDocumentLoader().fanout_entries(args)

        assert [e.slug for e in entries] == ["foo", "bar-baz"]
        assert [e.label for e in entries] == ["plan foo.md", "plan bar baz.md"]
        assert entries[0].invocation == ("--plan", str(plan_a.resolve()))

    def test_fanout_entries_missing_plan_is_usage_error(self, tmp_path):
        import argparse
        existing = tmp_path / "present.md"
        existing.write_text("# Present")
        missing = tmp_path / "plan.md."
        args = argparse.Namespace(plan=[existing, missing])

        with pytest.raises(
                FanoutUsageError, match="Plan doc not found") as excinfo:
            PlanDocumentLoader().fanout_entries(args)

        assert str(missing) in str(excinfo.value)

    def test_no_flags_yields_none(self):
        import argparse
        assert PlanDocumentLoader().fanout_entries(
            argparse.Namespace(plan=None)) is None


class TestAidlcLoaderFanout:
    def test_multi_registers_append(self):
        parser = build_fanout_parser(
            _registry_with(AidlcDocumentLoader()), [])
        args = parser.parse_args(["--aidlc-unit", "unit-8",
                                  "--aidlc-unit", "unit-9"])
        assert args.aidlc_unit == ["unit-8", "unit-9"]

    def test_fanout_entries_keep_unit_slug_verbatim(self):
        import argparse
        args = argparse.Namespace(aidlc_unit=["unit-8", "support for windows"])
        entries = AidlcDocumentLoader().fanout_entries(args)
        assert [e.slug for e in entries] == ["unit-8", "support-for-windows"]
        assert [e.label for e in entries] == [
            "unit unit-8", "unit support for windows"]
        assert entries[0].invocation == ("--aidlc-unit", "unit-8")


class TestCollectEntries:
    def test_mixed_loaders_are_registry_ordered(self, tmp_path):
        plan = tmp_path / "a.md"
        plan.write_text("# A")
        registry = _registry_with(PlanDocumentLoader(), AidlcDocumentLoader())
        argv = ["--aidlc-unit", "unit-8", "--plan", str(plan)]
        args = build_fanout_parser(registry, argv).parse_args(argv)

        entries = collect_fanout_entries(registry, args)

        assert [e.slug for e in entries] == ["a", "unit-8"]

    def test_coerces_duck_typed_entry(self):
        from types import SimpleNamespace

        class _DuckLoader:
            name = "duck"

            def fanout_entries(self, args):
                return [SimpleNamespace(slug="one", label="one",
                                        invocation=["--x", "1"])]

        registry = Registry()
        registry.document_loaders.append(_DuckLoader())

        entries = collect_fanout_entries(registry, None)

        assert isinstance(entries[0], FanoutEntry)
        assert entries[0].invocation == ("--x", "1")

    def test_bad_entry_names_loader_and_slug(self):
        from types import SimpleNamespace

        class _BadLoader:
            name = "badloader"

            def fanout_entries(self, args):
                return [SimpleNamespace(slug="x/../../escape", label="bad",
                                        invocation=())]

        registry = Registry()
        registry.document_loaders.append(_BadLoader())

        with pytest.raises(PluginUsageError, match="badloader") as excinfo:
            collect_fanout_entries(registry, None)
        assert "x/../../escape" in str(excinfo.value)


class TestValidateEntries:
    def test_zero_entries_is_valid(self):
        validate_entries([])

    def test_one_entry_is_valid(self, repo):
        validate_entries(_two_entries(repo)[:1])

    def test_duplicate_slug_names_both_entries(self):
        entries = [
            FanoutEntry("same", "plan one/foo.md", ("--plan", "one/foo.md")),
            FanoutEntry("same", "unit same", ("--aidlc-unit", "same")),
        ]
        with pytest.raises(FanoutUsageError, match="duplicate") as excinfo:
            validate_entries(entries)
        assert "plan one/foo.md" in str(excinfo.value)
        assert "unit same" in str(excinfo.value)

    @pytest.mark.parametrize("slug", [
        "x/../../escape", "a/b", "a\\b", "a@b", "..", "-a", "a-", "a..b",
        "one.lock", "", 123,
    ])
    def test_bad_slug_is_refused(self, slug):
        with pytest.raises(PluginUsageError):
            validate_entries([FanoutEntry(slug, "label", ())])

    @pytest.mark.parametrize("label", ["", "   ", 123])
    def test_bad_label_is_refused(self, label):
        with pytest.raises(PluginUsageError):
            validate_entries([FanoutEntry("ok", label, ())])

    @pytest.mark.parametrize("invocation", ["bare", ("a", 1), 123])
    def test_bad_invocation_is_refused(self, invocation):
        with pytest.raises(PluginUsageError):
            validate_entries([FanoutEntry("ok", "label", invocation)])

    def test_empty_invocation_and_list_normalization(self):
        entries = validate_entries([
            FanoutEntry("one", "label", ()),
            FanoutEntry("two", "label", ["--x", "1"]),
        ])
        assert entries[0].invocation == ()
        assert entries[1].invocation == ("--x", "1")
        assert isinstance(entries[1], FanoutEntry)


class _DefaultableLoader:
    name = "fake-default"
    defaultable = True

    def __init__(self, slug="unit-1"):
        self._slug = slug

    def add_cli_args(self, parser, *, multi=False):
        pass

    def default_source_slug(self):
        return self._slug


class _NoHookLoader:
    name = "no-hook"
    defaultable = True

    def add_cli_args(self, parser, *, multi=False):
        pass


class TestDefaultSourceResolution:
    def test_hook_resolves_one_entry(self, tmp_path):
        state = tmp_path / "aidlc-docs"
        state.mkdir()
        (state / "aidlc-state.md").write_text(
            "- **Current Stage**: CONSTRUCTION - Unit unit-7 (SCAN).\n")
        entries = resolve_default_entries(_registry_with(
            AidlcDocumentLoader(state)))
        assert [e.slug for e in entries] == ["unit-7"]
        assert entries[0].invocation == ()

    def test_ai_dlc_hook_is_none_without_state(self, tmp_path):
        loader = AidlcDocumentLoader(tmp_path / "missing")
        assert loader.default_source_slug() is None
        assert [e.slug for e in resolve_default_entries(
            _registry_with(loader))] == ["run"]

    def test_no_defaultable_loader_falls_back_to_run(self):
        entries = resolve_default_entries(_registry_with(PlanDocumentLoader()))
        assert [e.slug for e in entries] == ["run"]

    def test_loader_without_hook_falls_back_to_run(self):
        entries = resolve_default_entries(_registry_with(_NoHookLoader()))
        assert [e.slug for e in entries] == ["run"]

    def test_hook_returning_none_falls_back_to_run(self):
        entries = resolve_default_entries(
            _registry_with(_DefaultableLoader(slug=None)))
        assert [e.slug for e in entries] == ["run"]


class TestInLoopWorktree:
    def test_loop_branch_runs_in_place(self, repo):
        _git(repo, "checkout", "-q", "-b", "loop/fanout/x")
        assert in_loop_worktree(repo) is True

    def test_non_loop_branch_orchestrates(self, repo):
        assert in_loop_worktree(repo) is False

    def test_non_repo_is_not_in_place(self, tmp_path):
        assert in_loop_worktree(tmp_path) is False


class TestVizPortForwarding:
    def test_parser_accepts_and_shared_flags_forwards(self):
        parser = build_fanout_parser(_registry_with(PlanDocumentLoader()), [])
        args = parser.parse_args(["--viz-port", "9001"])
        assert args.viz_port == 9001
        assert _shared_flags(args) == ("--viz-port", "9001")

    def test_absent_viz_port_is_not_forwarded(self):
        parser = build_fanout_parser(_registry_with(PlanDocumentLoader()), [])
        assert _shared_flags(parser.parse_args([])) == ()


class TestNonCapableLoaders:
    class _OldLoader:
        name = "old"
        defaultable = False

        def add_cli_args(self, parser):
            parser.add_argument("--old-doc", default=None)

        def resolve(self, args):  # pragma: no cover - never invoked
            raise NotImplementedError

    class _HalfLoader:
        name = "half"
        defaultable = False

        def add_cli_args(self, parser, *, multi=False):
            parser.add_argument("--half-doc", default=None)

        def resolve(self, args):  # pragma: no cover - never invoked
            raise NotImplementedError

    def test_loader_without_multi_kwarg_is_refused_loudly(self):
        registry = _registry_with(self._OldLoader())
        with pytest.raises(FanoutUsageError, match="does not support fanout"):
            build_fanout_parser(registry, ["--old-doc", "x"])

    def test_loader_without_fanout_entries_is_refused_loudly(self):
        registry = _registry_with(self._HalfLoader())
        with pytest.raises(FanoutUsageError, match="does not support fanout"):
            build_fanout_parser(registry, ["--half-doc", "x"])

    def test_absent_flag_from_non_capable_loader_is_harmless(self):
        registry = _registry_with(self._OldLoader())
        parser = build_fanout_parser(registry, [])
        assert parser.parse_args([]).pipeline is None


class TestPlanner:
    def test_resolves_repo_root(self, repo):
        assert resolve_repo_root(repo).resolve() == repo.resolve()

    def test_non_repo_cwd_is_loud(self, tmp_path):
        with pytest.raises(FanoutUsageError, match="not a git repository"):
            resolve_repo_root(tmp_path)

    def test_plan_re_roots_pipeline_and_argv(self, repo, tmp_path):
        pipeline = repo / "fabriek" / "pipeline.yaml"
        plan = plan_fanout(
            _two_entries(repo), pipeline=pipeline, repo_root=repo,
            base_ref="HEAD", worktree_root=tmp_path / "wt",
            shared_flags=("--no-viz",))

        head = _git(repo, "rev-parse", "HEAD").stdout.strip()
        assert plan.base_ref == "HEAD"
        assert plan.base_commit == head
        first = plan.entries[0]
        assert first.branch == "loop/fanout/a"
        assert first.worktree == tmp_path / "wt" / "fanout-a"
        assert first.pipeline == (tmp_path / "wt" / "fanout-a"
                                  / "fabriek" / "pipeline.yaml")
        assert first.argv[:4] == (sys.executable, "-P", "-m", "fabriek")
        assert first.argv[4] == str(first.pipeline)
        assert first.argv[5:7] == ("--plan",
                                   str(first.worktree / "plan-a.md"))
        assert first.argv[-1] == "--no-viz"

    def test_pipeline_outside_repo_is_usage_error(self, repo, tmp_path):
        outside = tmp_path / "elsewhere.yaml"
        outside.write_text(MINIMAL_YAML)
        with pytest.raises(FanoutUsageError, match="inside the git repository"):
            plan_fanout(_two_entries(repo), pipeline=outside, repo_root=repo,
                        base_ref="HEAD", worktree_root=tmp_path / "wt",
                        shared_flags=())

    def test_untracked_pipeline_is_usage_error(self, repo, tmp_path):
        pipeline = repo / "fabriek" / "extra.yaml"
        pipeline.write_text(MINIMAL_YAML)
        with pytest.raises(FanoutUsageError, match="not tracked"):
            plan_fanout(_two_entries(repo), pipeline=pipeline, repo_root=repo,
                        base_ref="HEAD", worktree_root=tmp_path / "wt",
                        shared_flags=())

    def test_unknown_base_ref_is_usage_error(self, repo, tmp_path):
        pipeline = repo / "fabriek" / "pipeline.yaml"
        with pytest.raises(FanoutUsageError, match="base ref"):
            plan_fanout(_two_entries(repo), pipeline=pipeline, repo_root=repo,
                        base_ref="no-such-ref", worktree_root=tmp_path / "wt",
                        shared_flags=())

    def test_render_plan_lists_entries(self, repo, tmp_path):
        pipeline = repo / "fabriek" / "pipeline.yaml"
        plan = plan_fanout(_two_entries(repo), pipeline=pipeline,
                           repo_root=repo, base_ref="HEAD",
                           worktree_root=tmp_path / "wt", shared_flags=())
        text = render_plan(plan)
        assert "fanout plan: 2 entries" in text
        assert "loop/fanout/a" in text
        assert "loop/fanout/b" in text
        assert str(pipeline) in text or "fabriek/pipeline.yaml" in text


class TestWorktrees:
    def test_creates_branch_and_worktree(self, repo, tmp_path):
        base = _git(repo, "rev-parse", "HEAD").stdout.strip()
        worktree = tmp_path / "wt" / "a"

        error = create_worktree(repo, worktree, "loop/fanout/a", base)

        assert error is None
        assert (worktree / "fabriek" / "pipeline.yaml").is_file()
        branches = _git(repo, "branch", "--list", "loop/fanout/a").stdout
        assert "loop/fanout/a" in branches

    def test_existing_worktree_and_branch_is_reused(self, repo, tmp_path):
        base = _git(repo, "rev-parse", "HEAD").stdout.strip()
        worktree = tmp_path / "wt" / "a"
        assert create_worktree(repo, worktree, "loop/fanout/a", base) is None

        (worktree / "scratch.txt").write_text("keep me")
        error = create_worktree(repo, worktree, "loop/fanout/a", base)

        assert error is None
        assert (worktree / "scratch.txt").read_text() == "keep me"

    def test_directory_without_branch_is_usage_error(self, repo, tmp_path):
        base = _git(repo, "rev-parse", "HEAD").stdout.strip()
        worktree = tmp_path / "wt" / "a"
        worktree.mkdir(parents=True)

        with pytest.raises(FanoutUsageError, match="git worktree remove"):
            create_worktree(repo, worktree, "loop/fanout/a", base)

    def test_foreign_repo_worktree_is_refused(self, repo, tmp_path):
        base = _git(repo, "rev-parse", "HEAD").stdout.strip()
        target = tmp_path / "wt" / "shared"
        assert create_worktree(repo, target, "loop/fanout/shared",
                               base) is None

        other = tmp_path / "other"
        other.mkdir()
        _git(other, "init", "-q")
        (other / "README.md").write_text("other")
        _git(other, "add", "-A")
        _git(other, "commit", "-q", "-m", "init")
        other_base = _git(other, "rev-parse", "HEAD").stdout.strip()
        _git(other, "branch", "loop/fanout/shared", other_base)

        with pytest.raises(FanoutUsageError,
                           match="another repository") as exc:
            create_worktree(other, target, "loop/fanout/shared", other_base)

        message = str(exc.value)
        assert str(target) in message
        assert f"git worktree remove {target}" in message


class TestTable:
    def _rows(self):
        return [
            FanoutStatus("unit-8", "loop/fanout/unit-8",
                         Path("/repo/../fanout-unit-8"),
                         "http://127.0.0.1:9000", "PASSED"),
            FanoutStatus("foo", "loop/fanout/foo",
                         Path("/repo/../fanout-foo"), None, "FAILED"),
        ]

    def test_renders_every_column_and_outcome(self):
        text = render_table(self._rows(), Path("/repo"))
        lines = text.splitlines()
        assert lines[0].split() == ["slug", "branch", "worktree", "viz",
                                    "URL", "outcome"] or \
            lines[0].split() == ["slug", "branch", "worktree", "viz URL",
                                 "outcome"]
        assert "../fanout-unit-8" in text
        assert "http://127.0.0.1:9000" in text
        assert "PASSED" in text and "FAILED" in text
        assert all(len(line) for line in lines)

    def test_missing_url_renders_a_dash(self):
        assert " - " in render_table(self._rows(), Path("/repo"))

    def test_aggregate_zero_only_when_all_passed(self):
        rows = self._rows()
        assert aggregate_exit_code(rows[:1]) == 0
        assert aggregate_exit_code(rows) == 1

    def test_skipped_and_aborted_are_failures(self):
        for outcome in ("SKIPPED", "ABORTED", "FAILED"):
            row = FanoutStatus("x", "loop/fanout/x", Path("/x"), None, outcome)
            assert aggregate_exit_code([row]) == 1


class TestKeepAlive:
    def _row(self, viz_url):
        return FanoutStatus("demo", "loop/fanout/demo", Path("/repo/demo"),
                            viz_url, "PASSED" if viz_url else "FAILED")

    def test_live_viz_holds_the_process(self):
        assert _should_keep_alive(
            [self._row("http://127.0.0.1:9001")],
            no_viz=False, interrupted=False, has_children=True)

    def test_failed_rows_without_viz_do_not_hold_the_process(self):
        assert not _should_keep_alive(
            [self._row(None)],
            no_viz=False, interrupted=False, has_children=True)

    def test_no_viz_interrupt_and_no_children_do_not_hold(self):
        live = [self._row("http://127.0.0.1:9001")]
        assert not _should_keep_alive(
            live, no_viz=True, interrupted=False, has_children=True)
        assert not _should_keep_alive(
            live, no_viz=False, interrupted=True, has_children=True)
        assert not _should_keep_alive(
            live, no_viz=False, interrupted=False, has_children=False)


class TestExecuteSignalHandler:
    def _plan(self, repo, tmp_path):
        pipeline = repo / "fabriek" / "pipeline.yaml"
        entry = FanoutEntry("a", "plan a", ())
        item = FanoutPlanEntry(
            entry=entry, branch="loop/fanout/a",
            worktree=tmp_path / "wt" / "a", pipeline=pipeline,
            argv=(sys.executable, "-m", "fabriek"))
        return FanoutPlan(repo_root=repo, base_ref="HEAD",
                          base_commit="0" * 40,
                          worktree_root=tmp_path / "wt", entries=(item,))

    def test_handler_stays_installed_through_keep_alive(self, repo, tmp_path,
                                                        monkeypatch):
        from fabriek.engine.fanout import PASSED

        calls = []
        seen = {}

        class FakeProc:
            alive = True

            def poll(self):
                return None if self.alive else 0

            def terminate(self):
                self.alive = False

            def kill(self):
                self.alive = False

        class ImmediateThread:
            def __init__(self, target, args, daemon=None):
                self.target = target
                self.args = args

            def start(self):
                self.target(*self.args)

        def fake_pump(proc, slug, out, state, token, *args, **kwargs):
            state.viz_url = "http://127.0.0.1:9000"
            state.outcome = PASSED
            state.done.set()

        def fake_signal(signum, handler):
            calls.append((signum, handler))
            return "PREVIOUS"

        def fake_wait():
            seen["handler"] = calls[-1][1]

        monkeypatch.setattr(fanout_module, "create_worktree",
                            lambda *args, **kwargs: None)
        monkeypatch.setattr(fanout_module.subprocess, "Popen",
                            lambda *args, **kwargs: FakeProc())
        monkeypatch.setattr(fanout_module, "_pump", fake_pump)
        monkeypatch.setattr(fanout_module.threading, "Thread", ImmediateThread)
        monkeypatch.setattr(fanout_module.signal, "signal", fake_signal)
        monkeypatch.setattr(fanout_module, "_wait_for_interrupt", fake_wait)

        assert _execute(self._plan(repo, tmp_path), no_viz=False) == 0

        assert callable(seen["handler"]), (
            "the SIGTERM handler was restored before keep-alive")
        assert calls[-1] == (signal.SIGTERM, "PREVIOUS"), (
            "the previous SIGTERM handler was not restored after _execute")
        assert calls[0][1] is seen["handler"]


class TestStreamMatchers:
    def test_viz_url_extraction(self):
        assert extract_viz_url(
            "Live graph viz: http://127.0.0.1:8321") == "http://127.0.0.1:8321"
        assert extract_viz_url("nothing here") is None

    def test_match_outcome_line_exact_success(self):
        assert match_outcome_line(
            f"{OUTCOME_PREFIX}tok:SUCCESS", "tok") == "SUCCESS"

    def test_match_outcome_line_exact_failure(self):
        assert match_outcome_line(
            f"{OUTCOME_PREFIX}tok:FAILURE", "tok") == "FAILURE"

    def test_match_outcome_line_requires_a_status(self):
        assert match_outcome_line(f"{OUTCOME_PREFIX}tok:", "tok") is None

    def test_match_outcome_line_rejects_mid_line_token(self):
        assert match_outcome_line(
            f"prefix {OUTCOME_PREFIX}tok:SUCCESS", "tok") is None

    def test_match_outcome_line_rejects_trailing_junk(self):
        assert match_outcome_line(
            f"{OUTCOME_PREFIX}tok:SUCCESSX", "tok") is None

    def test_match_outcome_line_rejects_wrong_token(self):
        assert match_outcome_line(
            f"{OUTCOME_PREFIX}other:SUCCESS", "tok") is None

    def test_match_outcome_line_rejects_old_human_phrase(self):
        assert match_outcome_line(
            "Pipeline finished: press ctrl+c to exit", "tok") is None

    def test_classify_outcome_matrix(self):
        assert classify_outcome(finished=True, failed=False,
                                returncode=None) == "PASSED"
        assert classify_outcome(finished=True, failed=True,
                                returncode=None) == "FAILED"
        assert classify_outcome(finished=False, failed=True,
                                returncode=1) == "FAILED"
        assert classify_outcome(finished=False, failed=False,
                                returncode=0) == "PASSED"
        assert classify_outcome(finished=False, failed=False,
                                returncode=3) == "ABORTED"

    def _child(self, code):
        return subprocess.Popen(
            [sys.executable, "-c", code], stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8",
            errors="replace")

    def test_consume_stream_prefixes_and_captures_url(self):
        token = "tok1"
        child = self._child(
            "import sys, time\n"
            "print('Live graph viz: http://127.0.0.1:9001', flush=True)\n"
            f"print('{OUTCOME_PREFIX}{token}:SUCCESS', flush=True)\n"
            "time.sleep(5)\n"
            "print('after-sleep', file=sys.stderr)\n")
        out = io.StringIO()
        try:
            result = consume_stream(child.stdout, "slug1", out, token)
            assert child.poll() is None  # returned while the child is alive
            # stderr is line-buffered, so after-sleep reaches the pipe at
            # t=5s. A SUCCESS line only flushed at process exit arrives
            # after it and forces the pump to consume it first.
            assert "after-sleep" not in out.getvalue()
        finally:
            child.kill()
            child.wait()
        assert result.viz_url == "http://127.0.0.1:9001"
        assert result.finished is True
        assert result.failed is False
        assert out.getvalue().splitlines()[0].startswith("[slug1] ")

    def test_consume_stream_merges_failure_line(self):
        token = "tok2"
        child = self._child(
            "import sys, time\n"
            f"print('{OUTCOME_PREFIX}{token}:FAILURE', file=sys.stderr)\n"
            f"print('{OUTCOME_PREFIX}{token}:SUCCESS', flush=True)\n"
            "time.sleep(5)\n"
            "print('after-sleep', file=sys.stderr)\n")
        out = io.StringIO()
        try:
            result = consume_stream(child.stdout, "slug2", out, token)
            assert child.poll() is None  # returned while the child is alive
            assert "after-sleep" not in out.getvalue()
        finally:
            child.kill()
            child.wait()
        assert result.finished is True
        assert result.failed is True
        assert classify_outcome(finished=result.finished,
                                failed=result.failed,
                                returncode=None) == "FAILED"

    def test_consume_stream_phrase_line_does_not_terminate(self):
        token = "tokreg"
        lines = [
            "Pipeline finished: press ctrl+c to exit\n",
            f"{OUTCOME_PREFIX}{token}:SUCCESS\n",
            "sentinel\n",
        ]
        seen = []

        def stream():
            for line in lines:
                seen.append(line)
                yield line

        out = io.StringIO()
        result = consume_stream(stream(), "slugr", out, token)
        assert result.finished is True
        assert seen == lines[:2]

    def test_consume_stream_failure_then_eof(self):
        token = "tokf"
        child = self._child(f"print('{OUTCOME_PREFIX}{token}:FAILURE')\n")
        out = io.StringIO()
        result = consume_stream(child.stdout, "slugf", out, token)
        code = child.wait()
        assert result.failed is True
        assert result.finished is False
        assert result.eof is True
        assert classify_outcome(finished=False, failed=True,
                                returncode=code) == "FAILED"

    def test_dead_process_fallback_without_markers(self):
        child = self._child("pass")
        out = io.StringIO()
        result = consume_stream(child.stdout, "slug3", out, "tok3")
        code = child.wait()
        assert result.finished is False
        assert classify_outcome(finished=False, failed=False,
                                returncode=code) == "PASSED"

    def test_child_env_sets_token_and_inherits(self, monkeypatch):
        monkeypatch.setenv("FABRIEK_TEST_SIBLING", "kept")
        env = _child_env("fresh")
        assert env["FABRIEK_TEST_SIBLING"] == "kept"
        assert env[TOKEN_ENV] == "fresh"

    def test_child_env_overrides_preexisting_token(self, monkeypatch):
        monkeypatch.setenv(TOKEN_ENV, "stale")
        assert _child_env("fresh")[TOKEN_ENV] == "fresh"

    def test_child_env_preserves_the_landing_url(self, monkeypatch):
        url = "http://127.0.0.1:8501/fanout/fid"
        monkeypatch.setenv(FANOUT_LANDING_ENV, url)
        env = _child_env("fresh")
        assert env[FANOUT_LANDING_ENV] == url

    def test_pump_threads_token_end_to_end(self):
        token = "feedfacefeedface"
        code = (
            "import os, sys, time\n"
            f"print('{OUTCOME_PREFIX}' + os.environ['{TOKEN_ENV}']"
            " + ':SUCCESS', flush=True)\n"
            "time.sleep(5)\n"
            "print('after-sleep', file=sys.stderr)\n")
        child = subprocess.Popen(
            [sys.executable, "-c", code], stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8",
            errors="replace", env={**os.environ, TOKEN_ENV: token})
        state = _ChildState(proc=child)
        out = io.StringIO()
        try:
            _pump(child, "slugp", out, state, token)
            assert child.poll() is None  # returned while the child is alive
            assert "after-sleep" not in out.getvalue()
        finally:
            child.kill()
            child.wait()
        assert state.outcome == "PASSED"
        assert state.done.is_set()


class TestRunFanoutUsage:
    def _write(self, root):
        (root / "fabriek").mkdir(parents=True, exist_ok=True)
        (root / "fabriek" / "pipeline.yaml").write_text(MINIMAL_YAML)
        (root / "a.md").write_text("# A")
        (root / "b.md").write_text("# B")

    def test_missing_pipeline_is_exit_2(self, tmp_path, monkeypatch, capsys):
        monkeypatch.chdir(tmp_path)
        assert run_fanout(["--plan", "a.md", "--plan", "b.md"]) == 2
        assert "no pipeline" in capsys.readouterr().err

    def test_pipeline_default_backend_is_validated_before_planning(
            self, repo, monkeypatch, capsys):
        pipeline = repo / "fabriek" / "pipeline.yaml"
        pipeline.write_text(MINIMAL_YAML + "backend: missing\n")
        monkeypatch.chdir(repo)
        code = run_fanout(["fabriek/pipeline.yaml", "--dry-run"])
        assert code == 2
        assert "unknown backend 'missing'" in capsys.readouterr().err
        assert not list(repo.parent.glob("fanout-*"))
        assert _git(repo, "branch", "--list", "loop/fanout/*").stdout.strip() == ""

    def test_single_entry_is_valid(self, repo, monkeypatch, capsys):
        monkeypatch.chdir(repo)
        code = run_fanout(["fabriek/pipeline.yaml",
                           "--plan", "plan-a.md", "--dry-run"])
        assert code == 0
        assert "fanout plan: 1 entries" in capsys.readouterr().out

    def test_missing_plan_exits_2_before_any_worktree(
            self, repo, monkeypatch, capsys):
        monkeypatch.chdir(repo)
        code = run_fanout(["fabriek/pipeline.yaml",
                           "--plan", "plan-a.md.",
                           "--plan", "plan-b.md.", "--no-viz"])

        assert code == 2
        assert "Plan doc not found" in capsys.readouterr().err
        branches = _git(repo, "branch", "--list", "loop/fanout/*").stdout
        assert branches.strip() == ""
        assert not list(repo.parent.glob("fanout-*"))

    def test_single_missing_plan_exits_2(self, repo, monkeypatch, capsys):
        monkeypatch.chdir(repo)
        code = run_fanout(["fabriek/pipeline.yaml", "--plan", "plan-z.md."])

        assert code == 2
        err = capsys.readouterr().err
        assert "Plan doc not found" in err
        assert "at least two" not in err

    def test_zero_entries_resolves_a_run_entry(self, repo, monkeypatch,
                                              capsys):
        monkeypatch.chdir(repo)
        code = run_fanout(["fabriek/pipeline.yaml", "--dry-run"])
        assert code == 0
        out = capsys.readouterr().out
        assert "fanout plan: 1 entries" in out
        assert "slug:     run" in out

    def test_duplicate_slug_is_exit_2(self, repo, monkeypatch, capsys):
        (repo / "nested").mkdir()
        (repo / "nested" / "plan-a.md").write_text("# A2")
        monkeypatch.chdir(repo)
        code = run_fanout(["fabriek/pipeline.yaml",
                           "--plan", "plan-a.md",
                           "--plan", "nested/plan-a.md"])
        assert code == 2
        assert "duplicate" in capsys.readouterr().err

    def test_non_repo_cwd_is_exit_2(self, tmp_path, monkeypatch, capsys):
        self._write(tmp_path)
        monkeypatch.chdir(tmp_path)
        code = run_fanout(["fabriek/pipeline.yaml",
                           "--plan", "a.md", "--plan", "b.md"])
        assert code == 2
        assert "not a git repository" in capsys.readouterr().err

    def test_unknown_flag_is_argparse_exit_2(self, repo, monkeypatch):
        monkeypatch.chdir(repo)
        with pytest.raises(SystemExit) as excinfo:
            run_fanout(["fabriek/pipeline.yaml", "--bogus"])
        assert excinfo.value.code == 2

    def test_dry_run_prints_plan_without_creating_worktrees(
            self, repo, tmp_path, monkeypatch, capsys):
        monkeypatch.chdir(repo)
        root = tmp_path / "wt"
        code = run_fanout([
            "fabriek/pipeline.yaml",
            "--plan", "plan-a.md", "--plan", "plan-b.md",
            "--worktree-root", str(root), "--dry-run"])

        assert code == 0
        out = capsys.readouterr().out
        assert "fanout plan: 2 entries" in out
        assert "loop/fanout/plan-a" in out
        assert "loop/fanout/plan-b" in out
        assert not root.exists()

    def test_pipeline_must_precede_options(self, repo, monkeypatch, capsys):
        monkeypatch.chdir(repo)
        code = run_fanout(["--plan", "plan-a.md", "--plan", "plan-b.md",
                           "fabriek/pipeline.yaml", "--dry-run"])
        assert code == 2
        assert "before document-source options" in capsys.readouterr().err

    def test_dry_run_default_worktree_root_is_sibling_fanout_slug(
            self, repo, monkeypatch, capsys):
        monkeypatch.chdir(repo)
        code = run_fanout([
            "fabriek/pipeline.yaml",
            "--plan", "plan-a.md", "--plan", "plan-b.md", "--dry-run"])

        assert code == 0
        out = capsys.readouterr().out
        assert "fanout plan: 2 entries" in out
        assert "../fanout-plan-a" in out
        assert "../fanout-plan-b" in out
        assert str(repo.parent) in out
        assert not (repo.parent / "fanout-plan-a").exists()
        assert not (repo.parent / "fanout-plan-b").exists()

    def test_plugin_usage_error_is_exit_2_without_worktree(
            self, repo, tmp_path, monkeypatch, capsys):
        ext_dir = tmp_path / "extensions"
        ext_dir.mkdir()
        module = f"fanout_bad_{uuid.uuid4().hex[:8]}"
        (ext_dir / f"{module}.py").write_text(
            "from fabriek.plugin.loaders import FanoutEntry\n"
            "\n"
            "class Loader:\n"
            "    name = 'badloader'\n"
            "    defaultable = False\n"
            "    def add_cli_args(self, parser, *, multi=False):\n"
            "        if multi:\n"
            "            parser.add_argument('--bad', dest='bad',\n"
            "                                action='append', default=None)\n"
            "        else:\n"
            "            parser.add_argument('--bad', dest='bad', default=None)\n"
            "    def fanout_entries(self, args):\n"
            "        values = getattr(args, 'bad', None)\n"
            "        if not values:\n"
            "            return None\n"
            "        return [FanoutEntry(slug=value, label='bad', invocation=())\n"
            "                for value in values]\n"
            "    def resolve(self, args):\n"
            "        return {}, 'bad'\n"
            "\n"
            "class Extension:\n"
            "    name = 'badloader'\n"
            "    def register(self, registry):\n"
            "        registry.add_document_loader(Loader())\n",
            encoding="utf-8")
        pipeline = repo / "fabriek" / "pipeline.yaml"
        pipeline.write_text(
            MINIMAL_YAML
            + f"extensions: [{module}:Extension]\n"
            + f"extensions_dir: {ext_dir}\n")
        monkeypatch.chdir(repo)

        code = run_fanout(["fabriek/pipeline.yaml", "--bad",
                           "x/../../escape", "--dry-run"])

        assert code == 2
        err = capsys.readouterr().err
        assert err.startswith("fabriek: ")
        assert "badloader" in err
        assert "x/../../escape" in err
        assert not list(repo.parent.glob("fanout-*"))
        branches = _git(repo, "branch", "--list", "loop/fanout/*").stdout
        assert branches.strip() == ""


class TestMainEntryPoint:
    def test_python_dash_m_passes_exit_code_through(self):
        root = Path(__file__).resolve().parents[1]
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join(
            filter(None, [str(root / "src"), env.get("PYTHONPATH", "")]))
        result = subprocess.run(
            [sys.executable, "-m", "fabriek", "help"],
            cwd=root, env=env, capture_output=True, text=True)
        assert result.returncode == 0
        assert "usage: fabriek" in result.stdout


COMPANION_YAML = """\
name: fanout-companion-test
llm:
  model: openai/deepseek-flash
  base_url: https://api.deepseek.com
  api_key_env: TEST_LLM_KEY
state_dir: .pr
agents_dir: sdk_agents
deps_policy: open
companions:
  platform:
    path: __COMPANION__
    description: Shared service types
steps:
  - name: dev
    command: echo "reads /companions/platform"
    companions: [platform]
    on_pass: success
"""


class TestRunFanoutCompanions:
    """The top-level --dry-run preflight must resolve companions too, not just
    render the worktree plan."""

    def _write_pipeline(self, repo, companion):
        (repo / "fabriek" / "pipeline.yaml").write_text(
            COMPANION_YAML.replace("__COMPANION__", str(companion)))

    def test_dry_run_resolves_and_prints_companions(
            self, repo, tmp_path, monkeypatch, capsys):
        companion = tmp_path / "platform"
        companion.mkdir()
        self._write_pipeline(repo, companion)
        monkeypatch.chdir(repo)

        code = run_fanout(["fabriek/pipeline.yaml", "--plan", "plan-a.md",
                           "--dry-run"])

        assert code == 0
        out = capsys.readouterr().out
        assert "Companions:" in out
        assert (f"platform: {companion.resolve()} -> "
                "/companions/platform (ro)") in out

    def test_dry_run_missing_companion_fails(
            self, repo, tmp_path, monkeypatch, capsys):
        missing = tmp_path / "missing-platform"
        self._write_pipeline(repo, missing)
        monkeypatch.chdir(repo)

        code = run_fanout(["fabriek/pipeline.yaml", "--plan", "plan-a.md",
                           "--dry-run"])

        assert code == 1
        err = capsys.readouterr().err
        assert "platform" in err
        assert "does not exist" in err

    def test_dry_run_missing_agent_file_fails(
            self, repo, monkeypatch, capsys):
        (repo / "fabriek" / "sdk_agents" / "dev.agent.md").unlink()
        monkeypatch.chdir(repo)

        code = run_fanout(["fabriek/pipeline.yaml", "--plan", "plan-a.md",
                           "--dry-run"])

        assert code == 1
        err = capsys.readouterr().err
        assert "Agent file not found" in err
        assert "dev.agent.md" in err


class TestWorktreePrefix:
    def test_default_name_is_unchanged(self):
        from fabriek.engine.fanout import worktree_name
        assert worktree_name("unit-7") == "fanout-unit-7"

    def test_prefixed_name_uses_at_separator(self):
        from fabriek.engine.fanout import worktree_name
        assert worktree_name("unit-7", "api") == "fanout-api@unit-7"

    def test_composed_paths_cannot_collide(self, repo, tmp_path):
        from fabriek.engine.fanout import worktree_name
        first = worktree_name("unit-7", "api")
        second = worktree_name("7", "api-unit")
        assert first != second

    def test_plan_prefix_keeps_branch_and_depth(self, repo, tmp_path):
        pipeline = repo / "fabriek" / "pipeline.yaml"
        plan = plan_fanout(
            _two_entries(repo), pipeline=pipeline, repo_root=repo,
            base_ref="HEAD", worktree_root=tmp_path / "wt",
            shared_flags=(), worktree_prefix="api")
        first = plan.entries[0]
        assert first.worktree == tmp_path / "wt" / "fanout-api@a"
        assert first.branch == "loop/fanout/a"
        assert first.worktree.parent == plan.worktree_root


class TestManifestRunsTranslation:
    def _registry(self):
        registry = _registry_with(PlanDocumentLoader())
        registry.add_document_loader(TestNonCapableLoaders._HalfLoader())
        return registry

    def test_loader_owned_option_becomes_raw_argv(self):
        from fabriek.engine.fanout import translate_manifest_runs
        flags = translate_manifest_runs(
            self._registry(), '[{"plan":"docs/a.md"}]')
        assert flags == ("--plan", "docs/a.md")

    def test_unknown_and_orchestration_keys_rejected(self):
        from fabriek.engine.fanout import translate_manifest_runs
        for key in ("base-ref", "worktree-root", "max-attempts", "nope"):
            with pytest.raises(FanoutUsageError, match="unknown run option"):
                translate_manifest_runs(
                    self._registry(), '[{"%s":"x"}]' % key)

    def test_malformed_json_and_shapes_rejected(self):
        from fabriek.engine.fanout import translate_manifest_runs
        for raw in ("not json", '{"plan":"a"}', '[{"plan":1}]',
                    '[{"plan":"a","x":"b"}]', '[{}]'):
            with pytest.raises(FanoutUsageError):
                translate_manifest_runs(self._registry(), raw)

    def test_known_non_capable_option_still_refused_by_raw_argv(self):
        from fabriek.engine.fanout import translate_manifest_runs
        registry = self._registry()
        flags = translate_manifest_runs(registry, '[{"half-doc":"x"}]')
        with pytest.raises(FanoutUsageError, match="does not support fanout"):
            build_fanout_parser(registry, flags)


class TestContainment:
    def test_absolute_path_inside_repo_is_allowed(self, repo):
        from fabriek.engine.fanout import validate_entry_containment
        entries = [FanoutEntry("a", "plan a",
                               ("--plan", str((repo / "plan-a.md").resolve())))]
        validate_entry_containment(entries, repo)

    def test_absolute_path_outside_repo_is_usage_error(self, repo, tmp_path):
        from fabriek.engine.fanout import validate_entry_containment
        outside = tmp_path / "elsewhere.md"
        outside.write_text("# outside")
        entries = [FanoutEntry("a", "plan a", ("--plan", str(outside)))]

        with pytest.raises(FanoutUsageError, match="outside the repo"):
            validate_entry_containment(entries, repo)

    def test_non_path_values_are_unaffected(self, repo):
        from fabriek.engine.fanout import validate_entry_containment
        validate_entry_containment(
            [FanoutEntry("a", "unit a", ("--aidlc-unit", "unit-7"))], repo)


class TestBranchPreflight:
    def test_legacy_path_names_move_and_remove(self, repo, tmp_path):
        from fabriek.engine.fanout import create_worktree, worktree_conflict
        base = _git(repo, "rev-parse", "HEAD").stdout.strip()
        legacy = repo.parent / "fanout-a"
        assert create_worktree(repo, legacy, "loop/fanout/a", base) is None

        message = worktree_conflict(repo, tmp_path / "wt" / "fanout-api@a",
                                    "loop/fanout/a")
        assert message is not None
        assert f"git worktree move {legacy}" in message
        assert f"git worktree remove {legacy}" in message

    def test_repo_root_checkout_names_switch_or_remove(self, repo):
        from fabriek.engine.fanout import worktree_conflict
        _git(repo, "checkout", "-q", "-b", "loop/fanout/root")
        message = worktree_conflict(repo, repo.parent / "fanout-x@root",
                                    "loop/fanout/root")
        assert message is not None
        assert "switch that checkout" in message
        assert f"git worktree remove {repo}" in message

    def test_arbitrary_worktree_checkout_is_named(self, repo, tmp_path):
        from fabriek.engine.fanout import create_worktree, worktree_conflict
        base = _git(repo, "rev-parse", "HEAD").stdout.strip()
        held = tmp_path / "held"
        assert create_worktree(repo, held, "loop/fanout/held", base) is None
        message = worktree_conflict(repo, tmp_path / "wt" / "fanout-api@held",
                                    "loop/fanout/held")
        assert message is not None
        assert str(held) in message

    def test_no_conflict_when_branch_is_free_or_target_exists(self, repo,
                                                              tmp_path):
        from fabriek.engine.fanout import create_worktree, worktree_conflict
        base = _git(repo, "rev-parse", "HEAD").stdout.strip()
        assert worktree_conflict(repo, tmp_path / "wt" / "fanout-a",
                                 "loop/fanout/a") is None
        target = tmp_path / "wt" / "fanout-a"
        assert create_worktree(repo, target, "loop/fanout/a", base) is None
        assert worktree_conflict(repo, target, "loop/fanout/a") is None

    def test_dry_run_plan_conflict_is_usage_error(self, repo, tmp_path):
        from fabriek.engine.fanout import check_plan_conflicts
        base = _git(repo, "rev-parse", "HEAD").stdout.strip()
        create_worktree(repo, repo.parent / "fanout-a", "loop/fanout/a", base)
        pipeline = repo / "fabriek" / "pipeline.yaml"
        plan = plan_fanout(_two_entries(repo), pipeline=pipeline,
                           repo_root=repo, base_ref="HEAD",
                           worktree_root=tmp_path / "wt", shared_flags=())
        with pytest.raises(FanoutUsageError, match="already checked out"):
            check_plan_conflicts(plan)

    def test_dry_run_existing_target_without_branch_is_usage_error(
            self, repo, tmp_path):
        from fabriek.engine.fanout import check_plan_conflicts
        plan = _protocol_plan(repo, tmp_path)
        (tmp_path / "wt" / "a").mkdir(parents=True)

        with pytest.raises(FanoutUsageError,
                           match="branch loop/fanout/a is missing"):
            check_plan_conflicts(plan)

    def test_dry_run_existing_foreign_worktree_is_usage_error(
            self, repo, tmp_path):
        from fabriek.engine.fanout import check_plan_conflicts
        base = _git(repo, "rev-parse", "HEAD").stdout.strip()
        held = tmp_path / "held"
        assert create_worktree(repo, held, "loop/fanout/a", base) is None
        plan = _protocol_plan(repo, tmp_path)
        (tmp_path / "wt" / "a").mkdir(parents=True)

        with pytest.raises(FanoutUsageError, match="registered at"):
            check_plan_conflicts(plan)

    def test_dry_run_accepts_an_existing_registered_worktree(
            self, repo, tmp_path):
        from fabriek.engine.fanout import check_plan_conflicts
        base = _git(repo, "rev-parse", "HEAD").stdout.strip()
        plan = _protocol_plan(repo, tmp_path)
        assert create_worktree(repo, plan.entries[0].worktree,
                               plan.entries[0].branch, base) is None

        check_plan_conflicts(plan)


class TestChildEnvMetadata:
    def test_metadata_forwarded_and_orchestration_scrubbed(self, monkeypatch):
        from fabriek.engine.fanout import (
            FANOUT_ID_ENV, FANOUT_REPO_ENV, FANOUT_REPO_ID_ENV, PARENT_TOKEN_ENV,
            RUNS_ENV, _child_env,
        )
        monkeypatch.setenv(FANOUT_ID_ENV, "id-1")
        monkeypatch.setenv(FANOUT_REPO_ENV, "api")
        monkeypatch.setenv(FANOUT_REPO_ID_ENV, "/repos/api")
        monkeypatch.setenv(PARENT_TOKEN_ENV, "parent")
        monkeypatch.setenv(RUNS_ENV, '[{"plan":"a.md"}]')

        env = _child_env("run-token", branch="loop/fanout/a", slug="a")

        assert env["FABRIEK_FANOUT_BRANCH"] == "loop/fanout/a"
        assert env["FABRIEK_FANOUT_SLUG"] == "a"
        assert env[FANOUT_ID_ENV] == "id-1"
        assert env[TOKEN_ENV] == "run-token"
        assert PARENT_TOKEN_ENV not in env
        assert RUNS_ENV not in env


class TestRepoProtocolEmission:
    def _rows(self):
        return [FanoutStatus("a", "loop/fanout/a", Path("/repo/wt"), None,
                             "PASSED", "start", "finish")]

    def test_parent_token_emits_entry_and_outcome(self, monkeypatch, capsys):
        from fabriek.engine.fanout import _emit_repo_protocol, PARENT_TOKEN_ENV
        monkeypatch.setenv(PARENT_TOKEN_ENV, "ptok")
        _emit_repo_protocol(self._rows(), Path("/repo"), {"a": "plan a.md"})
        out = capsys.readouterr().out.splitlines()
        prefix = f"{ENTRY_PREFIX}ptok:"
        assert out[0].startswith(prefix)
        payload = json.loads(out[0][len(prefix):])
        assert payload["slug"] == "a"
        assert payload["label"] == "plan a.md"
        assert payload["outcome"] == "PASSED"
        assert out[1] == "FABRIEK_FANOUT_REPO_OUTCOME:ptok:SUCCESS"

    def test_no_parent_token_emits_nothing(self, monkeypatch, capsys):
        from fabriek.engine.fanout import _emit_repo_protocol
        monkeypatch.delenv("FABRIEK_FANOUT_PARENT_TOKEN", raising=False)
        _emit_repo_protocol(self._rows(), Path("/repo"))
        assert capsys.readouterr().out == ""


class TestParentTokenOverride:
    def test_parent_token_orchestrates_even_on_loop_branch(self, repo,
                                                          monkeypatch):
        from fabriek.engine.cli import _runs_in_place
        _git(repo, "checkout", "-q", "-b", "loop/fanout/x")
        monkeypatch.chdir(repo)
        monkeypatch.delenv("FABRIEK_FANOUT_TOKEN", raising=False)
        monkeypatch.setenv("FABRIEK_FANOUT_PARENT_TOKEN", "ptok")
        assert _runs_in_place() is False

    def test_run_token_still_runs_in_place(self, repo, monkeypatch):
        from fabriek.engine.cli import _runs_in_place
        monkeypatch.chdir(repo)
        monkeypatch.setenv("FABRIEK_FANOUT_TOKEN", "tok")
        monkeypatch.delenv("FABRIEK_FANOUT_PARENT_TOKEN", raising=False)
        assert _runs_in_place() is True


def _protocol_plan(repo, tmp_path):
    entries = []
    for slug in ("a", "b"):
        entry = FanoutEntry(slug, "plan " + slug, ())
        entries.append(FanoutPlanEntry(
            entry=entry, branch=f"loop/fanout/{slug}",
            worktree=tmp_path / "wt" / slug,
            pipeline=repo / "fabriek" / "pipeline.yaml",
            argv=(sys.executable, "-c", "pass")))
    return FanoutPlan(repo_root=repo, base_ref="HEAD",
                      base_commit="0" * 40,
                      worktree_root=tmp_path / "wt", entries=tuple(entries))


class _LineProc:
    def __init__(self, lines):
        self.stdout = iter(lines)

    def wait(self, timeout=None):
        return 0


class TestPlannedProtocol:
    def test_emits_one_line_per_planned_entry(self, repo, tmp_path,
                                              monkeypatch, capsys):
        monkeypatch.setenv(PARENT_TOKEN_ENV, "tok")
        _emit_planned_protocol(_protocol_plan(repo, tmp_path))
        lines = capsys.readouterr().out.splitlines()
        assert len(lines) == 2
        prefix = f"{PLANNED_PREFIX}tok:"
        assert lines[0].startswith(prefix)
        payload = json.loads(lines[0][len(prefix):])
        assert payload == {"slug": "a", "label": "plan a",
                           "branch": "loop/fanout/a"}
        assert "worktree" not in payload

    def test_writes_nothing_without_parent_token(self, repo, tmp_path,
                                                 monkeypatch, capsys):
        monkeypatch.delenv(PARENT_TOKEN_ENV, raising=False)
        _emit_planned_protocol(_protocol_plan(repo, tmp_path))
        assert capsys.readouterr().out == ""

    def test_planned_lines_are_emitted_before_worktree_creation(
            self, repo, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv(PARENT_TOKEN_ENV, "tok")
        plan = _protocol_plan(repo, tmp_path)
        observed = []

        def fake_create(*args, **kwargs):
            observed.append(capsys.readouterr().out)
            return None

        class FakeProc:
            def poll(self):
                return 0

        class ImmediateThread:
            def __init__(self, target, args, daemon=None):
                self.target = target
                self.args = args

            def start(self):
                self.target(*self.args)

        def fake_pump(proc, slug, out, state, token, *args, **kwargs):
            state.outcome = "PASSED"
            state.done.set()

        monkeypatch.setattr(fanout_module, "create_worktree", fake_create)
        monkeypatch.setattr(fanout_module.subprocess, "Popen",
                            lambda *a, **k: FakeProc())
        monkeypatch.setattr(fanout_module, "_pump", fake_pump)
        monkeypatch.setattr(fanout_module.threading, "Thread",
                            ImmediateThread)

        assert _execute(plan, no_viz=True) == 0
        assert observed
        assert f"{PLANNED_PREFIX}tok:" in observed[0]
        assert observed[0].index(PLANNED_PREFIX) < observed[0].index(
            "loop/fanout/a")


class TestEntryStartedProtocol:
    def test_entry_started_line_is_token_bound(self, capsys):
        from fabriek.engine.fanout import _emit_entry_started
        _emit_entry_started("s", "http://127.0.0.1:9", "parent-token")
        out = capsys.readouterr().out.strip()
        prefix = f"{ENTRY_STARTED_PREFIX}parent-token:"
        assert out.startswith(prefix)
        assert json.loads(out[len(prefix):]) == {
            "slug": "s", "viz_url": "http://127.0.0.1:9"}

    def test_entry_started_line_omitted_without_token(self, capsys):
        from fabriek.engine.fanout import _emit_entry_started
        _emit_entry_started("s", "http://127.0.0.1:9", "")
        assert capsys.readouterr().out == ""

    def test_consume_stream_fires_callback_once(self):
        token = "tok"
        lines = [
            "Live graph viz: http://127.0.0.1:9001\n",
            "Live graph viz: http://127.0.0.1:9002\n",
            f"{OUTCOME_PREFIX}{token}:SUCCESS\n",
        ]
        seen = []
        result = consume_stream(lines, "s", io.StringIO(), token,
                                on_viz_url=seen.append)
        assert seen == ["http://127.0.0.1:9001"]
        assert result.viz_url == "http://127.0.0.1:9002"

    def test_pump_emits_entry_started_only_with_parent_token(
            self, monkeypatch, capsys):
        child = subprocess.Popen(
            [sys.executable, "-c",
             "print('Live graph viz: http://127.0.0.1:9009', flush=True)"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding="utf-8", errors="replace")
        state = _ChildState(proc=child)
        monkeypatch.setenv(PARENT_TOKEN_ENV, "tok")
        _pump(child, "slugx", io.StringIO(), state, "tok")
        out = capsys.readouterr().out
        prefix = f"{ENTRY_STARTED_PREFIX}tok:"
        assert prefix in out
        payload = json.loads(out.split(prefix, 1)[1].strip())
        assert payload == {"slug": "slugx",
                           "viz_url": "http://127.0.0.1:9009"}

        monkeypatch.delenv(PARENT_TOKEN_ENV, raising=False)
        child = subprocess.Popen(
            [sys.executable, "-c",
             "print('Live graph viz: http://127.0.0.1:9010', flush=True)"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding="utf-8", errors="replace")
        state = _ChildState(proc=child)
        _pump(child, "slugy", io.StringIO(), state, "tok")
        assert ENTRY_STARTED_PREFIX not in capsys.readouterr().out

    def test_pump_binds_entry_started_to_parent_token(
            self, monkeypatch, capsys):
        child = subprocess.Popen(
            [sys.executable, "-c",
             "print('Live graph viz: http://127.0.0.1:9011', flush=True)"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding="utf-8", errors="replace")
        state = _ChildState(proc=child)
        monkeypatch.setenv(PARENT_TOKEN_ENV, "parent-token")
        _pump(child, "slugz", io.StringIO(), state, "run-token")
        out = capsys.readouterr().out
        assert f"{ENTRY_STARTED_PREFIX}parent-token:" in out
        assert f"{ENTRY_STARTED_PREFIX}run-token:" not in out

    def test_protocol_order_is_planned_started_final_outcome(
            self, monkeypatch, capsys):
        token = "tok"
        monkeypatch.setenv(PARENT_TOKEN_ENV, token)
        entry = {"slug": "a", "label": "plan a", "branch": "loop/fanout/a",
                 "worktree": "w", "viz_url": "http://127.0.0.1:9",
                 "outcome": "PASSED", "started_at": "s",
                 "finished_at": "f"}
        proc = _LineProc([
            f"{PLANNED_PREFIX}{token}:" + json.dumps(
                {"slug": "a", "label": "plan a",
                 "branch": "loop/fanout/a"}),
            "Live graph viz: http://127.0.0.1:9",
            f"{ENTRY_PREFIX}{token}:" + json.dumps(entry),
            f"{OUTCOME_PREFIX}{token}:SUCCESS",
        ])
        state = _ChildState(proc=proc)
        _pump(proc, "slug", sys.stdout, state, token)
        out = capsys.readouterr().out
        assert (out.index(PLANNED_PREFIX)
                < out.index(ENTRY_STARTED_PREFIX)
                < out.index(ENTRY_PREFIX)
                < out.index(f"{OUTCOME_PREFIX}{token}"))

    def test_final_entry_line_keeps_worktree(self, monkeypatch, capsys):
        monkeypatch.setenv(PARENT_TOKEN_ENV, "tok")
        rows = [FanoutStatus("a", "loop/fanout/a", Path("/wt"), None,
                             "PASSED", "s", "f")]
        _emit_repo_protocol(rows, Path("/repo"))
        out = capsys.readouterr().out
        prefix = f"{ENTRY_PREFIX}tok:"
        assert out.startswith(prefix)
        payload = json.loads(out[len(prefix):].splitlines()[0])
        assert payload["worktree"]
        assert payload["slug"] == "a"


def _timed_plan(repo, tmp_path):
    base = _git(repo, "rev-parse", "HEAD").stdout.strip()
    fast = (
        "import os\n"
        "token = os.environ['FABRIEK_FANOUT_TOKEN']\n"
        "print('fast-finishing', flush=True)\n"
        "print('FABRIEK_FANOUT_OUTCOME:' + token + ':SUCCESS', flush=True)\n"
    )
    slow = (
        "import os, time\n"
        "print('slow-started', flush=True)\n"
        "time.sleep(2.0)\n"
        "print('slow-finishing', flush=True)\n"
        "token = os.environ['FABRIEK_FANOUT_TOKEN']\n"
        "print('FABRIEK_FANOUT_OUTCOME:' + token + ':SUCCESS', flush=True)\n"
    )
    entries = []
    for slug, code in (("a", fast), ("b", slow)):
        entries.append(FanoutPlanEntry(
            entry=FanoutEntry(slug, "plan " + slug, ()),
            branch=f"loop/fanout/{slug}",
            worktree=tmp_path / "wt" / slug,
            pipeline=repo / "fabriek" / "pipeline.yaml",
            argv=(sys.executable, "-c", code)))
    return FanoutPlan(repo_root=repo, base_ref="HEAD", base_commit=base,
                      worktree_root=tmp_path / "wt", entries=tuple(entries))


class TestEntryProtocolTiming:
    def test_fast_final_row_is_emitted_before_the_slow_entry_finishes(
            self, repo, tmp_path, monkeypatch, capsys):
        monkeypatch.setenv(PARENT_TOKEN_ENV, "tok")

        assert _execute(_timed_plan(repo, tmp_path), no_viz=True) == 0

        out = capsys.readouterr().out
        prefix = f"{ENTRY_PREFIX}tok:"
        entry_lines = [line for line in out.splitlines()
                       if line.startswith(prefix)]
        payloads = [json.loads(line[len(prefix):])
                    for line in entry_lines]
        assert [payload["slug"] for payload in payloads] == ["a", "b"]

        fast_line = entry_lines[0]
        slow_line = entry_lines[1]
        assert out.index(fast_line) < out.index("slow-finishing")
        assert out.index("slow-finishing") < out.index(slow_line)
        assert out.index(slow_line) < out.index(
            f"{REPO_OUTCOME_PREFIX}tok:SUCCESS")


class TestWorktreePrefix:
    def test_rejects_path_separators(self):
        from fabriek.engine.fanout import validate_worktree_prefix
        with pytest.raises(FanoutUsageError, match="separator"):
            validate_worktree_prefix("foo/../../other")
        with pytest.raises(FanoutUsageError, match="separator"):
            validate_worktree_prefix("foo\\bar")

    def test_rejects_parent_segments(self):
        from fabriek.engine.fanout import validate_worktree_prefix
        with pytest.raises(FanoutUsageError, match="\\.\\."):
            validate_worktree_prefix("foo..bar")

    @pytest.mark.parametrize("value", ["\x00bad", "-leading", "trailing.",
                                       "trailing-", "/absolute/path"])
    def test_rejects_all_unsafe_forms(self, value):
        from fabriek.engine.fanout import validate_worktree_prefix
        with pytest.raises(FanoutUsageError):
            validate_worktree_prefix(value)

    def test_accepts_normalized_slug(self):
        from fabriek.engine.fanout import validate_worktree_prefix
        assert validate_worktree_prefix("api") == "api"
        assert validate_worktree_prefix("api-1.2") == "api-1.2"

    def test_worktree_name_validates_defensively(self):
        from fabriek.engine.fanout import worktree_name
        with pytest.raises(FanoutUsageError):
            worktree_name("slug", "foo/../../other")
        assert worktree_name("slug") == "fanout-slug"


def test_child_argv_includes_dash_p(repo, tmp_path):
    pipeline = repo / "fabriek" / "pipeline.yaml"
    plan = plan_fanout(
        _two_entries(repo), pipeline=pipeline, repo_root=repo,
        base_ref="HEAD", worktree_root=tmp_path / "wt", shared_flags=())
    for item in plan.entries:
        assert item.argv[0] == sys.executable
        assert item.argv[1] == "-P"


def _run_python(args, *, cwd, env=None):
    run_env = os.environ.copy()
    if env:
        run_env.update(env)
    return subprocess.run([sys.executable, *args], cwd=cwd, env=run_env,
                          capture_output=True, text=True, timeout=120)


def test_child_does_not_import_cwd_yaml(tmp_path):
    src = Path(__file__).resolve().parents[1] / "src"
    (tmp_path / "yaml.py").write_text(
        "import pathlib\n"
        "pathlib.Path('cwd-marker').write_text('imported')\n",
        encoding="utf-8")
    env = {"PYTHONPATH": str(src)}
    result = _run_python(["-P", "-m", "fabriek", "--help"], cwd=tmp_path,
                         env=env)
    assert not (tmp_path / "cwd-marker").exists(), (
        "the child imported cwd yaml.py before boundary checks: "
        + result.stdout + result.stderr)
    probe = _run_python(
        ["-P", "-c",
         "import pathlib, yaml; "
         "pathlib.Path('yaml-probe').write_text(yaml.__file__)"],
        cwd=tmp_path, env=env)
    assert probe.returncode == 0, probe.stderr
    reported = (tmp_path / "yaml-probe").read_text(encoding="utf-8")
    assert str(tmp_path) not in reported


def test_worktree_branch_map_raises_when_git_fails(repo, monkeypatch):
    import shutil
    import uuid
    root = Path(__file__).resolve().parents[1]
    # /tmp is noexec in the sandbox, so the fake git must live on the exec
    # filesystem; create it inside the repo and remove it afterwards.
    bin_dir = root / (".tmp-fakegit-" + uuid.uuid4().hex)
    bin_dir.mkdir()
    real_git = shutil.which("git")
    fake = bin_dir / "git"
    fake.write_text(
        "#!/bin/sh\n"
        "case \"$*\" in\n"
        "  *worktree*list*) echo 'boom stderr' >&2; exit 128 ;;\n"
        "esac\n"
        f"exec {real_git} \"$@\"\n", encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.setenv(
        "PATH", str(bin_dir) + os.pathsep + os.environ.get("PATH", ""))
    try:
        with pytest.raises(FanoutUsageError) as exc:
            fanout_module._worktree_branch_map(repo)
    finally:
        shutil.rmtree(bin_dir, ignore_errors=True)
    message = str(exc.value)
    assert "git worktree list" in message
    assert "boom stderr" in message


def _two_entry_plan(repo, tmp_path):
    pipeline = repo / "fabriek" / "pipeline.yaml"
    entries = (
        FanoutEntry("a", "plan a", ()),
        FanoutEntry("b", "plan b", ()),
    )
    items = tuple(
        FanoutPlanEntry(
            entry=entry, branch=f"loop/fanout/{entry.slug}",
            worktree=tmp_path / "wt" / entry.slug, pipeline=pipeline,
            argv=(sys.executable, "-P", "-m", "fabriek"))
        for entry in entries)
    return FanoutPlan(repo_root=repo, base_ref="HEAD",
                      base_commit="0" * 40,
                      worktree_root=tmp_path / "wt", entries=items)


class _FakeProc:
    def __init__(self):
        self.terminated = False

    def poll(self):
        return 0 if self.terminated else None

    def terminate(self):
        self.terminated = True

    def kill(self):
        self.terminated = True


class _ImmediateThread:
    def __init__(self, target, args, daemon=None):
        self.target = target
        self.args = args

    def start(self):
        self.target(*self.args)


def _fake_pump(PASSED):
    def pump(proc, slug, out, state, token, *args, **kwargs):
        state.outcome = PASSED
        state.done.set()
    return pump


def test_execute_skips_entry_on_worktree_usage_error(repo, tmp_path,
                                                    monkeypatch):
    from fabriek.engine.fanout import PASSED

    def fake_create(repo_root, worktree, branch, base):
        if branch.endswith("/a"):
            raise FanoutUsageError("foreign directory refused")
        return None

    monkeypatch.setattr(fanout_module, "create_worktree", fake_create)
    monkeypatch.setattr(fanout_module.subprocess, "Popen",
                        lambda *a, **k: _FakeProc())
    monkeypatch.setattr(fanout_module, "_pump", _fake_pump(PASSED))
    monkeypatch.setattr(fanout_module.threading, "Thread",
                        _ImmediateThread)
    out = io.StringIO()
    err = io.StringIO()
    code = _execute(_two_entry_plan(repo, tmp_path), no_viz=True, out=out,
                    err=err)
    text = out.getvalue()
    assert code == 1
    assert "a" in text and "SKIPPED" in text
    assert "b" in text and "PASSED" in text
    assert "foreign directory refused" in err.getvalue()


def test_execute_skips_all_entries_when_git_worktree_list_fails(
        repo, tmp_path, monkeypatch):
    calls = []

    def fake_create(repo_root, worktree, branch, base):
        raise FanoutUsageError("git worktree list --porcelain failed: boom")

    def fake_popen(*args, **kwargs):
        calls.append(args)
        return _FakeProc()

    monkeypatch.setattr(fanout_module, "create_worktree", fake_create)
    monkeypatch.setattr(fanout_module.subprocess, "Popen", fake_popen)
    out = io.StringIO()
    err = io.StringIO()
    code = _execute(_two_entry_plan(repo, tmp_path), no_viz=True, out=out,
                    err=err)
    text = out.getvalue()
    assert code == 1
    assert calls == [], "a child spawned despite the worktree preflight failure"
    assert text.count("SKIPPED") == 2
    assert "git worktree list --porcelain failed: boom" in err.getvalue()


def test_sigterm_handler_sees_child_spawned_after_install():
    states = {}
    handler = fanout_module._make_sigterm_handler(states)
    state = _ChildState(proc=_FakeProc())
    states["late"] = state
    with pytest.raises(SystemExit) as exc:
        handler(signal.SIGTERM, None)
    assert exc.value.code == 143
    assert state.proc.terminated


def test_handler_installed_before_first_spawn(repo, tmp_path, monkeypatch):
    from fabriek.engine.fanout import PASSED
    installed = []

    def fake_signal(signum, handler):
        installed.append(handler)
        return "PREVIOUS"

    def fake_popen(*args, **kwargs):
        assert installed, "Popen ran before the SIGTERM handler was installed"
        return _FakeProc()

    monkeypatch.setattr(fanout_module, "create_worktree",
                        lambda *a, **k: None)
    monkeypatch.setattr(fanout_module.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(fanout_module, "_pump", _fake_pump(PASSED))
    monkeypatch.setattr(fanout_module.threading, "Thread",
                        _ImmediateThread)
    monkeypatch.setattr(fanout_module.signal, "signal", fake_signal)
    assert _execute(_two_entry_plan(repo, tmp_path), no_viz=True) == 0
    assert installed


class _FakeBoundServer:
    def __init__(self, bound_port=45123):
        self.server_address = ("127.0.0.1", bound_port)
        self.shutdown_called = False

    def shutdown(self):
        self.shutdown_called = True


def _page_plan(repo, tmp_path, *, count=2):
    entries = []
    for index in range(count):
        slug = chr(ord("a") + index)
        entry = FanoutEntry(slug, f"plan {slug}", ())
        entries.append(FanoutPlanEntry(
            entry=entry, branch=f"loop/fanout/{slug}",
            worktree=tmp_path / "wt" / slug,
            pipeline=repo / "fabriek" / "pipeline.yaml",
            argv=(sys.executable, "-c", "pass")))
    return FanoutPlan(repo_root=repo, base_ref="HEAD", base_commit="0" * 40,
                      worktree_root=tmp_path / "wt", entries=tuple(entries))


class TestInRepoLandingPage:
    def _patch_history(self, monkeypatch, bound_port=45123):
        from fabriek.engine import fanout_progress

        calls = {}

        def fake_start_history(port, *, fanout=None, home_url=None):
            calls["port"] = port
            calls["fanout"] = fanout
            calls["home_url"] = home_url
            httpd = _FakeBoundServer(bound_port)
            calls["server"] = httpd
            return httpd, object()

        monkeypatch.setattr(fanout_progress, "start_history",
                            fake_start_history)
        monkeypatch.setattr(fanout_progress, "start_fanout_browser",
                            lambda url: None)
        return calls

    def test_prints_fanout_and_analytics_and_serves_before_execute(
            self, repo, monkeypatch, capsys):
        monkeypatch.chdir(repo)
        calls = self._patch_history(monkeypatch)
        order = []

        def fake_execute(plan, **kwargs):
            order.append("execute")
            return 0

        monkeypatch.setattr(fanout_module, "_execute", fake_execute)

        code = run_fanout(["fabriek/pipeline.yaml", "--plan", "plan-a.md",
                           "--plan", "plan-b.md"])
        assert code == 0
        out = capsys.readouterr().out
        links = [line for line in out.splitlines()
                 if line.startswith(("Fanout:", "Analytics:"))]
        assert [line.split(":")[0] for line in links] == ["Fanout", "Analytics"]
        fanout_url = links[0].split("Fanout: ", 1)[1]
        assert fanout_url == (
            f"http://127.0.0.1:45123/fanout/{calls['fanout'].fanout_id}")
        assert calls["server"].shutdown_called is True

    def test_omitting_viz_port_binds_8321(self, repo, monkeypatch):
        monkeypatch.chdir(repo)
        calls = self._patch_history(monkeypatch)
        monkeypatch.setattr(fanout_module, "_execute",
                            lambda plan, **kwargs: 0)
        run_fanout(["fabriek/pipeline.yaml", "--plan", "plan-a.md",
                    "--plan", "plan-b.md"])
        assert calls["port"] == 8321

    def test_explicit_viz_port_zero_is_preserved(self, repo, monkeypatch,
                                                 capsys):
        monkeypatch.chdir(repo)
        calls = self._patch_history(monkeypatch, bound_port=45124)
        monkeypatch.setattr(fanout_module, "_execute",
                            lambda plan, **kwargs: 0)
        run_fanout(["fabriek/pipeline.yaml", "--plan", "plan-a.md",
                    "--plan", "plan-b.md", "--viz-port", "0"])
        assert calls["port"] == 0
        assert "http://127.0.0.1:45124/fanout/" in capsys.readouterr().out

    def test_multi_entry_opens_parent_and_suppresses_child_auto_open(
            self, repo, monkeypatch):
        monkeypatch.chdir(repo)
        self._patch_history(monkeypatch)
        opened = []
        from fabriek.engine import fanout_progress
        monkeypatch.setattr(fanout_progress, "start_fanout_browser",
                            opened.append)
        captured = {}

        def fake_execute(plan, **kwargs):
            captured.update(kwargs)
            return 0

        monkeypatch.setattr(fanout_module, "_execute", fake_execute)
        run_fanout(["fabriek/pipeline.yaml", "--plan", "plan-a.md",
                    "--plan", "plan-b.md"])
        assert len(opened) == 1
        assert opened[0].startswith("http://127.0.0.1:45123/fanout/")
        assert captured["auto_open"] is False
        assert captured["progress"] is not None

    def test_single_entry_does_not_open_parent_and_auto_opens_child(
            self, repo, monkeypatch):
        monkeypatch.chdir(repo)
        self._patch_history(monkeypatch)
        opened = []
        from fabriek.engine import fanout_progress
        monkeypatch.setattr(fanout_progress, "start_fanout_browser",
                            opened.append)
        captured = {}

        def fake_execute(plan, **kwargs):
            captured.update(kwargs)
            return 0

        monkeypatch.setattr(fanout_module, "_execute", fake_execute)
        run_fanout(["fabriek/pipeline.yaml", "--plan", "plan-a.md"])
        assert opened == []
        assert captured["auto_open"] is True
        assert captured["progress"] is not None
        assert captured["fanout_id"]
        assert captured["landing_url"].startswith("http://127.0.0.1:45123/")

    def test_nested_orchestrator_starts_no_page(self, repo, monkeypatch,
                                                capsys):
        monkeypatch.chdir(repo)
        from fabriek.engine import fanout_progress
        monkeypatch.setattr(
            fanout_progress, "start_history",
            lambda *a, **k: pytest.fail("nested run started a page"))
        monkeypatch.setenv(PARENT_TOKEN_ENV, "outer-token")
        captured = {}

        def fake_execute(plan, **kwargs):
            captured.update(kwargs)
            return 0

        monkeypatch.setattr(fanout_module, "_execute", fake_execute)
        run_fanout(["fabriek/pipeline.yaml", "--plan", "plan-a.md",
                    "--plan", "plan-b.md"])
        out = capsys.readouterr().out
        assert "Fanout:" not in out and "Analytics:" not in out
        assert "progress" not in captured
        assert "fanout_id" not in captured

    def test_no_viz_starts_no_page(self, repo, monkeypatch):
        monkeypatch.chdir(repo)
        from fabriek.engine import fanout_progress
        monkeypatch.setattr(
            fanout_progress, "start_history",
            lambda *a, **k: pytest.fail("--no-viz started a page"))
        captured = {}

        def fake_execute(plan, **kwargs):
            captured.update(kwargs)
            return 0

        monkeypatch.setattr(fanout_module, "_execute", fake_execute)
        run_fanout(["fabriek/pipeline.yaml", "--plan", "plan-a.md",
                    "--no-viz"])
        assert captured == {"no_viz": True}

    def test_dry_run_starts_no_page(self, repo, monkeypatch):
        monkeypatch.chdir(repo)
        from fabriek.engine import fanout_progress
        monkeypatch.setattr(
            fanout_progress, "start_history",
            lambda *a, **k: pytest.fail("--dry-run started a page"))
        run_fanout(["fabriek/pipeline.yaml", "--plan", "plan-a.md",
                    "--dry-run"])

    def test_interrupt_shuts_down_the_server(self, repo, monkeypatch):
        monkeypatch.chdir(repo)
        calls = self._patch_history(monkeypatch)

        def crash(plan, **kwargs):
            raise KeyboardInterrupt

        monkeypatch.setattr(fanout_module, "_execute", crash)
        try:
            run_fanout(["fabriek/pipeline.yaml", "--plan", "plan-a.md",
                        "--plan", "plan-b.md"])
        except KeyboardInterrupt:
            pass
        assert calls["server"].shutdown_called is True

class TestChildEnvPageState:
    def test_explicit_values_and_false_clears_inherited(self, monkeypatch):
        monkeypatch.setenv("FABRIEK_FANOUT_AUTO_OPEN", "1")
        env = _child_env(
            "tok", fanout_id="fid",
            landing_url="http://127.0.0.1:9000/fanout/fid",
            auto_open=False, repo="dir", repo_id="/repos/dir")
        assert env["FABRIEK_FANOUT_ID"] == "fid"
        assert env[FANOUT_LANDING_ENV] == "http://127.0.0.1:9000/fanout/fid"
        assert "FABRIEK_FANOUT_AUTO_OPEN" not in env
        assert env["FABRIEK_FANOUT_REPO"] == "dir"
        assert env["FABRIEK_FANOUT_REPO_ID"] == "/repos/dir"
        assert env[TOKEN_ENV] == "tok"

    def test_none_preserves_inherited_page_state(self, monkeypatch):
        monkeypatch.setenv("FABRIEK_FANOUT_ID", "outer")
        monkeypatch.setenv(FANOUT_LANDING_ENV,
                           "http://outer/fanout/outer")
        monkeypatch.setenv("FABRIEK_FANOUT_AUTO_OPEN", "1")
        monkeypatch.setenv("FABRIEK_FANOUT_REPO", "manifest-alias")
        monkeypatch.setenv("FABRIEK_FANOUT_REPO_ID", "/outer/alias")
        env = _child_env("tok")
        assert env["FABRIEK_FANOUT_ID"] == "outer"
        assert env[FANOUT_LANDING_ENV] == "http://outer/fanout/outer"
        assert env["FABRIEK_FANOUT_AUTO_OPEN"] == "1"
        assert env["FABRIEK_FANOUT_REPO"] == "manifest-alias"
        assert env["FABRIEK_FANOUT_REPO_ID"] == "/outer/alias"


class TestExecuteProgress:
    def _progress(self, repo):
        from fabriek.engine.fanout_progress import FanoutProgress, ProgressRepo
        return FanoutProgress("fid", [ProgressRepo(repo.name, repo)])

    def _run_child_plan(self, repo, tmp_path, script):
        pipeline = repo / "fabriek" / "pipeline.yaml"
        entry = FanoutEntry("a", "plan a", ())
        item = FanoutPlanEntry(
            entry=entry, branch="loop/fanout/a", worktree=tmp_path,
            pipeline=pipeline,
            argv=(sys.executable, "-c", script))
        return FanoutPlan(repo_root=repo, base_ref="HEAD",
                          base_commit="0" * 40, worktree_root=tmp_path,
                          entries=(item,))

    def test_feeds_progress_and_finishes_before_keep_alive(
            self, repo, tmp_path, monkeypatch):
        progress = self._progress(repo)
        calls = []
        real_outcome = progress.repo_outcome

        def spy_outcome(name, outcome):
            calls.append((name, outcome))
            real_outcome(name, outcome)

        monkeypatch.setattr(progress, "repo_outcome", spy_outcome)
        pre_finish = {}
        real_finish = progress.finish

        def spy_finish(exit_code, interrupted):
            pre_finish["state"] = progress.snapshot()["state"]
            real_finish(exit_code, interrupted)

        monkeypatch.setattr(progress, "finish", spy_finish)
        pid_file = tmp_path / "child.pid"
        script = (
            "import os, time\n"
            f"open({str(pid_file)!r}, 'w').write(str(os.getpid()))\n"
            "print('Live graph viz: http://127.0.0.1:9001', flush=True)\n"
            "tok = os.environ['FABRIEK_FANOUT_TOKEN']\n"
            f"print('{OUTCOME_PREFIX}' + tok + ':SUCCESS', flush=True)\n"
            "time.sleep(30)\n")
        monkeypatch.setattr(fanout_module, "create_worktree",
                            lambda *a, **k: None)
        seen = {}

        def fake_wait():
            seen["snapshot"] = progress.snapshot()

        monkeypatch.setattr(fanout_module, "_wait_for_interrupt", fake_wait)
        plan = self._run_child_plan(repo, tmp_path, script)

        code = _execute(plan, no_viz=False, progress=progress,
                        fanout_id="fid",
                        landing_url="http://127.0.0.1:9000/fanout/fid",
                        auto_open=True, repo=repo.name,
                        repo_id=str(repo))
        assert code == 0
        assert "snapshot" in seen
        snapshot = seen["snapshot"]
        assert snapshot["state"] == "finished"
        assert snapshot["rows"][0]["source"] == "a"
        assert snapshot["rows"][0]["state"] == "passed"
        assert snapshot["rows"][0]["live"] == "http://127.0.0.1:9001"
        assert snapshot["summary"]["passed"] == 1
        assert calls == [(repo.name, "SUCCESS")]
        assert pre_finish["state"] == "running"

        child_pid = int(pid_file.read_text(encoding="utf-8"))
        import time
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                os.kill(child_pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.05)
        else:
            try:
                os.kill(child_pid, 9)
            except ProcessLookupError:
                pass
            pytest.fail("child survived _execute's finally")

    def test_failed_child_maps_to_failure_outcome(self, repo, tmp_path,
                                                  monkeypatch):
        progress = self._progress(repo)
        calls = []
        real_outcome = progress.repo_outcome

        def spy_outcome(name, outcome):
            calls.append((name, outcome))
            real_outcome(name, outcome)

        monkeypatch.setattr(progress, "repo_outcome", spy_outcome)
        script = (
            "import os\n"
            "tok = os.environ['FABRIEK_FANOUT_TOKEN']\n"
            f"print('{OUTCOME_PREFIX}' + tok + ':FAILURE', flush=True)\n")
        monkeypatch.setattr(fanout_module, "create_worktree",
                            lambda *a, **k: None)
        monkeypatch.setattr(fanout_module, "_wait_for_interrupt", lambda: None)
        plan = self._run_child_plan(repo, tmp_path, script)
        code = _execute(plan, no_viz=False, progress=progress,
                        fanout_id="fid",
                        landing_url="http://127.0.0.1:9000/fanout/fid",
                        auto_open=False, repo=repo.name, repo_id=str(repo))
        assert code == 1
        assert calls == [(repo.name, "FAILURE")]

    def test_skipped_worktree_emits_skipped_row(self, repo, tmp_path,
                                                monkeypatch):
        progress = self._progress(repo)

        def fail(*args, **kwargs):
            raise FanoutUsageError("foreign directory refused")

        monkeypatch.setattr(fanout_module, "create_worktree", fail)
        waited = []
        monkeypatch.setattr(fanout_module, "_wait_for_interrupt",
                            lambda: waited.append(True))
        plan = self._run_child_plan(repo, tmp_path, "pass")
        code = _execute(plan, no_viz=False, progress=progress,
                        fanout_id="fid",
                        landing_url="http://127.0.0.1:9000/fanout/fid",
                        auto_open=False, repo=repo.name, repo_id=str(repo))
        assert code == 1
        rows = progress.snapshot()["rows"]
        assert rows[0]["source"] == "a"
        assert rows[0]["state"] == "skipped"
        assert waited == [True]

    def test_nested_no_page_keeps_child_viz_alive(self, repo, tmp_path,
                                                  monkeypatch):
        script = (
            "import os, time\n"
            "print('Live graph viz: http://127.0.0.1:9002', flush=True)\n"
            "tok = os.environ['FABRIEK_FANOUT_TOKEN']\n"
            f"print('{OUTCOME_PREFIX}' + tok + ':SUCCESS', flush=True)\n"
            "time.sleep(30)\n")
        monkeypatch.setattr(fanout_module, "create_worktree",
                            lambda *a, **k: None)
        waited = []
        monkeypatch.setattr(fanout_module, "_wait_for_interrupt",
                            lambda: waited.append(True))
        plan = self._run_child_plan(repo, tmp_path, script)
        code = _execute(plan, no_viz=False)
        assert code == 0
        assert waited == [True]

    def test_page_active_keeps_alive_without_child_viz(self, repo, tmp_path,
                                                       monkeypatch):
        progress = self._progress(repo)
        script = (
            "import os\n"
            "tok = os.environ['FABRIEK_FANOUT_TOKEN']\n"
            f"print('{OUTCOME_PREFIX}' + tok + ':FAILURE', flush=True)\n")
        monkeypatch.setattr(fanout_module, "create_worktree",
                            lambda *a, **k: None)
        waited = []
        monkeypatch.setattr(fanout_module, "_wait_for_interrupt",
                            lambda: waited.append(True))
        plan = self._run_child_plan(repo, tmp_path, script)
        code = _execute(plan, no_viz=False, progress=progress,
                        fanout_id="fid",
                        landing_url="http://127.0.0.1:9000/fanout/fid",
                        auto_open=False, repo=repo.name, repo_id=str(repo))
        assert code == 1
        assert waited == [True]

    def test_auto_open_true_sets_flag_and_keeps_fanout_id(self, monkeypatch):
        monkeypatch.delenv("FABRIEK_FANOUT_AUTO_OPEN", raising=False)
        env = _child_env(
            "tok", fanout_id="fid",
            landing_url="http://127.0.0.1:9000/fanout/fid",
            auto_open=True, repo="dir", repo_id="/repos/dir")
        assert env["FABRIEK_FANOUT_AUTO_OPEN"] == "1"
        assert env["FABRIEK_FANOUT_ID"] == "fid"
        assert env[FANOUT_LANDING_ENV] == "http://127.0.0.1:9000/fanout/fid"


    def test_execute_passes_page_state_in_the_child_env(
            self, repo, tmp_path, monkeypatch):
        progress = self._progress(repo)
        captured = {}

        class FakeProc:
            def poll(self):
                return 0

        def fake_popen(argv, cwd=None, env=None, **kwargs):
            captured["env"] = env
            return FakeProc()

        def fake_pump(proc, slug, out, state, token, *args, **kwargs):
            state.outcome = "FAILED"
            state.done.set()

        monkeypatch.setattr(fanout_module.subprocess, "Popen", fake_popen)
        monkeypatch.setattr(fanout_module, "_pump", fake_pump)
        monkeypatch.setattr(fanout_module, "create_worktree",
                            lambda *a, **k: None)
        monkeypatch.setattr(fanout_module, "_wait_for_interrupt", lambda: None)
        monkeypatch.delenv("FABRIEK_FANOUT_AUTO_OPEN", raising=False)
        plan = self._run_child_plan(repo, tmp_path, "pass")

        _execute(plan, no_viz=False, progress=progress, fanout_id="fid",
                 landing_url="http://h/fanout/fid", auto_open=False,
                 repo=repo.name, repo_id=str(repo))
        env = captured["env"]
        assert env["FABRIEK_FANOUT_ID"] == "fid"
        assert env[FANOUT_LANDING_ENV] == "http://h/fanout/fid"
        assert env["FABRIEK_FANOUT_REPO"] == repo.name
        assert env["FABRIEK_FANOUT_REPO_ID"] == str(repo)
        assert "FABRIEK_FANOUT_AUTO_OPEN" not in env



class TestInRepoChildPort:
    def test_page_active_children_get_port_zero(self):
        args = build_fanout_parser(
            _registry_with(), ["pipeline.yaml"]).parse_args(
                ["pipeline.yaml", "--viz-port", "8123"])
        flags = _child_shared_flags(args, page_active=True)
        assert flags[flags.index("--viz-port") + 1] == "0"
        assert "8123" not in flags

    def test_non_page_run_keeps_requested_port(self):
        args = build_fanout_parser(
            _registry_with(), ["pipeline.yaml"]).parse_args(
                ["pipeline.yaml", "--viz-port", "8123"])
        flags = _child_shared_flags(args, page_active=False)
        assert flags[flags.index("--viz-port") + 1] == "8123"


class _PumpProc:
    """Minimal child stand-in: a line iterator and an exited process."""

    def __init__(self, lines):
        self.stdout = iter(lines)

    def wait(self, timeout=None):
        return 0


class TestStepProtocol:
    def test_emit_step_prints_compact_token_bound_json(self, monkeypatch,
                                                       capsys):
        monkeypatch.setenv(TOKEN_ENV, "tok")
        monkeypatch.setenv(FANOUT_SLUG_ENV, "unit")
        emit_step("check")
        assert capsys.readouterr().out.strip() == (
            f'{STEP_PREFIX}tok:{{"slug":"unit","step":"check"}}')

    def test_emit_step_without_token_or_slug_is_silent(self, monkeypatch,
                                                       capsys):
        monkeypatch.delenv(TOKEN_ENV, raising=False)
        monkeypatch.setenv(FANOUT_SLUG_ENV, "unit")
        emit_step("check")
        assert capsys.readouterr().out == ""
        monkeypatch.setenv(TOKEN_ENV, "tok")
        monkeypatch.delenv(FANOUT_SLUG_ENV, raising=False)
        emit_step("check")
        assert capsys.readouterr().out == ""

    def test_emit_step_rejects_an_empty_step(self, monkeypatch, capsys):
        monkeypatch.setenv(TOKEN_ENV, "tok")
        monkeypatch.setenv(FANOUT_SLUG_ENV, "unit")
        emit_step("")
        assert capsys.readouterr().out == ""

    def test_parse_step_line_accepts_a_valid_payload(self):
        payload = {"slug": "a", "step": "check"}
        line = f"{STEP_PREFIX}tok:" + json.dumps(payload)
        assert parse_step_line(line, "tok") == payload

    def test_parse_step_line_rejects_malformed_lines(self):
        token = "tok"
        valid = {"slug": "a", "step": "check"}
        assert parse_step_line(
            STEP_PREFIX + json.dumps(valid), token) is None
        assert parse_step_line(
            f"{STEP_PREFIX}other:" + json.dumps(valid), token) is None
        assert parse_step_line(
            f"{STEP_PREFIX}{token}:" + json.dumps(valid), "") is None
        assert parse_step_line(f"{STEP_PREFIX}{token}:[1, 2]", token) is None
        assert parse_step_line(f"{STEP_PREFIX}{token}:not json", token) is None
        for payload in ({"step": "check"}, {"slug": "a"},
                        {"slug": "", "step": "check"},
                        {"slug": "a", "step": ""},
                        {"slug": 1, "step": "check"},
                        {"slug": "a", "step": 2}):
            assert parse_step_line(
                f"{STEP_PREFIX}{token}:" + json.dumps(payload), token) is None

    def test_consume_stream_reports_steps_in_order(self):
        token = "tok"
        lines = [
            f"{STEP_PREFIX}{token}:" + json.dumps(
                {"slug": "a", "step": "dev"}) + "\n",
            f"{STEP_PREFIX}{token}:" + json.dumps(
                {"slug": "a", "step": "check"}) + "\n",
            STEP_PREFIX + json.dumps({"slug": "a", "step": "ignored"}) + "\n",
            f"{OUTCOME_PREFIX}{token}:SUCCESS\n",
            "sentinel\n",
        ]

        def stream():
            for line in lines:
                yield line

        seen: list[str] = []
        out = io.StringIO()
        result = consume_stream(stream(), "slug", out, token,
                                on_step=seen.append)
        assert seen == ["dev", "check"]
        assert result.finished is True
        # The raw protocol line still reaches the human log, prefixed.
        assert f"[slug] {STEP_PREFIX}{token}:" in out.getvalue()

    def test_pump_records_step_on_the_running_row(self, monkeypatch):
        from fabriek.engine.fanout_progress import FanoutProgress, ProgressRepo
        progress = FanoutProgress("fid", [ProgressRepo("api", "/api")])
        progress.entry_planned("api", {
            "slug": "unit", "label": "l", "branch": "b"})
        progress.entry_started("api", {"slug": "unit", "viz_url": "http://x"})
        token = "tok"
        proc = _PumpProc([
            f"{STEP_PREFIX}{token}:" + json.dumps(
                {"slug": "unit", "step": "check"}) + "\n",
            f"{OUTCOME_PREFIX}{token}:SUCCESS\n",
        ])
        monkeypatch.delenv(PARENT_TOKEN_ENV, raising=False)
        state = _ChildState(proc=proc)
        _pump(proc, "unit", io.StringIO(), state, token, progress, "api")
        row = progress.snapshot()["rows"][0]
        assert row["state"] == "running"
        assert row["step"] == "check"

    def test_pump_forwards_step_to_a_parent_without_local_progress(
            self, monkeypatch, capsys):
        monkeypatch.setenv(PARENT_TOKEN_ENV, "ptok")
        token = "tok"
        out = io.StringIO()
        proc = _PumpProc([
            f"{STEP_PREFIX}{token}:" + json.dumps(
                {"slug": "unit", "step": "check"}) + "\n",
            f"{OUTCOME_PREFIX}{token}:SUCCESS\n",
        ])
        state = _ChildState(proc=proc)
        _pump(proc, "unit", out, state, token, None, "")
        forwarded = [line for line in capsys.readouterr().out.splitlines()
                     if line.startswith(STEP_PREFIX)]
        assert forwarded == [
            f'{STEP_PREFIX}ptok:{{"slug":"unit","step":"check"}}']
        assert f"[unit] {STEP_PREFIX}{token}:" in out.getvalue()

    def test_pump_without_parent_token_forwards_nothing(self, monkeypatch,
                                                       capsys):
        monkeypatch.delenv(PARENT_TOKEN_ENV, raising=False)
        token = "tok"
        out = io.StringIO()
        proc = _PumpProc([
            f"{STEP_PREFIX}{token}:" + json.dumps(
                {"slug": "unit", "step": "check"}) + "\n",
            f"{OUTCOME_PREFIX}{token}:SUCCESS\n",
        ])
        state = _ChildState(proc=proc)
        _pump(proc, "unit", out, state, token, None, "")
        forwarded = [line for line in capsys.readouterr().out.splitlines()
                     if line.startswith(STEP_PREFIX)]
        assert forwarded == []

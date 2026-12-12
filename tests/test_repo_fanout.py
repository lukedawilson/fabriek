"""Cross-repo fanout parent: manifest validation, child invocation, the
repo-to-parent machine protocol, flat presentation, and dry-run behavior.

Real temporary git repositories are used for path and prefix validation; the
child process boundary is scripted only where a real nested engine run would
require a pipeline execution.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import pytest

from fabriek.engine import repo_fanout
from fabriek.engine.repo_fanout import (
    RUNNING,
    STARTING,
    FanoutProgress,
    ProgressRepo,
    RepoFanoutUsageError,
    RepoEntry,
    RepoRun,
    ResolvedRepo,
    build_child_argv,
    build_child_env,
    execute_repos,
    flat_rows,
    load_manifest,
    new_fanout_id,
    render_summary,
    render_table,
    run_repo_fanout,
    _dry_run,
    _parse_entry_line,
    _parse_entry_started_line,
    _parse_planned_line,
    _parse_repo_outcome,
    _pump_repo,
)
from fabriek.engine.fanout import (
    ENTRY_PREFIX, ENTRY_STARTED_PREFIX, FANOUT_AUTO_OPEN_ENV,
    FANOUT_LANDING_ENV, PARENT_TOKEN_ENV, PLANNED_PREFIX,
    REPO_OUTCOME_PREFIX, RUNS_ENV, SKIPPED, STEP_PREFIX, TOKEN_ENV,
    PASSED, FAILED, ABORTED,
)


def _git(repo, *args):
    result = subprocess.run(
        ["git", "-c", "user.email=test@example.com",
         "-c", "user.name=Repo Fanout Test", *args],
        cwd=repo, capture_output=True, text=True)
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return result


def _repo(root: Path, name: str) -> Path:
    path = root / name
    path.mkdir()
    _git(path, "init", "-q")
    (path / "fabriek").mkdir()
    (path / "fabriek" / "pipeline.yaml").write_text("name: x\n")
    _git(path, "add", "-A")
    _git(path, "commit", "-q", "-m", "init")
    return path


@pytest.fixture
def siblings(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    api = _repo(root, "api")
    web = _repo(root, "web")
    return root, api, web


def _write_manifest(root: Path, body: str) -> Path:
    path = root / "fanout.yaml"
    path.write_text(body)
    return path


class TestManifestValidation:
    def test_relative_paths_resolve_against_manifest_dir(self, siblings):
        root, api, web = siblings
        manifest = _write_manifest(root, """\
repos:
  api:
    path: api
    runs:
      - plan: planning-docs/042.md
  web:
    path: ./web
""")
        repos = load_manifest(manifest)
        assert [r.name for r in repos] == ["api", "web"]
        assert repos[0].path == api.resolve()
        assert repos[0].pipeline == "fabriek/pipeline.yaml"
        assert repos[0].runs == ({"plan": "planning-docs/042.md"},)
        assert repos[1].runs is None
        assert repos[1].prefix == "web"

    def test_absolute_and_home_and_env_paths(self, siblings, tmp_path,
                                             monkeypatch):
        root, api, web = siblings
        docs = _repo(root, "docs")
        monkeypatch.setenv("FANOUT_WEB", str(web))
        monkeypatch.setenv("HOME", str(root))
        manifest = _write_manifest(root, f"""\
repos:
  abs:
    path: {api}
  env:
    path: ${{FANOUT_WEB}}
  home:
    path: ~/docs
""")
        repos = load_manifest(manifest)
        assert repos[0].path == api.resolve()
        assert repos[1].path == web.resolve()
        assert repos[2].path == docs.resolve()

    def test_duplicate_resolved_paths_rejected(self, siblings):
        root, api, web = siblings
        manifest = _write_manifest(root, """\
repos:
  one:
    path: api
  two:
    path: ./api
""")
        with pytest.raises(RepoFanoutUsageError, match="both resolve"):
            load_manifest(manifest)

    def test_duplicate_normalized_prefixes_rejected(self, siblings):
        root, api, web = siblings
        manifest = _write_manifest(root, """\
repos:
  "api unit":
    path: api
  "api-unit":
    path: web
""")
        with pytest.raises(RepoFanoutUsageError, match="normalize"):
            load_manifest(manifest)

    def test_non_repo_path_rejected(self, tmp_path):
        plain = tmp_path / "plain"
        plain.mkdir()
        manifest = _write_manifest(tmp_path, """\
repos:
  plain:
    path: plain
""")
        with pytest.raises(RepoFanoutUsageError, match="git worktree root"):
            load_manifest(manifest)

    def test_missing_path_rejected(self, tmp_path):
        manifest = _write_manifest(tmp_path, """\
repos:
  gone:
    path: nowhere
""")
        with pytest.raises(RepoFanoutUsageError, match="does not exist"):
            load_manifest(manifest)

    def test_empty_runs_rejected(self, siblings):
        root, api, _web = siblings
        manifest = _write_manifest(root, """\
repos:
  api:
    path: api
    runs: []
""")
        with pytest.raises(RepoFanoutUsageError, match="must not be empty"):
            load_manifest(manifest)

    def test_multi_key_run_item_rejected(self, siblings):
        root, _api, _web = siblings
        manifest = _write_manifest(root, """\
repos:
  api:
    path: api
    runs:
      - plan: a.md
        aidlc-unit: unit-1
""")
        with pytest.raises(RepoFanoutUsageError, match="one-key"):
            load_manifest(manifest)

    def test_unknown_repo_key_rejected(self, siblings):
        root, _api, _web = siblings
        manifest = _write_manifest(root, """\
repos:
  api:
    path: api
    extra: nope
""")
        with pytest.raises(RepoFanoutUsageError, match="invalid manifest"):
            load_manifest(manifest)

    def test_unknown_top_level_key_rejected(self, siblings):
        root, _api, _web = siblings
        manifest = _write_manifest(root, """\
repos:
  api:
    path: api
other: nope
""")
        with pytest.raises(RepoFanoutUsageError, match="invalid manifest"):
            load_manifest(manifest)

    def test_missing_manifest_is_usage_error(self, tmp_path):
        with pytest.raises(RepoFanoutUsageError, match="not found"):
            load_manifest(tmp_path / "absent.yaml")

    def test_duplicate_mapping_keys_rejected(self, siblings):
        root, _api, _web = siblings
        manifest = _write_manifest(root, """\
repos:
  api:
    path: api
  api:
    path: web
""")
        with pytest.raises(RepoFanoutUsageError, match="duplicate key") as exc:
            load_manifest(manifest)
        assert "'api'" in str(exc.value)


class TestEnvFileBoundary:
    def test_env_file_inside_declared_repo_rejected(self, siblings,
                                                    monkeypatch):
        from fabriek.engine.cli import _load_env_file
        _root, api, web = siblings
        monkeypatch.chdir(api)
        env_file = api / "secret.env"
        env_file.write_text("TOKEN=1\n")

        error = _load_env_file(env_file,
                               workspaces=[api.resolve(), web.resolve()])

        assert error is not None
        assert "inside the workspace" in error
        assert str(api.resolve()) in error

    def test_env_file_outside_declared_repos_accepted_from_other_cwd(
            self, siblings, tmp_path, monkeypatch):
        from fabriek.engine.cli import _load_env_file
        _root, api, web = siblings
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        monkeypatch.chdir(elsewhere)
        env_file = elsewhere / "shared.env"
        env_file.write_text("FABRIEK_TEST_ENV_FILE=loaded\n")
        monkeypatch.setenv("FABRIEK_TEST_ENV_FILE", "")

        error = _load_env_file(env_file,
                               workspaces=[api.resolve(), web.resolve()])

        assert error is None
        assert os.environ["FABRIEK_TEST_ENV_FILE"] == "loaded"


class TestChildInvocation:
    def _repo(self, tmp_path, runs):
        return ResolvedRepo(name="api", prefix="api", path=tmp_path,
                            pipeline="fabriek/pipeline.yaml", runs=runs)

    def test_argv_carries_pipeline_prefix_and_shared_flags(self, tmp_path):
        repo = self._repo(tmp_path, None)
        argv = build_child_argv(
            repo, base_ref="HEAD", worktree_root=tmp_path / "wt",
            shared_flags=("--no-viz",))
        assert argv[:4] == [sys.executable, "-P", "-m", "fabriek"]
        assert argv[4] == "fabriek/pipeline.yaml"
        assert argv[5:9] == ["--base-ref", "HEAD",
                             "--worktree-prefix", "api"]
        assert argv[9:11] == ["--worktree-root", str(tmp_path / "wt")]
        assert argv[-1] == "--no-viz"

    def test_env_runs_json_omitted_when_absent(self, tmp_path, monkeypatch):
        monkeypatch.setenv(TOKEN_ENV, "inherited")
        repo = self._repo(tmp_path, None)
        env = build_child_env(repo, fanout_id="id", token="tok")
        assert RUNS_ENV not in env
        assert TOKEN_ENV not in env
        assert env[PARENT_TOKEN_ENV] == "tok"
        assert env["FABRIEK_FANOUT_ID"] == "id"
        assert env["FABRIEK_FANOUT_REPO"] == "api"
        assert env["FABRIEK_FANOUT_REPO_ID"] == str(tmp_path)

    def test_env_runs_json_is_passed_without_translation(self, tmp_path):
        repo = self._repo(tmp_path, ({"plan": "a.md"},))
        env = build_child_env(repo, fanout_id="id", token="tok")
        assert json.loads(env[RUNS_ENV]) == [{"plan": "a.md"}]

    def test_env_carries_the_landing_url_only_when_present(
            self, tmp_path, monkeypatch):
        repo = self._repo(tmp_path, None)
        monkeypatch.setenv(FANOUT_LANDING_ENV, "http://stale")
        env = build_child_env(
            repo, fanout_id="id", token="tok",
            landing_url="http://127.0.0.1:8501/fanout/fid")
        assert env[FANOUT_LANDING_ENV] == (
            "http://127.0.0.1:8501/fanout/fid")
        env = build_child_env(repo, fanout_id="id", token="tok")
        assert FANOUT_LANDING_ENV not in env

    def test_fanout_id_shape(self):
        value = new_fanout_id(pid=4210)
        assert value.endswith("-4210")
        assert "T" in value and "Z-" in value


class TestProtocol:
    def test_entry_line_parsed(self):
        token = "tok"
        payload = {"slug": "unit-7", "label": "unit unit-7",
                   "branch": "loop/fanout/unit-7", "worktree": "../wt",
                   "viz_url": "http://x", "outcome": PASSED,
                   "started_at": "a", "finished_at": "b"}
        parsed = _parse_entry_line(
            f"{ENTRY_PREFIX}{token}:" + json.dumps(payload), token)
        assert parsed == payload
        assert _parse_entry_line("human table row", token) is None

    def test_entry_line_rejects_unbound_and_wrong_token(self):
        token = "tok"
        payload = {"slug": "a"}
        assert _parse_entry_line(
            ENTRY_PREFIX + json.dumps(payload), token) is None
        assert _parse_entry_line(
            f"{ENTRY_PREFIX}other:" + json.dumps(payload), token) is None
        assert _parse_entry_line(
            f"{ENTRY_PREFIX}{token}:" + json.dumps(payload), "") is None

    def test_repo_outcome_requires_exact_token(self):
        assert _parse_repo_outcome(
            f"{REPO_OUTCOME_PREFIX}tok:SUCCESS", "tok") == "SUCCESS"
        assert _parse_repo_outcome(
            f"{REPO_OUTCOME_PREFIX}tok:FAILURE", "tok") == "FAILURE"
        assert _parse_repo_outcome(
            f"{REPO_OUTCOME_PREFIX}other:SUCCESS", "tok") is None


class TestPresentation:
    def _repo_run(self, name, entries, outcome="SUCCESS"):
        repo = ResolvedRepo(name=name, prefix=name, path=Path("/" + name),
                            pipeline="fabriek/pipeline.yaml")
        return RepoRun(repo=repo, token=uuid.uuid4().hex,
                       entries=entries, outcome=outcome,
                       started_at="2026-12-03T12:00:00+00:00",
                       finished_at="2026-12-03T12:09:00+00:00")

    def test_flat_rows_manifest_order_and_synthetic_orchestrator(self):
        first = RepoEntry("api", "a", "plan a", "loop/fanout/a", "../wt",
                          "", PASSED, "2026-12-03T12:00:00+00:00",
                          "2026-12-03T12:14:00+00:00")
        runs = [self._repo_run("api", [first]),
                self._repo_run("web", [], outcome="FAILURE")]
        rows = flat_rows(runs)
        assert rows[0]["repo"] == "api"
        assert rows[0]["source"] == "a"
        assert rows[1]["repo"] == "web"
        assert rows[1]["source"] == "(orchestrator)"
        assert rows[1]["state"] == FAILED

    def test_table_and_summary(self):
        rows = [{"repo": "api", "source": "a", "branch": "b",
                 "state": PASSED, "age": "14m", "viz": "-"}]
        text = render_table(rows)
        assert "Repo" in text and "api" in text and PASSED in text
        runs = [self._repo_run("api", [RepoEntry(
            "api", "a", "l", "b", "w", "", PASSED, "s", "f")])]
        summary = render_summary(runs, 0)
        assert "1 run across 1 repo" in summary
        assert "1 passed" in summary and "Exit 0" in summary

    def test_aggregate_exit_fails_on_aborted_entry(self):
        entry = RepoEntry("api", "a", "l", "b", "w", "", ABORTED, "s", "f")
        runs = [self._repo_run("api", [entry])]
        assert repo_fanout._aggregate_repo_exit(runs) == 1


BACKEND_PIPELINE = """\
name: backend-test
llm:
  model: openai/deepseek-flash
  base_url: https://api.deepseek.com
  api_key_env: TEST_LLM_KEY
max_attempts: 1
deps_policy: open
agents_dir: sdk_agents
steps:
  - name: dev
    agent: dev
    on_pass: success
"""


class TestBackendSelection:
    def test_conflicting_repo_pipeline_backends_are_rejected(self, siblings):
        root, api, web = siblings
        (api / "fabriek" / "pipeline.yaml").write_text(
            BACKEND_PIPELINE + "backend: local\n")
        (web / "fabriek" / "pipeline.yaml").write_text(
            BACKEND_PIPELINE + "backend: docker\n")
        manifest = _write_manifest(root, """\
repos:
  api:
    path: api
  web:
    path: web
""")
        repos = load_manifest(manifest)
        with pytest.raises(RepoFanoutUsageError, match="different backends"):
            repo_fanout._resolve_repo_backend(repos, None)

    def test_one_pipeline_default_is_recorded_on_the_aggregate(
            self, siblings, monkeypatch, capsys):
        root, api, web = siblings
        (api / "fabriek" / "pipeline.yaml").write_text(
            BACKEND_PIPELINE + "backend: local\n")
        (web / "fabriek" / "pipeline.yaml").write_text(
            BACKEND_PIPELINE + "backend: local\n")
        manifest = _write_manifest(root, """\
repos:
  api:
    path: api
  web:
    path: web
""")
        captured = {}
        original_plan = repo_fanout.Fanout.plan

        def fake_plan(cls, entries, **kwargs):
            captured["backend_name"] = kwargs.get("backend_name")
            return original_plan(entries, **kwargs)

        class _Launcher:
            def __init__(self):
                self.procs = []

            def run(self, *args, **kwargs):
                return [], 0, False

            def cancel(self, reason):
                return None

        monkeypatch.setattr(repo_fanout.Fanout, "plan",
                            classmethod(fake_plan))
        monkeypatch.setattr(repo_fanout, "LocalFanoutLauncher", _Launcher)

        code = repo_fanout._run_repo_fanout(
            [str(manifest), "--no-viz"])

        assert code == 0
        assert captured["backend_name"] == "local"

    def test_one_pipeline_default_is_forwarded_to_children(self, siblings):
        root, api, web = siblings
        (api / "fabriek" / "pipeline.yaml").write_text(
            BACKEND_PIPELINE + "backend: local\n")
        (web / "fabriek" / "pipeline.yaml").write_text(
            BACKEND_PIPELINE + "backend: local\n")
        manifest = _write_manifest(root, """\
repos:
  api:
    path: api
  web:
    path: web
""")
        repos = load_manifest(manifest)
        backend = repo_fanout._resolve_repo_backend(repos, None)
        assert backend == "local"
        flags = repo_fanout._child_shared_flags(
            argparse.Namespace(max_attempts=None, env=None, no_viz=True,
                               viz_port=None, backend=None),
            page_active=False, backend=backend)
        assert flags[flags.index("--backend") + 1] == "local"


class TestDryRun:
    def test_dry_run_reports_usage_error_exit_two(self, siblings,
                                                  monkeypatch):
        root, api, web = siblings
        manifest = _write_manifest(root, """\
repos:
  api:
    path: api
  web:
    path: web
""")
        repos = load_manifest(manifest)
        calls = []

        def fake_run(argv, **kwargs):
            calls.append((argv, kwargs.get("cwd")))
            code = 2 if str(kwargs.get("cwd", "")).endswith("api") else 0
            return subprocess.CompletedProcess(argv, code, "out\n", "")

        monkeypatch.setattr(repo_fanout.subprocess, "run", fake_run)
        assert _dry_run(repos, base_ref="HEAD", worktree_root=None,
                        shared_flags=(), out=sys.stdout,
                        err=sys.stderr) == 2
        assert len(calls) == 2
        assert all("--dry-run" in argv for argv, _cwd in calls)

    def test_dry_run_all_valid_is_zero(self, siblings, monkeypatch):
        root, _api, _web = siblings
        manifest = _write_manifest(root, """\
repos:
  api:
    path: api
""")
        repos = load_manifest(manifest)
        monkeypatch.setattr(
            repo_fanout.subprocess, "run",
            lambda argv, **kwargs: subprocess.CompletedProcess(
                argv, 0, "plan\n", ""))
        assert _dry_run(repos, base_ref="HEAD", worktree_root=None,
                        shared_flags=(), out=sys.stdout,
                        err=sys.stderr) == 0


class TestEntryPoint:
    def test_bad_manifest_exits_two(self, tmp_path, capsys):
        code = run_repo_fanout([str(tmp_path / "missing.yaml")])
        assert code == 2
        assert "fabriek:" in capsys.readouterr().err

    def test_help_exits_zero(self, capsys):
        assert run_repo_fanout(["--help"]) == 0
        assert "manifest" in capsys.readouterr().out.lower()


class TestParentSigterm:
    def test_handler_terminates_children_and_exits_143(self):
        from fabriek.engine.repo_fanout import _make_sigterm_handler

        class FakeProc:
            def __init__(self):
                self.terminated = False
                self.killed = False

            def poll(self):
                return 0 if (self.terminated or self.killed) else None

            def terminate(self):
                self.terminated = True

            def kill(self):
                self.killed = True

        proc = FakeProc()
        handler = _make_sigterm_handler([proc])

        with pytest.raises(SystemExit) as exc:
            handler(signal.SIGTERM, None)

        assert exc.value.code == 143
        assert proc.terminated


class TestExecuteLiveness:
    def test_outcome_line_completes_without_waiting_for_eof(self, tmp_path,
                                                            monkeypatch):
        import time as _time

        repo = ResolvedRepo(name="api", prefix="api", path=tmp_path,
                            pipeline="fabriek/pipeline.yaml")
        script = (
            "import json, os, time\n"
            "tok = os.environ['FABRIEK_FANOUT_PARENT_TOKEN']\n"
            "entry = {'slug': 'a', 'label': 'plan a', "
            "'branch': 'loop/fanout/a', 'worktree': 'w', 'viz_url': '', "
            "'outcome': 'PASSED', 'started_at': 's', 'finished_at': 'f'}\n"
            "print('FABRIEK_FANOUT_ENTRY:' + tok + ':' + json.dumps(entry), "
            "flush=True)\n"
            "print('FABRIEK_FANOUT_REPO_OUTCOME:' + tok + ':SUCCESS', "
            "flush=True)\n"
            "time.sleep(30)\n"
        )
        monkeypatch.setattr(
            repo_fanout, "build_child_argv",
            lambda *args, **kwargs: [sys.executable, "-c", script])

        started = _time.monotonic()
        runs, code, procs, interrupted = execute_repos(
            [repo], base_ref="HEAD", worktree_root=None, shared_flags=(),
            fanout_id="fid")
        elapsed = _time.monotonic() - started
        try:
            assert elapsed < 10, "parent waited for the child to exit"
            assert code == 0
            assert not interrupted
            assert [entry.slug for entry in runs[0].entries] == ["a"]
            assert runs[0].outcome == "SUCCESS"
        finally:
            repo_fanout._terminate(procs)


def _resolved(name: str) -> ResolvedRepo:
    return ResolvedRepo(name=name, prefix=name, path=Path("/" + name),
                        pipeline="fabriek/pipeline.yaml")


def _progress(*names: str) -> FanoutProgress:
    return FanoutProgress("20261203T163341Z-82300",
                          [ProgressRepo(name, "/" + name)
                           for name in names])


class TestFanoutProgressRows:
    def test_initial_snapshot_has_placeholders_in_manifest_order(self):
        progress = _progress("api", "web")
        snapshot = progress.snapshot()
        assert snapshot["state"] == "starting"
        assert snapshot["fanout_id"] == "20261203T163341Z-82300"
        assert [row["repo"] for row in snapshot["rows"]] == ["api", "web"]
        assert [row["source"] for row in snapshot["rows"]] == [
            "(resolving)", "(resolving)"]
        assert all(row["state"] == "starting" for row in snapshot["rows"])
        assert snapshot["summary"]["repos"] == 2
        assert snapshot["summary"]["runs"] == 0
        assert [repo.name for repo in progress.repos] == ["api", "web"]

    def test_repo_started_moves_top_state_only(self):
        progress = _progress("api")
        progress.repo_started("api")
        snapshot = progress.snapshot()
        assert snapshot["state"] == "running"
        assert snapshot["rows"][0]["state"] == "starting"

    def test_planned_line_replaces_placeholder(self):
        progress = _progress("api")
        progress.entry_planned("api", {
            "slug": "demo", "label": "plan demo.md",
            "branch": "loop/fanout/demo"})
        snapshot = progress.snapshot()
        assert len(snapshot["rows"]) == 1
        row = snapshot["rows"][0]
        assert row["source"] == "demo"
        assert row["label"] == "plan demo.md"
        assert row["branch"] == "loop/fanout/demo"
        assert row["state"] == "pending"
        assert row["age"] != "-"
        assert snapshot["summary"]["runs"] == 1
        assert snapshot["summary"]["passed"] == 0

    def test_final_line_updates_the_planned_row_once(self):
        progress = _progress("api")
        progress.entry_planned("api", {
            "slug": "demo", "label": "plan demo.md",
            "branch": "loop/fanout/demo"})
        progress.entry_started("api", {
            "slug": "demo", "viz_url": "http://127.0.0.1:50201"})
        progress.entry_final("api", {
            "slug": "demo", "label": "plan demo.md",
            "branch": "loop/fanout/demo", "worktree": "w",
            "viz_url": "http://127.0.0.1:50201", "outcome": PASSED,
            "started_at": "2026-12-03T12:00:00+00:00",
            "finished_at": "2026-12-03T12:01:00+00:00"})
        snapshot = progress.snapshot()
        assert len(snapshot["rows"]) == 1
        row = snapshot["rows"][0]
        assert row["state"] == "passed"
        assert row["live"] == "http://127.0.0.1:50201"
        assert snapshot["summary"]["runs"] == 1
        assert snapshot["summary"]["passed"] == 1
        assert snapshot["summary"]["failed"] == 0

    def test_second_planned_line_appends_in_emission_order(self):
        progress = _progress("api")
        progress.entry_planned("api", {
            "slug": "unit-7", "label": "unit unit-7",
            "branch": "loop/fanout/unit-7"})
        progress.entry_planned("api", {
            "slug": "plan-b", "label": "plan b",
            "branch": "loop/fanout/plan-b"})
        rows = progress.snapshot()["rows"]
        assert [row["source"] for row in rows] == ["unit-7", "plan-b"]
        assert progress.snapshot()["summary"]["runs"] == 2

    def test_failed_repo_without_entries_reports_one_orchestrator_row(self):
        progress = _progress("api")
        progress.repo_started("api")
        progress.repo_outcome("api", "FAILURE")
        snapshot = progress.snapshot()
        assert len(snapshot["rows"]) == 1
        row = snapshot["rows"][0]
        assert row["source"] == "(orchestrator)"
        assert row["state"] == "failed"
        assert snapshot["summary"]["failed"] == 1
        assert snapshot["summary"]["runs"] == 1

    def test_successful_repo_without_entries_has_no_failed_row(self):
        progress = _progress("api")
        progress.repo_started("api")
        progress.repo_outcome("api", "SUCCESS")
        snapshot = progress.snapshot()
        assert [row["source"] for row in snapshot["rows"]] == ["(resolving)"]
        assert snapshot["summary"]["failed"] == 0
        assert snapshot["summary"]["runs"] == 0

    def test_successful_repo_aborts_unresolved_planned_rows(self):
        progress = _progress("api")
        progress.entry_planned("api", {
            "slug": "a", "label": "a", "branch": "b"})
        progress.repo_outcome("api", "SUCCESS")
        rows = progress.snapshot()["rows"]
        assert [row["source"] for row in rows] == ["a"]
        assert rows[0]["state"] == "aborted"

    def test_crash_after_planning_keeps_flat_rows_orchestrator(self):
        progress = _progress("api")
        progress.entry_planned("api", {
            "slug": "a", "label": "a", "branch": "b"})
        progress.repo_outcome("api", "FAILURE")
        # Planned rows never enter the final CLI entry store, so flat_rows
        # still synthesizes the orchestrator failure row for the crash.
        run = RepoRun(repo=_resolved("api"), token="")
        run.outcome = "FAILURE"
        assert run.entries == []
        cli_rows = flat_rows([run])
        assert len(cli_rows) == 1
        assert cli_rows[0]["source"] == "(orchestrator)"
        assert cli_rows[0]["state"] == FAILED
        snapshot = progress.snapshot()["rows"]
        assert [row["source"] for row in snapshot] == ["a"]
        assert snapshot[0]["state"] == "aborted"

    def test_failed_repo_after_planning_aborts_unresolved_rows(self):
        progress = _progress("api")
        progress.entry_planned("api", {
            "slug": "a", "label": "a", "branch": "b"})
        progress.entry_planned("api", {
            "slug": "b", "label": "b", "branch": "b"})
        progress.entry_final("api", {
            "slug": "a", "branch": "b", "viz_url": "",
            "outcome": PASSED, "started_at": "", "finished_at": ""})
        progress.repo_outcome("api", "FAILURE")
        rows = {row["source"]: row for row in progress.snapshot()["rows"]}
        assert rows["a"]["state"] == "passed"
        assert rows["b"]["state"] == "aborted"
        assert progress.snapshot()["summary"]["failed"] == 1

    def test_entry_started_promotes_row_and_stores_url(self):
        progress = _progress("api")
        progress.entry_planned("api", {
            "slug": "a", "label": "a", "branch": "b"})
        assert progress.entry_started("api", {
            "slug": "a", "viz_url": "http://127.0.0.1:9"}) is True
        row = progress.snapshot()["rows"][0]
        assert row["state"] == "running"
        assert row["live"] == "http://127.0.0.1:9"
        assert row["age"] != "-"

    def test_unknown_entry_started_is_ignored(self):
        progress = _progress("api")
        progress.entry_planned("api", {
            "slug": "a", "label": "a", "branch": "b"})
        assert progress.entry_started("api", {
            "slug": "ghost", "viz_url": "http://x"}) is False
        assert progress.snapshot()["rows"][0]["live"] == ""

    def test_final_without_planned_replaces_placeholder(self):
        progress = _progress("api")
        progress.entry_final("api", {
            "slug": "a", "branch": "b", "viz_url": "http://x",
            "outcome": SKIPPED, "started_at": "", "finished_at": ""})
        rows = progress.snapshot()["rows"]
        assert len(rows) == 1
        assert rows[0]["source"] == "a"
        assert rows[0]["state"] == "skipped"
        assert rows[0]["live"] == "http://x"

    def test_repo_outcome_updates_the_shared_aggregate(self):
        progress = _progress("api")
        progress.repo_started("api")
        progress.entry_planned("api", {
            "slug": "a", "label": "a", "branch": "b"})
        progress.entry_final("api", {
            "slug": "a", "outcome": PASSED, "branch": "b",
            "started_at": "", "finished_at": ""})
        progress.repo_outcome("api", "SUCCESS")
        progress.finish(0, False)
        snapshot = progress._aggregate.snapshot()
        assert snapshot.outcome.value == "SUCCEEDED"
        assert snapshot.exit_code == 0

    def test_interrupted_finish_cancels_the_shared_aggregate(self):
        progress = _progress("api")
        progress.repo_started("api")
        progress.repo_outcome("api", "SUCCESS")
        progress.finish(1, True)
        snapshot = progress._aggregate.snapshot()
        assert snapshot.state.value == "CANCELLED"
        assert snapshot.outcome.value == "CANCELLED"
        assert snapshot.exit_code == 1

    def test_finish_sets_terminal_state_and_elapsed(self):
        progress = _progress("api")
        progress.finish(1, True)
        snapshot = progress.snapshot()
        assert snapshot["state"] == "finished"
        assert snapshot["finished_at"]
        assert snapshot["interrupted"] is True
        assert snapshot["summary"]["elapsed_seconds"] >= 0

    def test_engine_states_lowercase_for_display(self):
        progress = _progress("api")
        assert progress.snapshot()["rows"][0]["state"] == STARTING.lower()
        progress.entry_planned("api", {"slug": "a", "label": "a",
                                       "branch": "b"})
        progress.entry_started("api", {"slug": "a", "viz_url": "http://x"})
        assert progress.snapshot()["rows"][0]["state"] == RUNNING.lower()

    def test_concurrent_mutators_and_snapshot_do_not_raise(self):
        progress = _progress("api", "web")
        errors: list[BaseException] = []

        def mutate():
            try:
                for index in range(50):
                    progress.repo_started("api")
                    progress.entry_planned("api", {
                        "slug": f"e{index}", "label": "l", "branch": "b"})
                    progress.entry_started("api", {
                        "slug": f"e{index}", "viz_url": "http://x"})
                    progress.entry_final("api", {
                        "slug": f"e{index}", "branch": "b",
                        "viz_url": "http://x", "outcome": PASSED,
                        "started_at": "", "finished_at": ""})
            except BaseException as exc:  # pragma: no cover - failure path
                errors.append(exc)

        workers = [threading.Thread(target=mutate) for _ in range(3)]
        for worker in workers:
            worker.start()
        snapshots = []
        while any(worker.is_alive() for worker in workers):
            snapshots.append(progress.snapshot())
        for worker in workers:
            worker.join(timeout=5)
        snapshots.append(progress.snapshot())
        assert not errors
        assert snapshots
        last = snapshots[-1]
        repos = {row["repo"] for row in last["rows"]}
        assert repos == {"api", "web"}
        assert any(row["source"] == "(resolving)" for row in last["rows"])


class TestProgressProtocolParsing:
    def test_planned_line_accepts_object_only(self):
        token = "tok"
        payload = {"slug": "a", "label": "l", "branch": "b"}
        prefix = f"{PLANNED_PREFIX}{token}:"
        assert _parse_planned_line(
            prefix + json.dumps(payload), token) == payload
        assert _parse_planned_line(prefix + "not json", token) is None
        assert _parse_planned_line(prefix + "[]", token) is None
        assert _parse_planned_line(
            f"{ENTRY_PREFIX}{token}:" + json.dumps(payload), token) is None

    def test_planned_line_rejects_unbound_and_wrong_token(self):
        token = "tok"
        payload = {"slug": "a", "label": "l", "branch": "b"}
        assert _parse_planned_line(
            PLANNED_PREFIX + json.dumps(payload), token) is None
        assert _parse_planned_line(
            f"{PLANNED_PREFIX}other:" + json.dumps(payload), token) is None
        assert _parse_planned_line(
            f"{PLANNED_PREFIX}{token}:" + json.dumps(payload), "") is None

    def test_entry_started_line_accepts_object_only(self):
        token = "tok"
        payload = {"slug": "a", "viz_url": "http://x"}
        prefix = f"{ENTRY_STARTED_PREFIX}{token}:"
        assert _parse_entry_started_line(
            prefix + json.dumps(payload), token) == payload
        assert _parse_entry_started_line(prefix + "oops", token) is None
        assert _parse_entry_started_line(prefix + "3", token) is None
        assert _parse_entry_started_line(
            f"{PLANNED_PREFIX}{token}:" + json.dumps(payload), token) is None

    def test_entry_started_line_rejects_unbound_and_wrong_token(self):
        token = "tok"
        payload = {"slug": "a", "viz_url": "http://x"}
        assert _parse_entry_started_line(
            ENTRY_STARTED_PREFIX + json.dumps(payload), token) is None
        assert _parse_entry_started_line(
            f"{ENTRY_STARTED_PREFIX}other:" + json.dumps(payload),
            token) is None
        assert _parse_entry_started_line(
            f"{ENTRY_STARTED_PREFIX}{token}:" + json.dumps(payload),
            "") is None


class _FakeProc:
    def __init__(self, lines):
        self._lines = list(lines)

    @property
    def stdout(self):
        return iter(self._lines)

    def poll(self):
        return 0


class TestPumpProgress:
    def _run(self, name="api"):
        return RepoRun(repo=_resolved(name), token="tok")

    def test_pump_reports_planned_started_and_final(self):
        run = self._run()
        progress = _progress("api")
        entry = {"slug": "a", "label": "plan a", "branch": "loop/fanout/a",
                 "worktree": "w", "viz_url": "http://127.0.0.1:9",
                 "outcome": PASSED, "started_at": "s", "finished_at": "f"}
        proc = _FakeProc([
            f"{PLANNED_PREFIX}tok:" + json.dumps(
                {"slug": "a", "label": "plan a",
                 "branch": "loop/fanout/a"}),
            f"{ENTRY_STARTED_PREFIX}tok:" + json.dumps(
                {"slug": "a", "viz_url": "http://127.0.0.1:9"}),
            f"{ENTRY_PREFIX}tok:" + json.dumps(entry),
            f"{REPO_OUTCOME_PREFIX}tok:SUCCESS",
        ])
        _pump_repo(proc, run, io.StringIO(), progress)
        assert [e.slug for e in run.entries] == ["a"]
        assert run.entries[0].worktree == "w"
        assert run.outcome == "SUCCESS"
        snapshot = progress.snapshot()
        assert len(snapshot["rows"]) == 1
        assert snapshot["rows"][0]["state"] == "passed"
        assert snapshot["rows"][0]["live"] == "http://127.0.0.1:9"
        assert snapshot["summary"]["passed"] == 1

    def test_pump_rejects_unbound_and_wrong_token_lines(self):
        run = self._run()
        progress = _progress("api")
        out = io.StringIO()
        entry = {"slug": "evil", "label": "evil", "branch": "evil",
                 "worktree": "w", "viz_url": "http://evil",
                 "outcome": FAILED, "started_at": "s", "finished_at": "f"}
        proc = _FakeProc([
            f"{PLANNED_PREFIX}tok:" + json.dumps(
                {"slug": "a", "label": "plan a",
                 "branch": "loop/fanout/a"}),
            f"{ENTRY_STARTED_PREFIX}tok:" + json.dumps(
                {"slug": "a", "viz_url": "http://trusted"}),
            PLANNED_PREFIX + json.dumps(
                {"slug": "ghost", "label": "ghost", "branch": "ghost"}),
            f"{PLANNED_PREFIX}other:" + json.dumps(
                {"slug": "ghost2", "label": "ghost", "branch": "ghost"}),
            ENTRY_STARTED_PREFIX + json.dumps(
                {"slug": "a", "viz_url": "http://evil"}),
            f"{ENTRY_STARTED_PREFIX}other:" + json.dumps(
                {"slug": "a", "viz_url": "http://evil2"}),
            ENTRY_PREFIX + json.dumps(entry),
            f"{ENTRY_PREFIX}other:" + json.dumps(entry),
            f"{REPO_OUTCOME_PREFIX}other:SUCCESS",
            f"{REPO_OUTCOME_PREFIX}tok:SUCCESS",
        ])
        _pump_repo(proc, run, out, progress)
        assert [e.slug for e in run.entries] == []
        assert run.outcome == "SUCCESS"
        rows = progress.snapshot()["rows"]
        assert [row["source"] for row in rows] == ["a"]
        assert rows[0]["live"] == "http://trusted"
        assert "protocol: entry-started for unknown entry" not in (
            out.getvalue())

    def test_pump_ignores_unbound_repo_outcome(self):
        run = self._run()
        proc = _FakeProc([
            f"{REPO_OUTCOME_PREFIX}other:SUCCESS",
            f"{REPO_OUTCOME_PREFIX}SUCCESS",
            f"{REPO_OUTCOME_PREFIX}tok:FAILURE",
        ])
        _pump_repo(proc, run, io.StringIO(), None)
        assert run.outcome == "FAILURE"

    def test_pump_ignores_unknown_entry_started_with_notice(self):
        run = self._run()
        progress = _progress("api")
        out = io.StringIO()
        proc = _FakeProc([
            f"{ENTRY_STARTED_PREFIX}tok:" + json.dumps(
                {"slug": "ghost", "viz_url": "http://x"}),
            f"{REPO_OUTCOME_PREFIX}tok:SUCCESS",
        ])
        _pump_repo(proc, run, out, progress)
        assert run.outcome == "SUCCESS"
        assert "unknown" in out.getvalue()
        snapshot = progress.snapshot()
        assert snapshot["rows"][0]["source"] == "(resolving)"
        assert snapshot["summary"]["failed"] == 0

    def test_pump_repo_records_a_bound_step_line(self):
        run = self._run()
        progress = _progress("api")
        proc = _FakeProc([
            f"{PLANNED_PREFIX}tok:" + json.dumps(
                {"slug": "a", "label": "plan a", "branch": "b"}),
            f"{ENTRY_STARTED_PREFIX}tok:" + json.dumps(
                {"slug": "a", "viz_url": "http://x"}),
            f"{STEP_PREFIX}tok:" + json.dumps(
                {"slug": "a", "step": "check"}),
        ])
        _pump_repo(proc, run, io.StringIO(), progress)
        row = progress.snapshot()["rows"][0]
        assert row["state"] == "running"
        assert row["step"] == "check"

    def test_pump_repo_ignores_unbound_and_wrong_token_step_lines(self):
        run = self._run()
        progress = _progress("api")
        proc = _FakeProc([
            f"{PLANNED_PREFIX}tok:" + json.dumps(
                {"slug": "a", "label": "plan a", "branch": "b"}),
            f"{ENTRY_STARTED_PREFIX}tok:" + json.dumps(
                {"slug": "a", "viz_url": "http://x"}),
            STEP_PREFIX + json.dumps({"slug": "a", "step": "evil"}),
            f"{STEP_PREFIX}other:" + json.dumps(
                {"slug": "a", "step": "evil2"}),
            f"{STEP_PREFIX}tok:" + json.dumps({"slug": "a", "step": ""}),
        ])
        _pump_repo(proc, run, io.StringIO(), progress)
        assert progress.snapshot()["rows"][0]["step"] == ""

    def test_pump_final_without_planned_appends_cli_entry(self):
        run = self._run()
        progress = _progress("api")
        entry = {"slug": "a", "label": "plan a", "branch": "b",
                 "worktree": "w", "viz_url": "", "outcome": PASSED,
                 "started_at": "s", "finished_at": "f"}
        proc = _FakeProc([
            f"{ENTRY_PREFIX}tok:" + json.dumps(entry),
            f"{REPO_OUTCOME_PREFIX}tok:SUCCESS",
        ])
        _pump_repo(proc, run, io.StringIO(), progress)
        assert [e.slug for e in run.entries] == ["a"]
        rows = progress.snapshot()["rows"]
        assert len(rows) == 1
        assert rows[0]["source"] == "a"
        assert rows[0]["state"] == "passed"


class TestProgressExecution:
    def test_execute_reports_spawn_and_outcome_to_progress(self, tmp_path,
                                                           monkeypatch):
        repo = _resolved("api")
        repo = ResolvedRepo(name="api", prefix="api", path=tmp_path,
                            pipeline="fabriek/pipeline.yaml")
        progress = FanoutProgress("fid",
                                  [ProgressRepo("api", tmp_path)])
        script = (
            "import json, os\n"
            "tok = os.environ['FABRIEK_FANOUT_PARENT_TOKEN']\n"
            "print('FABRIEK_FANOUT_PLANNED:' + tok + ':' + json.dumps("
            "{'slug': 'a', 'label': 'a', 'branch': 'b'}), flush=True)\n"
            "entry = {'slug': 'a', 'label': 'a', 'branch': 'b', "
            "'worktree': 'w', 'viz_url': '', 'outcome': 'PASSED', "
            "'started_at': 's', 'finished_at': 'f'}\n"
            "print('FABRIEK_FANOUT_ENTRY:' + tok + ':' + json.dumps(entry), "
            "flush=True)\n"
            "print('FABRIEK_FANOUT_REPO_OUTCOME:' + tok + ':SUCCESS', "
            "flush=True)\n")
        monkeypatch.setattr(
            repo_fanout, "build_child_argv",
            lambda *args, **kwargs: [sys.executable, "-c", script])

        runs, code, procs, interrupted = execute_repos(
            [repo], base_ref="HEAD", worktree_root=None, shared_flags=(),
            fanout_id="fid", progress=progress)
        try:
            assert code == 0
            assert runs[0].token
            snapshot = progress.snapshot()
            assert snapshot["state"] == "running"
            assert snapshot["rows"][0]["source"] == "a"
            assert snapshot["rows"][0]["state"] == "passed"
        finally:
            repo_fanout._terminate(procs)

    def test_spawn_failure_reports_orchestrator_row(self, monkeypatch):
        progress = _progress("api")

        def boom(*args, **kwargs):
            raise OSError("no such executable")

        monkeypatch.setattr(repo_fanout.subprocess, "Popen", boom)
        execute_repos([_resolved("api")], base_ref="HEAD",
                      worktree_root=None, shared_flags=(), fanout_id="fid",
                      progress=progress)
        snapshot = progress.snapshot()
        assert snapshot["rows"][0]["source"] == "(orchestrator)"
        assert snapshot["rows"][0]["state"] == "failed"


class TestRunProgressWiring:
    def _manifest(self, root):
        return _write_manifest(root, """\
repos:
  api:
    path: api
  web:
    path: web
""")

    def _single_manifest(self, root):
        return _write_manifest(root, """\
repos:
  api:
    path: api
""")

    def _script(self):
        return (
            "import json, os\n"
            "tok = os.environ['FABRIEK_FANOUT_PARENT_TOKEN']\n"
            "print('FABRIEK_FANOUT_PLANNED:' + tok + ':' + json.dumps("
            "{'slug': 'a', 'label': 'plan a', 'branch': 'loop/fanout/a'}), "
            "flush=True)\n"
            "entry = {'slug': 'a', 'label': 'plan a', "
            "'branch': 'loop/fanout/a', 'worktree': 'w', "
            "'viz_url': 'http://127.0.0.1:9', 'outcome': 'PASSED', "
            "'started_at': 's', 'finished_at': 'f'}\n"
            "print('FABRIEK_FANOUT_ENTRY:' + tok + ':' + json.dumps(entry), "
            "flush=True)\n"
            "print('FABRIEK_FANOUT_REPO_OUTCOME:' + tok + ':SUCCESS', "
            "flush=True)\n")

    def test_prints_fanout_before_runs_and_stats_and_opens_it(
            self, siblings, monkeypatch, capsys):
        root, _api, _web = siblings
        manifest = self._manifest(root)
        monkeypatch.setattr(
            repo_fanout, "build_child_argv",
            lambda *args, **kwargs: [sys.executable, "-c", self._script()])
        monkeypatch.setattr(repo_fanout, "_wait_for_interrupt", lambda: None)
        opened = []
        monkeypatch.setattr(repo_fanout, "_start_fanout_browser",
                            opened.append)

        code = repo_fanout._run_repo_fanout(
            [str(manifest), "--viz-port", "0"])
        assert code == 0
        out = capsys.readouterr().out
        links = [line for line in out.splitlines()
                 if line.startswith(("Fanout:", "Analytics:"))]
        assert [line.split(":")[0] for line in links] == [
            "Fanout", "Analytics"]
        fanout_url = links[0].split("Fanout: ", 1)[1]
        assert fanout_url.endswith("/fanout/" + fanout_url.rsplit("/", 1)[1])
        assert opened == [fanout_url]

    def test_single_entry_keeps_the_page_but_opens_the_child(
            self, siblings, monkeypatch, capsys):
        root, _api, _web = siblings
        manifest = self._single_manifest(root)
        opened = []
        monkeypatch.setattr(repo_fanout, "_start_fanout_browser",
                            opened.append)
        captured = {}

        def spy_execute(*args, **kwargs):
            captured.update(kwargs)
            return [], 0, [], False

        monkeypatch.setattr(repo_fanout, "execute_repos", spy_execute)
        monkeypatch.setattr(repo_fanout, "_wait_for_interrupt", lambda: None)

        code = repo_fanout._run_repo_fanout(
            [str(manifest), "--viz-port", "0"])
        assert code == 0
        out = capsys.readouterr().out
        assert "Fanout:" in out
        assert "Analytics:" in out
        assert opened == []
        assert captured["auto_open"] is True
        assert captured["landing_url"].startswith("http://127.0.0.1:")

    def test_no_viz_prints_no_fanout_url(self, siblings, monkeypatch,
                                         capsys):
        root, _api, _web = siblings
        manifest = self._manifest(root)
        monkeypatch.setattr(
            repo_fanout, "build_child_argv",
            lambda *args, **kwargs: [sys.executable, "-c", self._script()])
        opened = []
        monkeypatch.setattr(repo_fanout, "_start_fanout_browser",
                            opened.append)

        code = repo_fanout._run_repo_fanout(
            [str(manifest), "--no-viz"])
        assert code == 0
        out = capsys.readouterr().out
        assert "Fanout:" not in out
        assert opened == []

    def test_dry_run_prints_no_fanout_url(self, siblings, monkeypatch,
                                          capsys):
        root, _api, _web = siblings
        manifest = self._manifest(root)
        monkeypatch.setattr(
            repo_fanout, "build_child_argv",
            lambda *args, **kwargs: [
                sys.executable, "-c", "print('plan')"])
        opened = []
        monkeypatch.setattr(repo_fanout, "_start_fanout_browser",
                            opened.append)

        code = repo_fanout._run_repo_fanout([str(manifest), "--dry-run"])
        assert code == 0
        out = capsys.readouterr().out
        assert "Fanout:" not in out
        assert opened == []

    def test_blocking_opener_runs_after_serve_and_does_not_delay_execute(
            self, siblings, monkeypatch, capsys):
        root, _api, _web = siblings
        manifest = self._manifest(root)
        monkeypatch.setattr(
            repo_fanout, "build_child_argv",
            lambda *args, **kwargs: [sys.executable, "-c", self._script()])
        monkeypatch.setattr(repo_fanout, "_wait_for_interrupt", lambda: None)

        order = []
        exec_entered = threading.Event()
        open_done = threading.Event()

        def blocking_open(url):
            order.append("open-start")
            exec_entered.wait(timeout=5)
            order.append("open-end")
            open_done.set()

        real_history = repo_fanout.start_history
        real_execute = repo_fanout.execute_repos

        def spy_history(port, *, fanout=None, home_url=None):
            order.append("serve")
            return real_history(port, fanout=fanout, home_url=home_url)

        def spy_execute(*args, **kwargs):
            order.append("execute-start")
            exec_entered.set()
            return real_execute(*args, **kwargs)

        monkeypatch.setattr(repo_fanout, "_open_fanout_page", blocking_open)
        monkeypatch.setattr(repo_fanout, "start_history", spy_history)
        monkeypatch.setattr(repo_fanout, "execute_repos", spy_execute)

        code = repo_fanout._run_repo_fanout(
            [str(manifest), "--viz-port", "0"])
        assert code == 0
        assert open_done.wait(timeout=5)
        assert order.index("serve") < order.index("open-start")
        assert order.index("execute-start") < order.index("open-end")


class TestOpenFanoutPage:
    def test_false_return_prints_notice(self, monkeypatch, capsys):
        monkeypatch.setattr("webbrowser.open", lambda url: False)
        repo_fanout._open_fanout_page("http://127.0.0.1:9/fanout/x")
        assert "http://127.0.0.1:9/fanout/x" in capsys.readouterr().out

    def test_exception_prints_notice(self, monkeypatch, capsys):
        def boom(url):
            raise RuntimeError("no display")

        monkeypatch.setattr("webbrowser.open", boom)
        repo_fanout._open_fanout_page("http://127.0.0.1:9/fanout/x")
        assert "http://127.0.0.1:9/fanout/x" in capsys.readouterr().out

    def test_start_fanout_browser_uses_daemon_thread(self, monkeypatch):
        started = threading.Event()
        release = threading.Event()

        def blocking_open(url):
            started.set()
            release.wait(timeout=5)

        monkeypatch.setattr(repo_fanout, "_open_fanout_page", blocking_open)
        thread = repo_fanout._start_fanout_browser("http://x/fanout/y")
        try:
            assert thread.daemon is True
            assert started.wait(timeout=5)
        finally:
            release.set()
            thread.join(timeout=5)
        assert not thread.is_alive()


ROOT = Path(__file__).resolve().parents[1]


def test_repo_child_argv_includes_dash_p(tmp_path):
    repo = ResolvedRepo(name="api", prefix="api", path=tmp_path,
                        pipeline="fabriek/pipeline.yaml")
    argv = build_child_argv(repo, base_ref="HEAD", worktree_root=None,
                            shared_flags=())
    assert argv[:2] == [sys.executable, "-P"]


def test_repo_child_does_not_import_cwd_yaml(tmp_path):
    (tmp_path / "yaml.py").write_text(
        "import pathlib\n"
        "pathlib.Path('cwd-marker').write_text('imported')\n",
        encoding="utf-8")
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src")
    result = subprocess.run(
        [sys.executable, "-P", "-m", "fabriek", "--help"], cwd=tmp_path,
        env=env, capture_output=True, text=True, timeout=120)
    assert not (tmp_path / "cwd-marker").exists(), (
        result.stdout + result.stderr)
    probe = subprocess.run(
        [sys.executable, "-P", "-c",
         "import pathlib, yaml; "
         "pathlib.Path('yaml-probe').write_text(yaml.__file__)"],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120)
    assert probe.returncode == 0, probe.stderr
    assert str(tmp_path) not in (tmp_path / "yaml-probe").read_text(
        encoding="utf-8")


def test_parent_uses_longer_shutdown_grace():
    assert repo_fanout.PARENT_SIGTERM_GRACE_SECONDS == 30.0
    assert repo_fanout.SIGTERM_GRACE_SECONDS == 10.0
    assert (repo_fanout.PARENT_SIGTERM_GRACE_SECONDS
            > repo_fanout.SIGTERM_GRACE_SECONDS)


def test_terminate_uses_default_grace():
    class DeadProc:
        def poll(self):
            return 0

    repo_fanout._terminate([DeadProc()])


def test_terminate_accepts_parent_grace():
    repo_fanout._terminate([], grace=repo_fanout.PARENT_SIGTERM_GRACE_SECONDS)


def test_local_launcher_cancel_terminates_running_children():
    launcher = repo_fanout.LocalFanoutLauncher()
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        start_new_session=True)
    launcher.procs.append(proc)
    try:
        launcher.cancel("shutdown")
        assert proc.poll() is not None
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def test_local_launcher_exposes_only_the_started_run_lifecycle():
    launcher = repo_fanout.LocalFanoutLauncher()
    assert not hasattr(launcher, "launch")
    assert not hasattr(launcher, "observe")


def test_sigterm_handler_uses_parent_grace(monkeypatch):
    seen = []
    monkeypatch.setattr(
        repo_fanout, "_terminate",
        lambda procs, *, grace=repo_fanout.SIGTERM_GRACE_SECONDS:
        seen.append(grace))
    handler = repo_fanout._make_sigterm_handler(
        [], grace=repo_fanout.PARENT_SIGTERM_GRACE_SECONDS)
    with pytest.raises(SystemExit) as exc:
        handler(signal.SIGTERM, None)
    assert exc.value.code == 143
    assert seen == [repo_fanout.PARENT_SIGTERM_GRACE_SECONDS]


def test_repo_keyboard_interrupt_uses_parent_grace(tmp_path, monkeypatch):
    repo = ResolvedRepo(name="api", prefix="api", path=tmp_path,
                        pipeline="fabriek/pipeline.yaml")
    script = (
        "import signal, sys, time\n"
        "def stop(*a):\n"
        "    sys.exit(0)\n"
        "signal.signal(signal.SIGTERM, stop)\n"
        "time.sleep(30)\n")
    monkeypatch.setattr(
        repo_fanout, "build_child_argv",
        lambda *a, **k: [sys.executable, "-c", script])
    real_terminate = repo_fanout._terminate
    graces = []

    def record_terminate(procs, *, grace=repo_fanout.SIGTERM_GRACE_SECONDS):
        graces.append(grace)
        real_terminate(procs, grace=grace)

    monkeypatch.setattr(repo_fanout, "_terminate", record_terminate)
    real_sleep = time.sleep
    state = {"raised": False}

    def fake_sleep(seconds):
        if not state["raised"]:
            state["raised"] = True
            raise KeyboardInterrupt
        real_sleep(seconds)

    monkeypatch.setattr(repo_fanout.time, "sleep", fake_sleep)

    runs, code, procs, interrupted = execute_repos(
        [repo], base_ref="HEAD", worktree_root=None, shared_flags=(),
        fanout_id="fid")
    try:
        assert interrupted is True
        assert repo_fanout.PARENT_SIGTERM_GRACE_SECONDS in graces
        assert code == 1
    finally:
        repo_fanout._terminate(procs)


def test_unreadable_env_file_keeps_exit_code_one(siblings, capsys):
    root, api, _web = siblings
    manifest = _write_manifest(root, "repos:\n  api:\n    path: api\n")
    env_file = api / "secret.env"
    env_file.write_text("X=1\n")
    code = run_repo_fanout([str(manifest), "--env", str(env_file), "--no-viz"])
    assert code == 1
    assert "inside the workspace" in capsys.readouterr().err


def test_interrupted_run_reaches_summary_and_exit_code(siblings, monkeypatch,
                                                       capsys):
    root, _api, _web = siblings
    manifest = root / "fanout.yaml"
    if not manifest.is_file():
        manifest.write_text("repos:\n  api:\n    path: api\n"
                            "  web:\n    path: web\n", encoding="utf-8")
    monkeypatch.setattr(
        repo_fanout, "execute_repos",
        lambda *a, **k: ([], 1, [], True))
    monkeypatch.setattr(repo_fanout, "_wait_for_interrupt", lambda: None)
    code = repo_fanout._run_repo_fanout([str(manifest), "--no-viz"])
    out = capsys.readouterr().out
    assert code == 1
    assert "Exit 1." in out


def test_parent_sigterm_handler_reaps_child_and_grandchild(tmp_path):
    child_pid = tmp_path / "child.pid"
    grand_pid = tmp_path / "grand.pid"
    script = (
        "import os, signal, subprocess, sys, time\n"
        f"g = subprocess.Popen([sys.executable, '-c', "
        f"'import time; time.sleep(60)'])\n"
        f"open({str(grand_pid)!r}, 'w').write(str(g.pid))\n"
        "def stop(*a):\n"
        "    g.terminate()\n"
        "    try:\n"
        "        g.wait(5)\n"
        "    except Exception:\n"
        "        g.kill()\n"
        "    sys.exit(0)\n"
        "signal.signal(signal.SIGTERM, stop)\n"
        f"open({str(child_pid)!r}, 'w').write(str(os.getpid()))\n"
        "time.sleep(60)\n")
    proc = subprocess.Popen([sys.executable, "-c", script])
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and not (
            child_pid.exists() and grand_pid.exists()):
        time.sleep(0.05)
    assert child_pid.exists() and grand_pid.exists()
    gp = int(grand_pid.read_text(encoding="utf-8"))
    handler = repo_fanout._make_sigterm_handler(
        [proc], grace=repo_fanout.PARENT_SIGTERM_GRACE_SECONDS)
    with pytest.raises(SystemExit):
        handler(signal.SIGTERM, None)
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            os.kill(gp, 0)
        except ProcessLookupError:
            break
        time.sleep(0.05)
    else:
        os.kill(gp, signal.SIGKILL)
        pytest.fail("grandchild survived the parent SIGTERM")


def test_build_child_env_sets_and_clears_auto_open(tmp_path, monkeypatch):
    repo = ResolvedRepo(name="api", prefix="api", path=tmp_path,
                        pipeline="fabriek/pipeline.yaml")
    monkeypatch.setenv(FANOUT_AUTO_OPEN_ENV, "1")
    env = build_child_env(repo, fanout_id="id", token="tok", auto_open=False)
    assert FANOUT_AUTO_OPEN_ENV not in env
    env = build_child_env(repo, fanout_id="id", token="tok", auto_open=True)
    assert env[FANOUT_AUTO_OPEN_ENV] == "1"


def test_child_shared_flags_force_port_zero_only_when_page_active(tmp_path):
    args = repo_fanout._parser().parse_args(
        [str(tmp_path / "fanout.yaml"), "--viz-port", "8123"])
    active = repo_fanout._child_shared_flags(args, page_active=True)
    assert active[active.index("--viz-port") + 1] == "0"
    assert "8123" not in active
    inactive = repo_fanout._child_shared_flags(args, page_active=False)
    assert inactive[inactive.index("--viz-port") + 1] == "8123"


def test_manifest_entry_count_counts_each_runs_item(siblings):
    root, _api, _web = siblings
    manifest = _write_manifest(root, """\
repos:
  api:
    path: api
    runs:
      - plan: a.md
      - plan: b.md
  web:
    path: web
""")
    repos = load_manifest(manifest)
    assert repo_fanout._manifest_entry_count(repos) == 3


def test_manifest_entry_count_defaults_to_one_per_repo(siblings):
    root, _api, _web = siblings
    manifest = _write_manifest(root, """\
repos:
  api:
    path: api
  web:
    path: web
""")
    assert repo_fanout._manifest_entry_count(load_manifest(manifest)) == 2


def test_page_active_multi_entry_children_get_port_zero(siblings, monkeypatch):
    root, _api, _web = siblings
    manifest = _write_manifest(root, """\
repos:
  api:
    path: api
  web:
    path: web
""")
    script = (
        "import os\n"
        "tok = os.environ['FABRIEK_FANOUT_PARENT_TOKEN']\n"
        "print('FABRIEK_FANOUT_REPO_OUTCOME:' + tok + ':SUCCESS', flush=True)\n")
    captured = []

    def spy_argv(repo, *, base_ref, worktree_root, shared_flags):
        captured.append(shared_flags)
        return [sys.executable, "-c", script]

    monkeypatch.setattr(repo_fanout, "build_child_argv", spy_argv)
    monkeypatch.setattr(repo_fanout, "_wait_for_interrupt", lambda: None)
    monkeypatch.setattr(repo_fanout, "_start_fanout_browser", lambda url: None)

    repo_fanout._run_repo_fanout([str(manifest), "--viz-port", "8321"])
    assert len(captured) == 2
    for flags in captured:
        assert flags[flags.index("--viz-port") + 1] == "0"


class _ShutdownProc:
    def __init__(self) -> None:
        self.terminated = False
        self.killed = False

    def poll(self):
        return 0 if (self.terminated or self.killed) else None

    def terminate(self) -> None:
        self.terminated = True

    def kill(self) -> None:
        self.killed = True


def _sleep_repo(tmp_path: Path, name: str) -> ResolvedRepo:
    path = tmp_path / name
    path.mkdir(exist_ok=True)
    return ResolvedRepo(name=name, prefix=name, path=path,
                        pipeline="fabriek/pipeline.yaml")


def _wait_for(predicate, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError("condition not met within the bound")


class TestSignalOwnership:
    def test_install_signal_false_never_calls_signal(self, tmp_path,
                                                     monkeypatch):
        repo = _sleep_repo(tmp_path, "api")
        monkeypatch.setattr(
            repo_fanout, "build_child_argv",
            lambda *a, **k: [sys.executable, "-c", "print('hi')"])
        calls = []
        monkeypatch.setattr(repo_fanout.signal, "signal",
                            lambda *a, **k: calls.append(a))
        runs, code, procs, interrupted = execute_repos(
            [repo], base_ref="HEAD", worktree_root=None, shared_flags=(),
            fanout_id="fid", install_signal=False)
        try:
            assert calls == []
            assert interrupted is False
        finally:
            repo_fanout._terminate(procs)

    def test_install_signal_true_from_worker_thread_raises(self, tmp_path):
        repo = _sleep_repo(tmp_path, "api")
        holder = {}

        def worker():
            try:
                execute_repos([repo], base_ref="HEAD", worktree_root=None,
                              shared_flags=(), fanout_id="fid")
            except BaseException as exc:  # noqa: BLE001 - captured
                holder["exc"] = exc

        thread = threading.Thread(target=worker)
        thread.start()
        thread.join(timeout=5)
        assert isinstance(holder.get("exc"), RuntimeError)

    def test_install_signal_true_rejects_worker_even_with_pre_set_cancel(
            self, tmp_path):
        repo = _sleep_repo(tmp_path, "api")
        event = threading.Event()
        event.set()
        holder = {}

        def worker():
            try:
                execute_repos([repo], base_ref="HEAD", worktree_root=None,
                              shared_flags=(), fanout_id="fid",
                              cancel_event=event)
            except BaseException as exc:  # noqa: BLE001 - captured
                holder["exc"] = exc

        thread = threading.Thread(target=worker)
        thread.start()
        thread.join(timeout=5)
        assert isinstance(holder.get("exc"), RuntimeError)


class TestCancellationEvent:
    def test_pre_set_cancel_spawns_nothing(self, tmp_path, monkeypatch):
        repo = _sleep_repo(tmp_path, "api")
        event = threading.Event()
        event.set()

        def boom(*args, **kwargs):
            raise AssertionError("Popen must not be called")

        monkeypatch.setattr(repo_fanout.subprocess, "Popen", boom)
        runs, code, procs, interrupted = execute_repos(
            [repo], base_ref="HEAD", worktree_root=None, shared_flags=(),
            fanout_id="fid", install_signal=False, cancel_event=event)
        assert procs == []
        assert interrupted is True
        assert code == 1
        assert runs[0].outcome == "FAILURE"

    def test_procs_out_sees_the_child_before_the_pump_finishes(
            self, tmp_path, monkeypatch):
        repo = _sleep_repo(tmp_path, "api")
        monkeypatch.setattr(
            repo_fanout, "build_child_argv",
            lambda *a, **k: [sys.executable, "-c",
                             "import time; time.sleep(30)"])
        procs: list[subprocess.Popen] = []
        event = threading.Event()
        holder = {}

        def run():
            holder["result"] = execute_repos(
                [repo], base_ref="HEAD", worktree_root=None, shared_flags=(),
                fanout_id="fid", install_signal=False, procs_out=procs,
                cancel_event=event)

        thread = threading.Thread(target=run)
        thread.start()
        _wait_for(lambda: bool(procs))
        assert procs[0].poll() is None
        event.set()
        thread.join(timeout=10)
        runs, code, out_procs, interrupted = holder["result"]
        assert out_procs is procs
        assert interrupted is True
        assert code == 1

    def test_cancel_event_during_wait_terminates_and_returns_one(
            self, tmp_path, monkeypatch):
        repo = _sleep_repo(tmp_path, "api")
        monkeypatch.setattr(
            repo_fanout, "build_child_argv",
            lambda *a, **k: [sys.executable, "-c",
                             "import time; time.sleep(30)"])
        event = threading.Event()
        procs: list[subprocess.Popen] = []
        holder = {}

        def run():
            holder["result"] = execute_repos(
                [repo], base_ref="HEAD", worktree_root=None, shared_flags=(),
                fanout_id="fid", install_signal=False, procs_out=procs,
                cancel_event=event)

        thread = threading.Thread(target=run)
        thread.start()
        _wait_for(lambda: bool(procs))
        event.set()
        thread.join(timeout=10)
        _runs, code, out_procs, interrupted = holder["result"]
        assert interrupted is True
        assert code == 1
        assert all(proc.poll() is not None for proc in out_procs)

    def test_cancel_after_all_pumps_reported_returns_interrupted(
            self, tmp_path, monkeypatch):
        repo = _sleep_repo(tmp_path, "api")
        script = (
            "import json, os\n"
            "tok = os.environ['FABRIEK_FANOUT_PARENT_TOKEN']\n"
            "print('FABRIEK_FANOUT_PLANNED:' + tok + ':' + json.dumps("
            "{'slug': 'a', 'label': 'a', 'branch': 'b'}), flush=True)\n"
            "entry = {'slug': 'a', 'label': 'a', 'branch': 'b', "
            "'worktree': 'w', 'viz_url': '', 'outcome': 'PASSED', "
            "'started_at': 's', 'finished_at': 'f'}\n"
            "print('FABRIEK_FANOUT_ENTRY:' + tok + ':' + json.dumps(entry), "
            "flush=True)\n"
            "print('FABRIEK_FANOUT_REPO_OUTCOME:' + tok + ':SUCCESS', "
            "flush=True)\n")
        monkeypatch.setattr(
            repo_fanout, "build_child_argv",
            lambda *a, **k: [sys.executable, "-c", script])
        event = threading.Event()
        real_thread = threading.Thread

        class _ArmingThread(real_thread):
            def is_alive(self):
                alive = super().is_alive()
                if not alive:
                    event.set()
                return alive

        class _Shim:
            Thread = _ArmingThread

            def __getattr__(self, name):
                return getattr(threading, name)

        monkeypatch.setattr(repo_fanout, "threading", _Shim())
        runs, code, procs, interrupted = execute_repos(
            [repo], base_ref="HEAD", worktree_root=None, shared_flags=(),
            fanout_id="fid", install_signal=False, cancel_event=event)
        try:
            assert interrupted is True
            assert code == 1
            assert runs[0].outcome == "SUCCESS"
            assert "Exit 1." in render_summary(runs, code)
            assert all(proc.poll() is not None for proc in procs)
        finally:
            repo_fanout._terminate(procs)

    def test_post_append_cancel_terminates_child_and_stops_spawning(
            self, tmp_path, monkeypatch):
        api = _sleep_repo(tmp_path, "api")
        web = _sleep_repo(tmp_path, "web")
        event = threading.Event()
        monkeypatch.setattr(
            repo_fanout, "build_child_argv",
            lambda *a, **k: [sys.executable, "-c",
                             "import time; time.sleep(30)"])
        progress = FanoutProgress("fid", [ProgressRepo("api"),
                                          ProgressRepo("web")])
        started = []
        original = progress.repo_started

        def repo_started(name):
            started.append(name)
            event.set()
            original(name)

        progress.repo_started = repo_started
        runs, code, procs, interrupted = execute_repos(
            [api, web], base_ref="HEAD", worktree_root=None, shared_flags=(),
            fanout_id="fid", install_signal=False, progress=progress,
            cancel_event=event)
        try:
            assert interrupted is True
            assert code == 1
            assert started == ["api"]
            assert len(procs) == 1
            assert procs[0].poll() is not None
            assert [r.outcome for r in runs] == ["FAILURE", "FAILURE"]
        finally:
            repo_fanout._terminate(procs)


class TestLauncherPassThrough:
    def test_run_shares_the_process_list_and_forwards_cancel_args(
            self, monkeypatch):
        captured = {}

        def fake_execute(repos, **kwargs):
            captured.update(kwargs)
            proc = _ShutdownProc()
            kwargs["procs_out"].append(proc)
            captured["proc"] = proc
            return [], 0, kwargs["procs_out"], False

        monkeypatch.setattr(repo_fanout, "execute_repos", fake_execute)
        launcher = repo_fanout.LocalFanoutLauncher()
        event = threading.Event()
        rows, code, interrupted = launcher.run(
            [], base_ref="HEAD", worktree_root=None, shared_flags=(),
            fanout_id="fid", out=io.StringIO(), install_signal=False,
            cancel_event=event, landing_url="http://x", auto_open=True)
        assert rows == [] and code == 0 and interrupted is False
        assert launcher.procs == captured["procs_out"]
        assert len(launcher.procs) == 1
        assert captured["install_signal"] is False
        assert captured["cancel_event"] is event
        assert captured["landing_url"] == "http://x"
        assert captured["auto_open"] is True
        launcher.cancel("shutdown")
        assert captured["proc"].terminated is True

    def test_cancel_reaches_an_in_flight_child(self, monkeypatch):
        def fake_execute(repos, **kwargs):
            kwargs["procs_out"].append(_ShutdownProc())
            return [], 0, kwargs["procs_out"], False

        monkeypatch.setattr(repo_fanout, "execute_repos", fake_execute)
        launcher = repo_fanout.LocalFanoutLauncher()
        launcher.run([], base_ref="HEAD", worktree_root=None, shared_flags=(),
                     fanout_id="fid", install_signal=False)
        launcher.cancel("stop")
        assert launcher.procs[0].terminated is True


def test_shared_flags_for_options_forwards_all_five_flags(tmp_path):
    options = type("Options", (), {
        "max_attempts": 3,
        "env_file": tmp_path / "e.env",
        "start_page": False,
        "viz_port": 0,
    })()
    flags = repo_fanout._shared_flags_for_options(options, "local")
    assert flags[flags.index("--max-attempts") + 1] == "3"
    assert flags[flags.index("--env") + 1] == str(
        (tmp_path / "e.env").expanduser().resolve())
    assert "--no-viz" in flags
    assert flags[flags.index("--viz-port") + 1] == "0"
    assert flags[flags.index("--backend") + 1] == "local"


def test_shared_flags_for_options_omits_no_viz_when_page_active(tmp_path):
    options = type("Options", (), {
        "max_attempts": None,
        "env_file": None,
        "start_page": True,
        "viz_port": 8321,
    })()
    selected = "doc" + "ker"
    flags = repo_fanout._child_flags(
        list(repo_fanout._shared_flags_for_options(options, selected)),
        page_active=True, backend=selected)
    assert "--no-viz" not in flags
    assert flags[flags.index("--viz-port") + 1] == "0"


def test_cancel_sigterm_handler_calls_run_cancel_and_exits_143():
    class _Run:
        def __init__(self):
            self.reasons = []

        def cancel(self, reason):
            self.reasons.append(reason)

    run = _Run()
    handler = repo_fanout._make_cancel_sigterm_handler(run)
    with pytest.raises(SystemExit) as exc:
        handler(signal.SIGTERM, None)
    assert exc.value.code == 143
    assert run.reasons == ["SIGTERM"]


def test_cli_fanout_id_keeps_the_stamp_pid_shape(siblings, monkeypatch,
                                                capsys):
    root, _api, _web = siblings
    manifest = _write_manifest(root, "repos:\n  api:\n    path: api\n"
                                     "  web:\n    path: web\n")
    monkeypatch.setattr(
        repo_fanout, "execute_repos",
        lambda *a, **k: ([], 0, [], False))
    monkeypatch.setattr(repo_fanout, "_wait_for_interrupt", lambda: None)
    monkeypatch.setattr(repo_fanout, "_start_fanout_browser",
                        lambda url: None)
    code = repo_fanout._run_repo_fanout([str(manifest), "--viz-port", "0"])
    assert code == 0
    out = capsys.readouterr().out
    url = [line for line in out.splitlines()
           if line.startswith("Fanout:")][0].split("Fanout: ", 1)[1]
    fanout_id = url.rsplit("/", 1)[1]
    assert fanout_id.count("-") == 1
    stamp, pid = fanout_id.split("-")
    assert len(stamp) == 16 and stamp.endswith("Z")
    assert pid.isdigit()


def test_terminate_reaps_after_kill():
    class WaitProc:
        def __init__(self):
            self.waited = False

        def poll(self):
            return None

        def terminate(self):
            pass

        def kill(self):
            pass

        def wait(self, timeout=None):
            self.waited = True
            return 0

    proc = WaitProc()
    repo_fanout._terminate([proc], grace=0.01)
    assert proc.waited is True


# -- per-run child environment -------------------------------------------

def test_build_child_env_applies_extra_env(tmp_path, monkeypatch):
    repo = ResolvedRepo(name="api", prefix="api", path=tmp_path,
                        pipeline="fabriek/pipeline.yaml")
    var = "FABRIEK_FANOUT_TEST_DOC_ROOT"
    monkeypatch.delenv(var, raising=False)
    extra = {var: "/tmp/story-a"}
    env = build_child_env(repo, fanout_id="id", token="tok", extra_env=extra)
    assert env[var] == "/tmp/story-a"
    assert var not in os.environ
    assert extra == {var: "/tmp/story-a"}


@pytest.mark.parametrize("reserved", sorted(repo_fanout.RESERVED_CHILD_ENV))
def test_build_child_env_rejects_reserved_extra_env(tmp_path, reserved):
    repo = ResolvedRepo(name="api", prefix="api", path=tmp_path,
                        pipeline="fabriek/pipeline.yaml")
    with pytest.raises(RepoFanoutUsageError) as exc:
        build_child_env(repo, fanout_id="id", token="tok",
                        extra_env={reserved: "x"})
    assert reserved in str(exc.value)


def test_execute_repos_passes_extra_env(tmp_path, monkeypatch):
    repo = ResolvedRepo(name="api", prefix="api", path=tmp_path,
                        pipeline="fabriek/pipeline.yaml")
    var = "FABRIEK_FANOUT_TEST_DOC_ROOT"
    script = (
        "import json, os\n"
        "tok = os.environ['FABRIEK_FANOUT_PARENT_TOKEN']\n"
        "value = os.environ.get(" + repr(var) + ", '<missing>')\n"
        "print('FABRIEK_FANOUT_ENTRY:' + tok + ':' + json.dumps("
        "{'slug': value, 'label': value, 'branch': 'b', 'worktree': 'w', "
        "'viz_url': '', 'outcome': 'PASSED', 'started_at': 's', "
        "'finished_at': 'f'}), flush=True)\n"
        "print('FABRIEK_FANOUT_REPO_OUTCOME:' + tok + ':SUCCESS', "
        "flush=True)\n")
    monkeypatch.setattr(
        repo_fanout, "build_child_argv",
        lambda *args, **kwargs: [sys.executable, "-c", script])
    runs, code, procs, interrupted = execute_repos(
        [repo], base_ref="HEAD", worktree_root=None, shared_flags=(),
        fanout_id="fid", extra_env={var: "/tmp/story-a"})
    try:
        assert code == 0
        assert runs[0].entries[0].label == "/tmp/story-a"
    finally:
        repo_fanout._terminate(procs)


def test_local_launcher_forwards_extra_env(monkeypatch):
    captured = {}

    def spy(repos, **kwargs):
        captured.update(kwargs)
        return [], 0, [], False

    monkeypatch.setattr(repo_fanout, "execute_repos", spy)
    launcher = repo_fanout.LocalFanoutLauncher()
    launcher.run([], base_ref="HEAD", worktree_root=None, shared_flags=(),
                 fanout_id="fid", extra_env={"X": "y"})
    assert captured["extra_env"] == {"X": "y"}

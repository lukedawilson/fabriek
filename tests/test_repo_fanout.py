"""Cross-repo fanout parent: manifest validation, child invocation, the
repo-to-parent machine protocol, flat presentation, and dry-run behavior.

Real temporary git repositories are used for path and prefix validation; the
child process boundary is scripted only where a real nested engine run would
require a pipeline execution.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from fabriek.engine import repo_fanout
from fabriek.engine.repo_fanout import (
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
    _parse_repo_outcome,
)
from fabriek.engine.fanout import (
    ENTRY_PREFIX, PARENT_TOKEN_ENV, REPO_OUTCOME_PREFIX, RUNS_ENV, TOKEN_ENV,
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
        assert argv[:3] == [sys.executable, "-m", "fabriek"]
        assert argv[3] == "fabriek/pipeline.yaml"
        assert argv[4:8] == ["--base-ref", "HEAD",
                             "--worktree-prefix", "api"]
        assert argv[8:10] == ["--worktree-root", str(tmp_path / "wt")]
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

    def test_fanout_id_shape(self):
        value = new_fanout_id(pid=4210)
        assert value.endswith("-4210")
        assert "T" in value and "Z-" in value


class TestProtocol:
    def test_entry_line_parsed(self):
        payload = {"slug": "unit-7", "label": "unit unit-7",
                   "branch": "loop/fanout/unit-7", "worktree": "../wt",
                   "viz_url": "http://x", "outcome": PASSED,
                   "started_at": "a", "finished_at": "b"}
        parsed = _parse_entry_line(ENTRY_PREFIX + json.dumps(payload))
        assert parsed == payload
        assert _parse_entry_line("human table row") is None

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


class TestHistoryServerLifecycle:
    def _args(self, **overrides):
        values = {"no_viz": False, "dry_run": False, "viz_port": 0}
        values.update(overrides)
        return type("Args", (), values)()

    def test_live_mode_starts_a_history_server(self):
        from fabriek.engine.repo_fanout import _start_history
        httpd, thread = _start_history(self._args())
        try:
            assert httpd.server_address[1] > 0
        finally:
            httpd.shutdown()
            thread.join(timeout=5)

    def test_no_viz_starts_no_server(self):
        from fabriek.engine.repo_fanout import _start_history
        assert _start_history(self._args(no_viz=True)) is None

    def test_dry_run_starts_no_server(self):
        from fabriek.engine.repo_fanout import _start_history
        assert _start_history(self._args(dry_run=True)) is None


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
            "print('FABRIEK_FANOUT_ENTRY:' + json.dumps(entry), flush=True)\n"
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

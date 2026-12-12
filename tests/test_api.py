"""Public programmatic API: fanout handle lifecycle, page reuse, and the
progress board primitive.

Real temporary git repositories stand in for sibling repos; the child process
boundary is scripted only where a real nested engine run would require a
pipeline execution (the same seam ``tests/test_repo_fanout.py`` uses).
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import pytest

from fabriek import api
from fabriek.api import (
    FanoutResult,
    FanoutRow,
    FanoutUsageError,
    ManifestFanoutOptions,
    ManifestFanoutRun,
    ProgressBoard,
)
from fabriek.engine import repo_fanout
from fabriek.engine.fanout_progress import FanoutProgress, ProgressRepo


def _git(repo, *args):
    result = subprocess.run(
        ["git", "-c", "user.email=test@example.com",
         "-c", "user.name=Api Test", *args],
        cwd=repo, capture_output=True, text=True)
    if result.returncode != 0:
        raise AssertionError(result.stderr)
    return result


def _repo(root: Path, name: str, pipeline: str = "name: x\n") -> Path:
    path = root / name
    path.mkdir()
    _git(path, "init", "-q")
    (path / "fabriek").mkdir()
    (path / "fabriek" / "pipeline.yaml").write_text(pipeline)
    _git(path, "add", "-A")
    _git(path, "commit", "-q", "-m", "init")
    return path


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    _repo(root, "api")
    return root


def _manifest(root: Path, names=("api",)) -> Path:
    body = "repos:\n" + "".join(
        f"  {name}:\n    path: {name}\n" for name in names)
    path = root / "fanout.yaml"
    path.write_text(body)
    return path


def _script(*, state: str = "PASSED", repo_outcome: str = "SUCCESS",
            sleep: float = 0.0) -> str:
    lines = [
        "import json, os, time",
        "tok = os.environ['FABRIEK_FANOUT_PARENT_TOKEN']",
        "print('FABRIEK_FANOUT_PLANNED:' + tok + ':' + json.dumps("
        "{'slug': 'a', 'label': 'a', 'branch': 'b'}), flush=True)",
        "entry = {'slug': 'a', 'label': 'a', 'branch': 'b', "
        "'worktree': 'w', 'viz_url': 'http://127.0.0.1:9', "
        f"'outcome': '{state}', 'started_at': 's', 'finished_at': 'f'}}",
        "print('FABRIEK_FANOUT_ENTRY:' + tok + ':' + json.dumps(entry), "
        "flush=True)",
        f"print('FABRIEK_FANOUT_REPO_OUTCOME:' + tok + ':{repo_outcome}', "
        "flush=True)",
    ]
    if sleep:
        lines.append(f"time.sleep({sleep})")
    return "\n".join(lines) + "\n"


@pytest.fixture
def child(monkeypatch):
    def _install(script: str) -> None:
        monkeypatch.setattr(
            repo_fanout, "build_child_argv",
            lambda *args, **kwargs: [sys.executable, "-c", script])
    return _install


def _wait_until(predicate, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError("condition not met within the bound")


def _fetch(url: str) -> tuple[int, str]:
    with urllib.request.urlopen(url, timeout=5) as response:
        return response.status, response.read().decode("utf-8")


def _assert_port_closed(port: int) -> None:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            sock = socket.create_connection(("127.0.0.1", port), timeout=0.2)
        except OSError:
            return
        sock.close()
        time.sleep(0.05)
    raise AssertionError(f"port {port} is still open")


def _options(manifest, **overrides) -> ManifestFanoutOptions:
    values = dict(manifest=manifest, viz_port=0, start_page=True,
                  open_browser=False, keep_alive=False)
    values.update(overrides)
    return ManifestFanoutOptions(**values)


# -- public surface ------------------------------------------------------

def test_fanout_usage_error_aliases_engine_error_and_defaults_to_two():
    assert FanoutUsageError is repo_fanout.RepoFanoutUsageError
    error = FanoutUsageError("boom")
    assert error.exit_code == 2
    assert FanoutUsageError("env", exit_code=1).exit_code == 1


def test_options_are_frozen_with_documented_defaults():
    options = ManifestFanoutOptions(manifest="x.yaml")
    assert options.base_ref == "HEAD"
    assert options.worktree_root is None
    assert options.env_file is None
    assert options.backend is None
    assert options.max_attempts is None
    assert options.viz_port == 8321
    assert options.start_page is True
    assert options.open_browser is False
    assert options.keep_alive is False
    assert options.fanout_id is None
    assert options.home_url is None
    with pytest.raises(Exception):
        options.base_ref = "main"  # type: ignore[misc]


def test_result_and_row_types_are_exported():
    row: FanoutRow = {"repo": "a", "source": "b", "branch": "",
                      "state": "PASSED", "age": "<1m", "viz": "-"}
    assert set(row) == {"repo", "source", "branch", "state", "age", "viz"}
    result = FanoutResult(
        rows=[row], repo_outcomes={"a": "SUCCESS"}, exit_code=0,
        interrupted=False, fanout_id="f", viz_url=None,
        analytics_url=None, summary="", snapshot={})
    assert result.exit_code == 0


def test_missing_manifest_raises_usage_error_exit_two(tmp_path):
    run = ManifestFanoutRun(_options(tmp_path / "missing.yaml"))
    with pytest.raises(FanoutUsageError) as exc:
        run.start()
    assert exc.value.exit_code == 2
    assert run.started is False
    run.close()


def test_unreadable_env_file_raises_usage_error_exit_one(workspace):
    env_file = workspace / "api" / "secret.env"
    env_file.write_text("X=1\n")
    run = ManifestFanoutRun(_options(_manifest(workspace), env_file=env_file))
    with pytest.raises(FanoutUsageError) as exc:
        run.start()
    assert exc.value.exit_code == 1
    assert run.started is False
    run.close()


def test_start_after_close_raises_before_setup(workspace):
    run = ManifestFanoutRun(_options(_manifest(workspace)))
    run.close()
    with pytest.raises(RuntimeError):
        run.start()
    assert run.closed is True
    assert run.viz_url is None


# -- run lifecycle -------------------------------------------------------

def test_start_wait_returns_rows_page_url_and_snapshot(workspace, child):
    child(_script())
    run = ManifestFanoutRun(_options(_manifest(workspace)))
    run.start()
    assert run.viz_url is not None
    data_url = run.viz_url + "/data"
    _wait_until(lambda: _has_row(data_url, "a"))
    result = run.wait()
    assert isinstance(result, FanoutResult)
    assert result.exit_code == 0
    assert result.interrupted is False
    assert [row["source"] for row in result.rows] == ["a"]
    assert result.rows[0]["viz"] == "http://127.0.0.1:9"
    assert result.repo_outcomes == {"api": "SUCCESS"}
    assert result.snapshot["state"] == "finished"
    assert result.viz_url == run.viz_url
    assert "Exit 0." in result.summary


def _has_row(data_url: str, source: str) -> bool:
    try:
        _status, body = _fetch(data_url)
    except OSError:
        return False
    return any(row["source"] == source for row in json.loads(body)["rows"])


def test_cancel_before_start_returns_interrupted_without_spawning(
        workspace, child):
    child(_script(sleep=30))
    run = ManifestFanoutRun(_options(_manifest(workspace)))
    run.cancel("prestart")
    run.start()
    result = run.wait(timeout=10)
    assert result.interrupted is True
    assert result.exit_code == 1
    assert result.snapshot["interrupted"] is True
    assert run._launcher.procs == []


def test_cancel_during_run_terminates_child(workspace, child):
    child(_script(sleep=30))
    run = ManifestFanoutRun(_options(_manifest(workspace)))
    run.start()
    _wait_until(lambda: bool(run._launcher.procs))
    procs = list(run._launcher.procs)
    run.cancel("stop")
    result = run.wait(timeout=10)
    assert result.interrupted is True
    assert result.exit_code == 1
    for proc in procs:
        assert proc.poll() is not None


def test_cancel_after_normal_wait_is_a_noop(workspace, child):
    child(_script())
    run = ManifestFanoutRun(_options(_manifest(workspace)))
    run.start()
    result = run.wait()
    run.cancel("late")
    assert run.result is result
    assert result.exit_code == 0
    assert result.interrupted is False


def test_cancel_during_start_setup_is_not_dropped(workspace, child,
                                                 monkeypatch):
    child(_script(sleep=30))
    real_start_history = repo_fanout.start_history
    entered = threading.Event()
    release = threading.Event()

    def slow_start_history(port, *, fanout=None, home_url=None):
        entered.set()
        release.wait(timeout=5)
        return real_start_history(port, fanout=fanout, home_url=home_url)

    monkeypatch.setattr(repo_fanout, "start_history", slow_start_history)
    run = ManifestFanoutRun(_options(_manifest(workspace)))
    failure = {}

    def run_start():
        try:
            run.start()
        except BaseException as exc:  # noqa: BLE001 - captured for assertion
            failure["exc"] = exc

    starter = threading.Thread(target=run_start)
    starter.start()
    assert entered.wait(timeout=5)
    canceller = threading.Thread(target=run.cancel, args=("SIGTERM",))
    canceller.start()
    try:
        _wait_until(lambda: run._cancel_event.is_set())
    finally:
        release.set()
    starter.join(timeout=5)
    canceller.join(timeout=5)
    try:
        assert not starter.is_alive()
        assert not canceller.is_alive()
        assert "exc" not in failure
        result = run.wait(timeout=10)
        assert result.interrupted is True
        assert result.exit_code == 1
        assert run._launcher.procs == []
    finally:
        run.close()


def test_hung_worker_close_raises_after_shutting_page_and_children(
        workspace, monkeypatch):
    monkeypatch.setattr(repo_fanout, "PARENT_SIGTERM_GRACE_SECONDS", 0.1)
    release = threading.Event()
    spawned = []

    def hung_execute(repos, *, procs_out=None, cancel_event=None, **kwargs):
        proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"])
        procs_out.append(proc)
        spawned.append(proc)
        release.wait(timeout=10)
        return [], 0, list(procs_out), False

    monkeypatch.setattr(repo_fanout, "execute_repos", hung_execute)
    run = ManifestFanoutRun(_options(_manifest(workspace), keep_alive=True))
    run.start()
    port = int(run.viz_url.rsplit(":", 1)[1].split("/")[0])
    try:
        with pytest.raises(RuntimeError, match="still running"):
            run.close()
        assert spawned
        for proc in spawned:
            assert proc.poll() is not None
        _assert_port_closed(port)
        assert run.closed is True
    finally:
        release.set()
        for proc in spawned:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
    _wait_until(lambda: run._worker is not None
                and not run._worker.is_alive())


def test_concurrent_wait_and_close_leave_no_child_or_page(workspace, child):
    child(_script(sleep=30))
    run = ManifestFanoutRun(_options(_manifest(workspace), keep_alive=True))
    run.start()
    _wait_until(lambda: bool(run._launcher.procs))
    procs = list(run._launcher.procs)
    port = int(run.viz_url.rsplit(":", 1)[1].split("/")[0])
    outcome = {}

    def waiter():
        try:
            outcome["result"] = run.wait(timeout=10)
        except BaseException as exc:  # noqa: BLE001 - captured for assertion
            outcome["exc"] = exc

    thread = threading.Thread(target=waiter)
    thread.start()
    run.close()
    thread.join(timeout=10)
    assert not thread.is_alive()
    assert "result" in outcome or isinstance(outcome.get("exc"), RuntimeError)
    for proc in procs:
        assert proc.poll() is not None
    _assert_port_closed(port)


class _InterruptingCloseWorker:
    def __init__(self):
        self.alive = True
        self.joins = 0

    def is_alive(self):
        return self.alive

    def join(self, timeout=None):
        self.joins += 1
        if self.joins == 1:
            raise KeyboardInterrupt
        self.alive = False


class _RecordingLauncher:
    def __init__(self):
        self.cancels = 0

    def cancel(self, reason):
        self.cancels += 1


class _RecordingServer:
    def __init__(self):
        self.shutdowns = 0
        self.closes = 0

    def shutdown(self):
        self.shutdowns += 1

    def server_close(self):
        self.closes += 1


class _BlockingLauncher:
    def __init__(self):
        self.cancels = 0
        self.started = threading.Event()
        self.release = threading.Event()

    def cancel(self, reason):
        self.cancels += 1
        if self.cancels == 1:
            self.started.set()
            self.release.wait(timeout=5)


def test_close_interrupted_during_join_cleans_up_and_can_retry():
    run = ManifestFanoutRun(ManifestFanoutOptions(manifest="x.yaml"))
    worker = _InterruptingCloseWorker()
    launcher = _RecordingLauncher()
    server = _RecordingServer()
    run._worker = worker
    run._launcher = launcher
    run._history = (server, None)

    with pytest.raises(KeyboardInterrupt):
        run.close()

    assert run.closed is False
    assert launcher.cancels == 1
    assert server.shutdowns == 1
    assert server.closes == 1

    run.close()

    assert run.closed is True
    assert launcher.cancels == 2
    assert server.shutdowns == 2
    assert server.closes == 2


def test_concurrent_close_tears_down_once():
    run = ManifestFanoutRun(ManifestFanoutOptions(manifest="x.yaml"))
    launcher = _BlockingLauncher()
    run._launcher = launcher
    first = threading.Thread(target=run.close)
    second = threading.Thread(target=run.close)

    first.start()
    assert launcher.started.wait(timeout=5)
    second.start()
    launcher.release.set()
    first.join(timeout=5)
    second.join(timeout=5)

    assert not first.is_alive()
    assert not second.is_alive()
    assert launcher.cancels == 1
    assert run.closed is True


def test_keep_alive_false_reaps_children_and_releases_port(workspace, child):
    child(_script(sleep=30))
    run = ManifestFanoutRun(_options(_manifest(workspace)))
    run.start()
    _wait_until(lambda: bool(run._launcher.procs))
    procs = list(run._launcher.procs)
    port = int(run.viz_url.rsplit(":", 1)[1].split("/")[0])
    result = run.wait(timeout=10)
    assert result.exit_code == 0
    for proc in procs:
        assert proc.poll() is not None
    _assert_port_closed(port)
    assert run.closed is True


def test_keep_alive_true_keeps_page_and_children_until_close(workspace, child):
    child(_script(sleep=30))
    run = ManifestFanoutRun(_options(_manifest(workspace), keep_alive=True))
    run.start()
    _wait_until(lambda: bool(run._launcher.procs))
    procs = list(run._launcher.procs)
    port = int(run.viz_url.rsplit(":", 1)[1].split("/")[0])
    result = run.wait(timeout=10)
    assert result.exit_code == 0
    for proc in procs:
        assert proc.poll() is None
    assert _fetch(run.viz_url)[0] == 200
    run.close()
    for proc in procs:
        assert proc.poll() is not None
    _assert_port_closed(port)
    run.close()


def test_mixed_pipeline_backend_defaults_rejected_through_start(workspace):
    (workspace / "api" / "fabriek" / "pipeline.yaml").write_text(
        "name: x\nbackend: local\n")
    _git(workspace / "api", "commit", "-qam", "backend")
    _repo(workspace, "web", pipeline="name: x\nbackend: other\n")
    run = ManifestFanoutRun(
        _options(_manifest(workspace, ("api", "web"))))
    with pytest.raises(FanoutUsageError) as exc:
        run.start()
    assert exc.value.exit_code == 2
    assert run.started is False
    run.close()


def test_later_env_file_does_not_replace_process_values(workspace, child,
                                                        monkeypatch):
    child(_script())
    var = "FABRIEK_API_ENV_PROBE"
    monkeypatch.delenv(var, raising=False)
    first = workspace / "first.env"
    first.write_text(f"{var}=one\n")
    second = workspace / "second.env"
    second.write_text(f"{var}=two\n")
    run1 = ManifestFanoutRun(
        _options(_manifest(workspace), env_file=first, start_page=False))
    run1.start()
    run1.wait()
    assert os.environ[var] == "one"
    run2 = ManifestFanoutRun(
        _options(_manifest(workspace), env_file=second, start_page=False))
    run2.start()
    run2.wait()
    assert os.environ[var] == "one"


def test_start_page_false_has_no_page_and_no_on_ready(workspace, child):
    child(_script())
    seen = []
    run = ManifestFanoutRun(
        _options(_manifest(workspace), start_page=False))
    run.start(on_ready=lambda *urls: seen.append(urls))
    result = run.wait()
    assert run.viz_url is None
    assert run.analytics_url is None
    assert seen == []
    assert result.viz_url is None


@pytest.mark.parametrize("open_browser", [True, None])
def test_start_page_false_ignores_open_browser(workspace, child, monkeypatch,
                                               open_browser):
    child(_script())
    opened = []
    monkeypatch.setattr(repo_fanout, "_start_fanout_browser", opened.append)
    captured = {}
    real_execute = repo_fanout.execute_repos

    def spy(*args, **kwargs):
        captured["auto_open"] = kwargs.get("auto_open")
        return real_execute(*args, **kwargs)

    monkeypatch.setattr(repo_fanout, "execute_repos", spy)
    run = ManifestFanoutRun(
        _options(_manifest(workspace), start_page=False,
                 open_browser=open_browser))
    seen = []
    run.start(on_ready=lambda *urls: seen.append(urls))
    result = run.wait()
    assert opened == []
    assert captured["auto_open"] is False
    assert seen == []
    assert result.viz_url is None


def test_open_browser_false_serves_but_opens_nothing(workspace, child,
                                                     monkeypatch):
    child(_script())
    opened = []
    monkeypatch.setattr(repo_fanout, "_start_fanout_browser", opened.append)
    run = ManifestFanoutRun(_options(_manifest(workspace)))
    run.start()
    assert run.viz_url is not None
    run.wait()
    assert opened == []


def test_open_browser_true_opens_the_phase_page(workspace, child, monkeypatch):
    child(_script())
    opened = []
    monkeypatch.setattr(repo_fanout, "_start_fanout_browser", opened.append)
    run = ManifestFanoutRun(_options(_manifest(workspace), open_browser=True))
    run.start()
    run.wait()
    assert opened == [run.viz_url]


def test_open_browser_none_opens_child_for_single_entry(workspace, child,
                                                        monkeypatch):
    child(_script())
    opened = []
    monkeypatch.setattr(repo_fanout, "_start_fanout_browser", opened.append)
    captured = {}
    real_execute = repo_fanout.execute_repos

    def spy(*args, **kwargs):
        captured["auto_open"] = kwargs.get("auto_open")
        captured["landing_url"] = kwargs.get("landing_url")
        return real_execute(*args, **kwargs)

    monkeypatch.setattr(repo_fanout, "execute_repos", spy)
    run = ManifestFanoutRun(_options(_manifest(workspace), open_browser=None))
    run.start()
    run.wait()
    assert opened == []
    assert captured["auto_open"] is True
    assert captured["landing_url"] == run.viz_url


def test_open_browser_none_opens_phase_for_multiple_entries(workspace, child,
                                                            monkeypatch):
    _repo(workspace, "web")
    child(_script())
    opened = []
    monkeypatch.setattr(repo_fanout, "_start_fanout_browser", opened.append)
    captured = {}
    real_execute = repo_fanout.execute_repos

    def spy(*args, **kwargs):
        captured["auto_open"] = kwargs.get("auto_open")
        return real_execute(*args, **kwargs)

    monkeypatch.setattr(repo_fanout, "execute_repos", spy)
    run = ManifestFanoutRun(
        _options(_manifest(workspace, ("api", "web")), open_browser=None))
    run.start()
    run.wait()
    assert opened == [run.viz_url]
    assert captured["auto_open"] is False


def test_second_start_raises_and_double_wait_is_safe(workspace, child):
    child(_script())
    run = ManifestFanoutRun(_options(_manifest(workspace)))
    run.start()
    with pytest.raises(RuntimeError):
        run.start()
    first = run.wait()
    second = run.wait()
    assert second is first


def test_wait_before_start_raises(tmp_path):
    run = ManifestFanoutRun(_options(tmp_path / "x.yaml"))
    with pytest.raises(RuntimeError):
        run.wait()
    run.close()


def test_wait_after_close_before_start_raises(tmp_path):
    run = ManifestFanoutRun(_options(tmp_path / "x.yaml"))
    run.close()
    with pytest.raises(RuntimeError):
        run.wait()


def test_worker_error_closes_page_and_children_then_reraises(
        workspace, monkeypatch):
    spawned = []

    def fake_execute(repos, *, procs_out=None, **kwargs):
        proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)"])
        procs_out.append(proc)
        spawned.append(proc)
        raise RuntimeError("boom")

    monkeypatch.setattr(repo_fanout, "execute_repos", fake_execute)
    run = ManifestFanoutRun(_options(_manifest(workspace), keep_alive=True))
    run.start()
    port = int(run.viz_url.rsplit(":", 1)[1].split("/")[0])
    try:
        with pytest.raises(RuntimeError, match="boom"):
            run.wait(timeout=10)
        assert run.closed is True
        assert spawned
        for proc in spawned:
            assert proc.poll() is not None
        _assert_port_closed(port)
    finally:
        for proc in spawned:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)


def test_wait_timeout_does_not_close_or_return_partial(workspace, child):
    child(_script(sleep=30))
    run = ManifestFanoutRun(_options(_manifest(workspace), keep_alive=True))
    run.start()
    with pytest.raises(TimeoutError):
        run.wait(timeout=0.05)
    assert run.closed is False
    assert run.result is None
    assert run.viz_url is not None
    run.cancel("done")
    run.wait(timeout=10)
    run.close()


def test_keyboard_interrupt_during_wait_returns_interrupted_result():
    class _FakeWorker:
        def __init__(self):
            self._raised = False

        def join(self, timeout=None):
            if not self._raised:
                self._raised = True
                raise KeyboardInterrupt
            return None

        def is_alive(self):
            return False

    run = ManifestFanoutRun(
        ManifestFanoutOptions(manifest="x.yaml", keep_alive=True))
    run._started = True
    run._worker = _FakeWorker()
    run._runs = []
    run._exit_code = 0
    run._progress = FanoutProgress("fid", [ProgressRepo("api")])
    result = run.wait()
    assert result.interrupted is True
    assert result.exit_code == 1
    assert "Exit 1." in result.summary
    run.close()


class _FinishedWorker:
    def join(self, timeout=None):
        return None

    def is_alive(self):
        return False


class _RecordingProgress:
    def __init__(self):
        self.finishes = []

    def finish(self, exit_code=0, interrupted=False):
        self.finishes.append((exit_code, interrupted))

    def snapshot(self):
        return {}


def test_wait_does_not_overwrite_worker_completion_timestamp():
    run = ManifestFanoutRun(
        ManifestFanoutOptions(manifest="x.yaml", keep_alive=True))
    run._started = True
    run._worker = _FinishedWorker()
    run._runs = []
    run._exit_code = 0
    progress = _RecordingProgress()
    progress.finish(0, False)
    run._progress = progress

    run.wait()

    assert progress.finishes == [(0, False)]


def test_wait_finishes_progress_for_keyboard_interrupt_override():
    class _InterruptWorker:
        def __init__(self):
            self.raised = False

        def join(self, timeout=None):
            if not self.raised:
                self.raised = True
                raise KeyboardInterrupt

        def is_alive(self):
            return False

    run = ManifestFanoutRun(
        ManifestFanoutOptions(manifest="x.yaml", keep_alive=True))
    run._started = True
    run._worker = _InterruptWorker()
    run._runs = []
    run._exit_code = 0
    progress = _RecordingProgress()
    run._progress = progress

    result = run.wait()

    assert result.interrupted is True
    assert progress.finishes == [(1, True)]


def test_repo_outcomes_reports_failure_with_all_rows_passed(workspace, child):
    child(_script(state="PASSED", repo_outcome="FAILURE"))
    run = ManifestFanoutRun(_options(_manifest(workspace)))
    run.start()
    result = run.wait()
    assert result.repo_outcomes == {"api": "FAILURE"}
    assert [row["state"] for row in result.rows] == ["PASSED"]
    assert result.exit_code == 1


def test_worktree_root_is_expanded_and_resolved(workspace, child, tmp_path,
                                                monkeypatch):
    child(_script())
    monkeypatch.setenv("HOME", str(tmp_path))
    captured = {}

    real_build = repo_fanout.build_child_argv

    def spy(repo, *, base_ref, worktree_root, shared_flags):
        captured["worktree_root"] = worktree_root
        return real_build(repo, base_ref=base_ref,
                          worktree_root=worktree_root,
                          shared_flags=shared_flags)

    monkeypatch.setattr(repo_fanout, "build_child_argv", spy)
    run = ManifestFanoutRun(
        _options(_manifest(workspace), worktree_root="~/wt"))
    run.start()
    run.wait()
    assert captured["worktree_root"] == (tmp_path / "wt").resolve()


def test_resolved_backend_reaches_plan_and_child_flags(workspace, monkeypatch):
    (workspace / "api" / "fabriek" / "pipeline.yaml").write_text(
        "name: x\nbackend: local\n")
    _git(workspace / "api", "commit", "-qam", "backend")
    captured = {}
    original_plan = repo_fanout.Fanout.plan

    def fake_plan(cls, entries, **kwargs):
        captured["backend_name"] = kwargs.get("backend_name")
        return original_plan(entries, **kwargs)

    monkeypatch.setattr(repo_fanout.Fanout, "plan", classmethod(fake_plan))
    run = ManifestFanoutRun(_options(_manifest(workspace)))
    assert run.start() is run
    run.wait(timeout=10)
    assert captured["backend_name"] == "local"
    assert "--backend" in run._shared_flags
    assert run._shared_flags[
        list(run._shared_flags).index("--backend") + 1] == "local"


# -- progress board ------------------------------------------------------

def test_progress_board_serves_rows_and_lifecycle():
    board = ProgressBoard(repos=["alpha", "beta"], fanout_id="board-1",
                          title="Delivery", port=0)
    port = int(board.url.rsplit(":", 1)[1].split("/")[0])
    try:
        assert board.fanout_id == "board-1"
        assert board._progress._aggregate.backend_name == "meta"
        snapshot = board.snapshot
        assert [row["source"] for row in snapshot["rows"]] == [
            "(resolving)", "(resolving)"]
        assert _fetch(board.url + "/data")[0] == 200
        board.entry_planned("alpha", "phase-1", label="first")
        row = board.snapshot["rows"][0]
        assert row["source"] == "phase-1"
        assert row["label"] == "first"
        assert row["state"] == "pending"
        board.entry_started("alpha", "phase-1", viz_url="http://127.0.0.1:9")
        row = board.snapshot["rows"][0]
        assert row["source"] == "phase-1"
        assert row["state"] == "running"
        assert row["live"] == "http://127.0.0.1:9"
        board.entry_step("alpha", "phase-1", "test")
        assert board.snapshot["rows"][0]["step"] == "test"
        board.entry_final("alpha", "phase-1", state="passed")
        board.repo_outcome("alpha", "success")
        board.finish()
        _status, body = _fetch(board.url + "/data")
        assert json.loads(body)["state"] == "finished"
    finally:
        board.close()
    _assert_port_closed(port)
    board.close()


class _InterruptingServer:
    def __init__(self):
        self.shutdowns = 0
        self.closes = 0
        self.interrupt = True

    def shutdown(self):
        self.shutdowns += 1
        if self.interrupt:
            self.interrupt = False
            raise KeyboardInterrupt

    def server_close(self):
        self.closes += 1


def test_progress_board_close_retries_after_interrupted_shutdown():
    board = object.__new__(ProgressBoard)
    board._closed = False
    server = _InterruptingServer()
    board._history = (server, None)

    with pytest.raises(KeyboardInterrupt):
        board.close()

    assert server.shutdowns == 1
    assert server.closes == 1
    assert board._closed is False

    board.close()

    assert server.shutdowns == 2
    assert server.closes == 2
    assert board._closed is True


def test_progress_board_guards():
    board = ProgressBoard(repos=["alpha"], port=0)
    try:
        with pytest.raises(ValueError):
            board.entry_planned("ghost", "s")
        assert board.entry_started("alpha", "unplanned") is False
        assert board.entry_step("alpha", "unplanned", "x") is False
        with pytest.raises(ValueError):
            board.entry_final("alpha", "unplanned", state="passed")
        with pytest.raises(RuntimeError):
            board.repo_outcome("alpha", "success")
        board.entry_planned("alpha", "s")
        with pytest.raises(ValueError):
            board.entry_final("alpha", "s", state="weird")
        with pytest.raises(ValueError):
            board.repo_outcome("alpha", "maybe")
    finally:
        board.close()


def test_progress_board_normalizes_case_and_closes_group_with_two_rows():
    board = ProgressBoard(repos=["alpha"], port=0)
    try:
        board.entry_planned("alpha", "one")
        board.entry_planned("alpha", "two")
        board.entry_final("alpha", "one", state="PASSED")
        board.entry_final("alpha", "two", state="passed")
        board.repo_outcome("alpha", "SUCCESS")
        rows = board.snapshot["rows"]
        assert [row["state"] for row in rows] == ["passed", "passed"]
    finally:
        board.close()


def test_progress_board_clear_link_and_replan_resets_a_row():
    board = ProgressBoard(repos=["alpha"], port=0)
    try:
        board.entry_planned("alpha", "s")
        board.entry_started("alpha", "s", viz_url="http://127.0.0.1:9")
        board.entry_final("alpha", "s", state="passed",
                          viz_url="http://127.0.0.1:9")
        assert board.clear_link("alpha", "s") is True
        assert board.snapshot["rows"][0]["live"] == ""
        board.entry_planned("alpha", "s")
        row = board.snapshot["rows"][0]
        assert row["state"] == "pending"
        assert row["live"] == ""
        assert board.clear_link("alpha", "ghost") is False
    finally:
        board.close()


def test_progress_board_snapshot_metadata_roundtrip():
    board = ProgressBoard(
        repos=["alpha"], port=0, title="Meta",
        labels={"repos": "Stories"}, show_analytics=False,
        hint="", live_label="phase")
    try:
        snapshot = board.snapshot
        assert snapshot["title"] == "Meta"
        assert snapshot["labels"] == {"repos": "Stories"}
        assert snapshot["hint"] == ""
        assert snapshot["show_analytics"] is False
        assert snapshot["live_label"] == "phase"
    finally:
        board.close()


def test_progress_board_default_snapshot_has_no_title_or_labels():
    board = ProgressBoard(repos=["alpha"], port=0)
    try:
        snapshot = board.snapshot
        assert "title" not in snapshot
        assert "labels" not in snapshot
        assert snapshot["hint"] == ""
        assert snapshot["live_label"] == "phase"
        assert snapshot["show_analytics"] is True
    finally:
        board.close()


def test_progress_board_can_add_repo_groups_after_construction():
    board = ProgressBoard(
        repos=["alpha"], show_placeholders=False, port=0)
    try:
        assert board.snapshot["rows"] == []
        board.add_repo("beta")
        assert board.snapshot["rows"] == []
        board.entry_planned("beta", "story", label="Story title")
        row = board.snapshot["rows"][0]
        assert row["repo"] == "beta"
        assert row["source"] == "story"
        assert row["label"] == "Story title"
        assert row["state"] == "pending"
        with pytest.raises(ValueError):
            board.add_repo("beta")
        with pytest.raises(ValueError):
            board.add_repo("")
    finally:
        board.close()


def test_progress_board_home_url_replaces_header():
    board = ProgressBoard(
        repos=["alpha"], port=0,
        home_url="https://meta.example/board")
    try:
        _status, body = _fetch(board.url)
        assert '<cds-header-name href="https://meta.example/board">' in body
    finally:
        board.close()
    default = ProgressBoard(repos=["alpha"], port=0)
    try:
        _status, body = _fetch(default.url)
        assert '<cds-header-name href="/">' in body
    finally:
        default.close()


def test_fanout_progress_default_snapshot_has_no_optional_metadata():
    progress = FanoutProgress("fid", [ProgressRepo("alpha")])
    snapshot = progress.snapshot()
    assert "title" not in snapshot
    assert "labels" not in snapshot
    assert "hint" not in snapshot
    assert "live_label" not in snapshot
    assert snapshot["show_analytics"] is True


def test_phase_url_can_be_placed_in_a_board_row(workspace, child):
    child(_script())
    run = ManifestFanoutRun(_options(_manifest(workspace), keep_alive=True))
    board = ProgressBoard(repos=["alpha"], port=0)
    try:
        run.start()
        board.entry_planned("alpha", "phase")
        board.entry_started("alpha", "phase", viz_url=run.viz_url)
        assert board.snapshot["rows"][0]["live"] == run.viz_url
        run.wait()
    finally:
        board.close()
        run.close()


def test_two_handles_and_two_boards_have_distinct_ids(tmp_path):
    first = ManifestFanoutRun(_options(tmp_path / "a.yaml"))
    second = ManifestFanoutRun(_options(tmp_path / "a.yaml"))
    assert first.fanout_id != second.fanout_id
    board_a = ProgressBoard(repos=["a"], port=0)
    board_b = ProgressBoard(repos=["a"], port=0)
    try:
        assert board_a.fanout_id != board_b.fanout_id
        assert board_a.url != board_b.url
    finally:
        board_a.close()
        board_b.close()


# -- on_ready re-entrancy -----------------------------------------------

def test_on_ready_may_close_and_start_then_raises(workspace, child):
    child(_script())
    run = ManifestFanoutRun(_options(_manifest(workspace)))

    def on_ready(viz_url, analytics_url):
        run.close()

    with pytest.raises(RuntimeError):
        run.start(on_ready=on_ready)
    assert run.closed is True
    assert run._worker is None


def test_on_ready_error_closes_page_then_raises(workspace, child):
    child(_script())
    run = ManifestFanoutRun(_options(_manifest(workspace)))

    def on_ready(viz_url, analytics_url):
        raise ValueError("callback failed")

    with pytest.raises(ValueError, match="callback failed"):
        run.start(on_ready=on_ready)
    assert run.closed is True
    assert run.viz_url is not None
    port = int(run.viz_url.rsplit(":", 1)[1].split("/")[0])
    _assert_port_closed(port)


def test_on_ready_wait_raises_because_worker_has_not_spawned(workspace,
                                                            child):
    child(_script())
    run = ManifestFanoutRun(_options(_manifest(workspace)))

    def on_ready(viz_url, analytics_url):
        run.wait()

    with pytest.raises(RuntimeError):
        run.start(on_ready=on_ready)
    assert run.closed is True
    assert run._worker is None


def test_close_during_start_setup_leaves_no_worker(workspace, child,
                                                   monkeypatch):
    child(_script())
    real_start_history = repo_fanout.start_history
    entered = threading.Event()

    def slow_start_history(port, *, fanout=None, home_url=None):
        entered.set()
        time.sleep(0.2)
        return real_start_history(port, fanout=fanout, home_url=home_url)

    monkeypatch.setattr(repo_fanout, "start_history", slow_start_history)
    run = ManifestFanoutRun(_options(_manifest(workspace)))
    failure = {}

    def run_start():
        try:
            run.start()
        except BaseException as exc:  # noqa: BLE001 - captured for assertion
            failure["exc"] = exc

    worker = threading.Thread(target=run_start)
    worker.start()
    assert entered.wait(timeout=5)
    run.close()
    worker.join(timeout=5)
    assert not worker.is_alive()
    assert run.closed is True
    assert run._worker is None
    assert isinstance(failure.get("exc"), RuntimeError)


def test_wait_after_close_with_a_finished_worker_raises(workspace, child):
    child(_script())
    run = ManifestFanoutRun(_options(_manifest(workspace), keep_alive=True))
    run.start()
    _wait_until(lambda: run._worker is not None
                and not run._worker.is_alive())
    run.close()
    with pytest.raises(RuntimeError):
        run.wait()


@pytest.mark.parametrize("env", [
    {"A=B": "value"},
    {"A": "value\x00"},
    {"A\x00B": "value"},
])
def test_manifest_fanout_options_reject_unusable_env(env):
    with pytest.raises(ValueError):
        ManifestFanoutOptions(manifest="x.yaml", env=env)


def test_shared_flags_omit_child_env_when_per_run_env_is_set(tmp_path):
    env_file = tmp_path / "shared.env"
    env_file.write_text("PROBE=file-value\n", encoding="utf-8")
    manifest = tmp_path / "fanout.yaml"
    manifest.write_text("repos:\n  api:\n    path: api\n",
                        encoding="utf-8")

    with_override = ManifestFanoutOptions(
        manifest=manifest, env_file=env_file, env={"PROBE": ""})
    flags = repo_fanout._shared_flags_for_options(with_override, "docker")
    assert "--env" not in flags

    without_override = ManifestFanoutOptions(
        manifest=manifest, env_file=env_file)
    flags = repo_fanout._shared_flags_for_options(
        without_override, "docker")
    assert "--env" in flags
    assert str(env_file) in flags


def test_explicit_empty_per_run_env_reaches_a_real_child():
    environment = dict(os.environ)
    environment["FABRIEK_API_EMPTY_PROBE"] = ""
    result = subprocess.run(
        [sys.executable, "-c",
         "import os; print(os.environ.get('FABRIEK_API_EMPTY_PROBE'))"],
        env=environment, capture_output=True, text=True, check=True)
    assert result.stdout == "\n"


def test_options_reject_unsafe_fanout_id():
    with pytest.raises(ValueError):
        ManifestFanoutOptions(manifest="x", fanout_id="phase/1")


@pytest.mark.parametrize("home_url", ["", "   ", "https://x\nnext",
                                      "https://x\rnext"])
def test_options_reject_unsafe_home_url(home_url):
    with pytest.raises(ValueError):
        ManifestFanoutOptions(manifest="x", home_url=home_url)


def test_options_store_home_url():
    options = ManifestFanoutOptions(
        manifest="x", home_url="https://meta.example/board")
    assert options.home_url == "https://meta.example/board"


def test_progress_board_rejects_empty_and_duplicate_repos():
    with pytest.raises(ValueError):
        ProgressBoard(repos=[])
    with pytest.raises(ValueError):
        ProgressBoard(repos=["alpha", "alpha"])


def test_progress_board_rejects_unsafe_fanout_id():
    with pytest.raises(ValueError):
        ProgressBoard(repos=["alpha"], fanout_id="phase/1")


def test_progress_board_honors_explicit_started_at():
    board = ProgressBoard(repos=["alpha"], port=0)
    try:
        board.entry_planned("alpha", "phase")
        board.entry_final(
            "alpha", "phase", state="passed",
            started_at="2020-01-01T00:00:00Z",
            finished_at="2020-01-01T00:01:00Z")
        assert board.snapshot["rows"][0]["age"] != "<1m"
    finally:
        board.close()


# -- per-run environment -------------------------------------------------

def _env_child_script(var: str) -> str:
    return (
        "import json, os\n"
        "tok = os.environ['FABRIEK_FANOUT_PARENT_TOKEN']\n"
        f"value = os.environ.get({var!r}, '<missing>')\n"
        "print('FABRIEK_FANOUT_PLANNED:' + tok + ':' + json.dumps("
        "{'slug': value, 'label': value, 'branch': 'b'}), flush=True)\n"
        "entry = {'slug': value, 'label': value, 'branch': 'b', "
        "'worktree': 'w', 'viz_url': '', 'outcome': 'PASSED', "
        "'started_at': 's', 'finished_at': 'f'}\n"
        "print('FABRIEK_FANOUT_ENTRY:' + tok + ':' + json.dumps(entry), "
        "flush=True)\n"
        "print('FABRIEK_FANOUT_REPO_OUTCOME:' + tok + ':SUCCESS', "
        "flush=True)\n")


def _grandchild_script(var: str) -> str:
    inner = f"import os; print(os.environ.get({var!r}, '<missing>'))"
    return (
        "import json, os, subprocess, sys\n"
        "from fabriek.engine.fanout import _child_env\n"
        f"code = {inner!r}\n"
        "child = subprocess.run([sys.executable, '-c', code], "
        "env=_child_env('grandtok'), capture_output=True, text=True)\n"
        "value = child.stdout.strip()\n"
        "tok = os.environ['FABRIEK_FANOUT_PARENT_TOKEN']\n"
        "entry = {'slug': value, 'label': value, 'branch': 'b', "
        "'worktree': 'w', 'viz_url': '', 'outcome': 'PASSED', "
        "'started_at': 's', 'finished_at': 'f'}\n"
        "print('FABRIEK_FANOUT_ENTRY:' + tok + ':' + json.dumps(entry), "
        "flush=True)\n"
        "print('FABRIEK_FANOUT_REPO_OUTCOME:' + tok + ':SUCCESS', "
        "flush=True)\n")


def test_manifest_fanout_options_default_env_is_none():
    options = ManifestFanoutOptions(manifest="x.yaml")
    assert options.env is None


@pytest.mark.parametrize("reserved", sorted(repo_fanout.RESERVED_CHILD_ENV))
def test_manifest_fanout_options_reject_reserved_env_keys(reserved):
    with pytest.raises(ValueError):
        ManifestFanoutOptions(manifest="x", env={reserved: "x"})


def test_manifest_fanout_options_store_env_read_only():
    source = {"K": "V"}
    options = ManifestFanoutOptions(manifest="x", env=source)
    source["K"] = "changed"
    assert dict(options.env) == {"K": "V"}
    with pytest.raises(TypeError):
        options.env["OTHER"] = "x"  # type: ignore[index]


@pytest.mark.parametrize("env", [{1: "v"}, {"k": 1}, {b"k": "v"},
                                 {"k": None}])
def test_manifest_fanout_options_reject_non_string_env(env):
    with pytest.raises(ValueError):
        ManifestFanoutOptions(manifest="x", env=env)


def test_manifest_fanout_options_normalize_empty_env():
    options = ManifestFanoutOptions(manifest="x", env={})
    assert options.env is None


def test_manifest_fanout_options_positional_construction_through_fanout_id():
    options = ManifestFanoutOptions(
        "x.yaml", "HEAD", None, None, None, None, 8321, True, False, False,
        "fid", {"K": "V"})
    assert options.fanout_id == "fid"
    assert dict(options.env) == {"K": "V"}


def test_per_run_env_does_not_mutate_process_environment(workspace, child,
                                                        monkeypatch):
    var = "FABRIEK_API_TEST_DOC_ROOT"
    monkeypatch.delenv(var, raising=False)
    child(_env_child_script(var))
    run = ManifestFanoutRun(_options(
        _manifest(workspace), start_page=False, env={var: "root-a"}))
    run.start()
    run.wait(timeout=15)
    assert var not in os.environ


def test_per_run_env_overrides_inherited_value_but_not_protocol(
        workspace, child, monkeypatch):
    var = "FABRIEK_API_TEST_DOC_ROOT"
    monkeypatch.setenv(var, "inherited")
    child(_env_child_script(var))
    run = ManifestFanoutRun(_options(
        _manifest(workspace), start_page=False, env={var: "per-run"}))
    run.start()
    result = run.wait(timeout=15)
    assert result.rows[0]["source"] == "per-run"
    with pytest.raises(ValueError):
        ManifestFanoutOptions(manifest="x", env={"FABRIEK_FANOUT_ID": "x"})


def test_per_run_env_reaches_only_its_own_children(workspace, child):
    var = "FABRIEK_API_TEST_DOC_ROOT"
    child(_env_child_script(var))
    run_a = ManifestFanoutRun(_options(
        _manifest(workspace), start_page=False, env={var: "root-a"}))
    run_b = ManifestFanoutRun(_options(
        _manifest(workspace), start_page=False, env={var: "root-b"}))
    run_a.start()
    run_b.start()
    result_a = run_a.wait(timeout=15)
    result_b = run_b.wait(timeout=15)
    assert result_a.rows[0]["source"] == "root-a"
    assert result_b.rows[0]["source"] == "root-b"


def test_home_url_replaces_the_phase_page_header(workspace, child):
    child(_script())
    run = ManifestFanoutRun(_options(
        _manifest(workspace),
        home_url="https://meta.example/board"))
    run.start()
    try:
        _status, body = _fetch(run.viz_url)
        assert '<cds-header-name href="https://meta.example/board">' in body
    finally:
        run.wait(timeout=15)
        run.close()


def test_home_url_reaches_child_landing_env(workspace, child):
    var = "FABRIEK_FANOUT_LANDING_URL"
    child(_env_child_script(var))
    run = ManifestFanoutRun(_options(
        _manifest(workspace), start_page=False,
        home_url="https://meta.example/board"))
    run.start()
    result = run.wait(timeout=15)
    assert result.rows[0]["source"] == "https://meta.example/board"


def test_per_run_env_reaches_entry_grandchild(workspace, child):
    var = "FABRIEK_API_TEST_DOC_ROOT"
    child(_grandchild_script(var))
    run = ManifestFanoutRun(_options(
        _manifest(workspace), start_page=False, env={var: "root-a"}))
    run.start()
    result = run.wait(timeout=15)
    assert result.rows[0]["source"] == "root-a"

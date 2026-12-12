"""Public programmatic API for a cross-repo fanout phase and a progress board.

This is the only supported import surface for programmatic callers. The
engine modules underneath (``repo_fanout``, ``fanout_progress``) stay private:
a consumer builds a :class:`ManifestFanoutOptions`, starts a
:class:`ManifestFanoutRun`, and optionally publishes a :class:`ProgressBoard`
for an external meta page. The board reuses the existing ``/fanout/<id>`` page
and history server rather than adding a new page or route.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import TextIO, TypedDict

from .engine import repo_fanout
from .engine.fanout_progress import (
    ABORTED,
    FAILED,
    PASSED,
    SKIPPED,
    FanoutProgress,
    ProgressRepo,
    unique_fanout_id,
)

_FANOUT_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def _validate_home_url(value: str | None) -> None:
    if value is None:
        return
    if not isinstance(value, str):
        raise ValueError("home_url must be a string or None")
    if not value.strip():
        raise ValueError("home_url must not be empty")
    if "\r" in value or "\n" in value:
        raise ValueError("home_url must not contain CR or LF")


FanoutUsageError = repo_fanout.RepoFanoutUsageError


class FanoutRow(TypedDict):
    """One flattened row, matching ``repo_fanout.flat_rows``."""

    repo: str
    source: str
    branch: str
    state: str
    age: str
    viz: str


@dataclass(frozen=True)
class ManifestFanoutOptions:
    """Everything one phase needs. ``open_browser`` has three behaviours:
    ``False`` serves without opening, ``True`` opens the phase page, and
    ``None`` preserves the CLI's single-entry child / multi-entry phase rule.

    ``home_url`` points the page Home link at an outer page. It also becomes
    the child landing URL, so nested graphs return to that outer page.
    """

    manifest: Path | str
    base_ref: str = "HEAD"
    worktree_root: Path | None = None
    env_file: Path | None = None
    backend: str | None = None
    max_attempts: int | None = None
    viz_port: int = 8321
    start_page: bool = True
    open_browser: bool | None = False
    keep_alive: bool = False
    fanout_id: str | None = None
    env: Mapping[str, str] | None = None
    home_url: str | None = None

    def __post_init__(self) -> None:
        if (self.fanout_id is not None
                and not _FANOUT_ID_RE.fullmatch(self.fanout_id)):
            raise ValueError("fanout_id must be a single URL-safe segment")
        _validate_home_url(self.home_url)
        if self.env is not None:
            env = dict(self.env)
            for key, value in env.items():
                if not isinstance(key, str) or not isinstance(value, str):
                    raise ValueError("env keys and values must be strings")
                if "=" in key or "\x00" in key:
                    raise ValueError(
                        "env names must not contain '=' or NUL")
                if "\x00" in value:
                    raise ValueError("env values must not contain NUL")
            reserved = repo_fanout.RESERVED_CHILD_ENV.intersection(env)
            if reserved:
                names = ", ".join(sorted(reserved))
                raise ValueError(
                    "env may not set reserved fanout protocol variables: "
                    f"{names}")
            object.__setattr__(
                self, "env",
                MappingProxyType(env) if env else None)


@dataclass(frozen=True)
class FanoutResult:
    """The terminal view of one phase run.

    ``repo_outcomes`` reports each repo's aggregate outcome even when it failed
    before producing entries, so a partial failure is visible when every flat
    row happens to read PASSED.
    """

    rows: list[FanoutRow]
    repo_outcomes: dict[str, str]
    exit_code: int
    interrupted: bool
    fanout_id: str
    viz_url: str | None
    analytics_url: str | None
    summary: str
    snapshot: dict[str, object]


class ManifestFanoutRun:
    """Single-use lifecycle handle for one cross-repo fanout phase.

    ``__init__`` fixes the id but performs no other side effects. ``start``
    performs setup, creates the page, and spawns a daemon worker. The handle
    never installs a signal handler; the CLI wrapper owns signals and API
    callers own their own.
    """

    def __init__(self, options: ManifestFanoutOptions, *,
                 out: TextIO | None = None) -> None:
        self._options = options
        self._out = out
        self._cancel_event = threading.Event()
        self._close_requested = threading.Event()
        self._lifecycle = threading.Lock()
        self._close_lock = threading.Lock()
        self._fanout_id = options.fanout_id or unique_fanout_id()
        self._extra_env = options.env
        self._started = False
        self._closed = False
        self._worker: threading.Thread | None = None
        self._finished = False
        self._launcher = None
        self._progress: FanoutProgress | None = None
        self._history = None
        self._repos = []
        self._worktree_root: Path | None = None
        self._shared_flags: tuple[str, ...] = ()
        self._runs = None
        self._exit_code: int | None = None
        self._interrupted = False
        self._worker_error: BaseException | None = None
        self._result: FanoutResult | None = None
        self._snapshot: dict[str, object] | None = None
        self._viz_url: str | None = None
        self._analytics_url: str | None = None
        self._phase_auto_open = False
        self._child_auto_open = False

    # -- properties -----------------------------------------------------
    @property
    def fanout_id(self) -> str:
        return self._fanout_id

    @property
    def viz_url(self) -> str | None:
        return self._viz_url

    @property
    def analytics_url(self) -> str | None:
        return self._analytics_url

    @property
    def snapshot(self) -> dict[str, object] | None:
        return self._snapshot

    @property
    def result(self) -> FanoutResult | None:
        return self._result

    @property
    def started(self) -> bool:
        return self._started

    @property
    def closed(self) -> bool:
        return self._closed

    # -- lifecycle ------------------------------------------------------
    def start(self, *, on_ready=None) -> "ManifestFanoutRun":
        with self._lifecycle:
            if self._closed:
                raise RuntimeError("cannot start a closed ManifestFanoutRun")
            if self._started:
                raise RuntimeError(
                    "ManifestFanoutRun is single-use; start() already called")
            self._started = True
            try:
                self._setup_locked()
            except BaseException:
                self._started = False
                raise

        if on_ready is not None and self._viz_url is not None:
            try:
                on_ready(self._viz_url, self._analytics_url)
            except BaseException:
                self.close()
                raise

        with self._lifecycle:
            if self._closed or self._close_requested.is_set():
                raise RuntimeError("run was closed during start()")
            worker = threading.Thread(target=self._run_worker, daemon=True)
            self._worker = worker
            worker.start()

        if self._phase_auto_open and self._viz_url is not None:
            repo_fanout._start_fanout_browser(self._viz_url)
        return self

    def _setup_locked(self) -> None:
        options = self._options
        repos = repo_fanout.load_manifest(options.manifest)
        if options.env_file is not None:
            from .engine.cli import _load_env_file
            error = _load_env_file(
                Path(options.env_file),
                workspaces=[repo.path for repo in repos])
            if error is not None:
                raise FanoutUsageError(error, exit_code=1)
        worktree_root = (Path(options.worktree_root).expanduser().resolve()
                         if options.worktree_root is not None else None)
        backend = repo_fanout._resolve_repo_backend(repos, options.backend)
        entry_count = repo_fanout._manifest_entry_count(repos)

        if options.open_browser is False:
            phase_auto_open, child_auto_open = False, False
        elif options.open_browser is True:
            phase_auto_open, child_auto_open = True, False
        else:
            phase_auto_open = entry_count > 1
            child_auto_open = entry_count == 1
        if not options.start_page:
            phase_auto_open, child_auto_open = False, False

        shared_flags = repo_fanout._child_flags(
            list(repo_fanout._shared_flags_for_options(options, backend)),
            page_active=options.start_page, backend=backend)

        aggregate = repo_fanout.Fanout.plan(
            [], backend_name=backend, fanout_id=self._fanout_id)
        progress = repo_fanout.FanoutProgress(
            self._fanout_id,
            [repo_fanout.ProgressRepo(repo.name, repo.path) for repo in repos],
            aggregate=aggregate)

        history = None
        if options.start_page:
            history = repo_fanout.start_history(
                options.viz_port, fanout=progress,
                home_url=options.home_url)
            httpd, _thread = history
            port = httpd.server_address[1]
            self._viz_url = (
                f"http://127.0.0.1:{port}/fanout/{self._fanout_id}")
            self._analytics_url = (
                f"http://127.0.0.1:{port}/history?fanout={self._fanout_id}")

        self._repos = repos
        self._worktree_root = worktree_root
        self._shared_flags = shared_flags
        self._progress = progress
        self._history = history
        self._launcher = repo_fanout.LocalFanoutLauncher()
        self._phase_auto_open = phase_auto_open
        self._child_auto_open = child_auto_open

    def _run_worker(self) -> None:
        try:
            runs, exit_code, interrupted = self._launcher.run(
                self._repos, base_ref=self._options.base_ref,
                worktree_root=self._worktree_root,
                shared_flags=self._shared_flags, fanout_id=self._fanout_id,
                progress=self._progress,
                landing_url=self._options.home_url or self._viz_url,
                auto_open=self._child_auto_open, out=self._out,
                install_signal=False, cancel_event=self._cancel_event,
                extra_env=self._extra_env)
            self._runs = list(runs)
            self._exit_code = exit_code
            self._interrupted = interrupted
            self._progress.finish(exit_code, interrupted)
        except BaseException as exc:  # noqa: BLE001 - stored and re-raised by wait
            self._worker_error = exc
            if self._progress is not None:
                try:
                    self._progress.finish(1, True)
                except BaseException:
                    pass
        finally:
            self._finished = True

    def wait(self, timeout: float | None = None) -> FanoutResult:
        with self._lifecycle:
            if self._result is not None:
                return self._result
            if self._closed:
                raise RuntimeError(
                    "wait() after close() has no result; call wait() before "
                    "close()")
            if not self._started or self._worker is None:
                raise RuntimeError("wait() requires a run started by start()")
            worker = self._worker

        keyboard_interrupted = False
        try:
            worker.join(timeout)
        except KeyboardInterrupt:
            keyboard_interrupted = True
            self.cancel("interrupt")
            worker.join()

        if worker.is_alive():
            raise TimeoutError(
                "ManifestFanoutRun did not finish within the timeout")
        if self._worker_error is not None:
            error = self._worker_error
            self.close()
            raise error
        if self._runs is None or self._exit_code is None:
            raise RuntimeError("the fanout worker produced no result")

        runs = self._runs
        interrupted = bool(self._interrupted or keyboard_interrupted)
        exit_code = 1 if interrupted else self._exit_code
        # The worker records the natural completion time. Only a
        # KeyboardInterrupt override needs to replace it; re-finishing here
        # would inflate elapsed time when wait() is called late.
        if keyboard_interrupted:
            self._progress.finish(exit_code, interrupted)
        snapshot = self._progress.snapshot()
        rows = [dict(row) for row in repo_fanout.flat_rows(runs)]
        result = FanoutResult(
            rows=rows,
            repo_outcomes={run.repo.name: (run.outcome or "FAILURE")
                           for run in runs},
            exit_code=exit_code,
            interrupted=interrupted,
            fanout_id=self._fanout_id,
            viz_url=self._viz_url,
            analytics_url=self._analytics_url,
            summary=repo_fanout.render_summary(runs, exit_code),
            snapshot=snapshot,
        )
        with self._lifecycle:
            if self._result is None:
                self._result = result
                self._snapshot = snapshot

        if not self._options.keep_alive:
            self.close()
        return result

    def cancel(self, reason: str = "cancelled") -> None:
        # The event is set without the lifecycle lock: ``start()`` holds that
        # lock through setup, and a signal handler on the main thread must be
        # able to cancel a `starting` handle without deadlocking.
        self._cancel_event.set()
        launcher = self._launcher
        if launcher is not None and not self._finished:
            launcher.cancel(reason)

    def close(self) -> None:
        self._close_requested.set()
        # Serialize teardown. A retry after an interrupted close must be able
        # to finish, but two callers must not tear down the same resources at
        # once.
        with self._close_lock:
            with self._lifecycle:
                if self._closed:
                    return
                worker = self._worker
                launcher = self._launcher
                history = self._history
                if worker is not None and worker.is_alive():
                    self._cancel_event.set()

            timed_out = False
            launcher_cancelled = False
            try:
                if worker is not None and worker.is_alive():
                    worker.join(
                        timeout=repo_fanout.PARENT_SIGTERM_GRACE_SECONDS)
                    timed_out = worker.is_alive()
                if timed_out:
                    if launcher is not None:
                        launcher.cancel("shutdown")
                        launcher_cancelled = True
                    if worker is not None:
                        worker.join(timeout=1.0)
                        timed_out = worker.is_alive()
            finally:
                try:
                    if launcher is not None and not launcher_cancelled:
                        launcher.cancel("shutdown")
                finally:
                    if history is not None:
                        httpd, _thread = history
                        try:
                            httpd.shutdown()
                        finally:
                            httpd.server_close()

            with self._lifecycle:
                self._closed = True

            if timed_out:
                raise RuntimeError(
                    "fanout worker is still running after the termination "
                    "grace; its children and page were shut down")

    def __enter__(self) -> "ManifestFanoutRun":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


_STATE_NAMES = {
    "passed": PASSED,
    "failed": FAILED,
    "aborted": ABORTED,
    "skipped": SKIPPED,
}

_OUTCOME_NAMES = {
    "success": "SUCCESS",
    "failure": "FAILURE",
}


class ProgressBoard:
    """The public primitive for one external meta page.

    ``repos`` are opaque row-group names; the board builds the private
    ``ProgressRepo`` values and never interprets them. It reuses the existing
    ``/fanout/<id>`` page and history server.

    ``add_repo`` adds a group after construction. ``show_placeholders=False``
    starts groups empty instead of showing a ``(resolving)`` row, and
    ``home_url`` points the page Home link at an outer board.
    """

    def __init__(self, *, repos: Sequence[str],
                 fanout_id: str | None = None,
                 title: str | None = None,
                 labels: Mapping[str, str] | None = None,
                 show_analytics: bool = True,
                 hint: str = "",
                 live_label: str = "phase",
                 port: int = 0,
                 show_placeholders: bool = True,
                 home_url: str | None = None) -> None:
        self._repos = [str(name) for name in repos]
        if not self._repos:
            raise ValueError("repos must not be empty")
        if len(set(self._repos)) != len(self._repos):
            raise ValueError("repos must be unique")
        if fanout_id is not None and not _FANOUT_ID_RE.fullmatch(fanout_id):
            raise ValueError("fanout_id must be a single URL-safe segment")
        _validate_home_url(home_url)
        self._fanout_id = fanout_id or unique_fanout_id()
        self._closed = False
        aggregate = repo_fanout.Fanout.plan(
            [], backend_name="meta", fanout_id=self._fanout_id)
        self._progress = repo_fanout.FanoutProgress(
            self._fanout_id,
            [ProgressRepo(name) for name in self._repos],
            aggregate=aggregate,
            title=title,
            labels=labels,
            show_analytics=show_analytics,
            hint=hint,
            live_label=live_label,
            show_placeholders=show_placeholders,
        )
        self._history = repo_fanout.start_history(
            port, fanout=self._progress, home_url=home_url)
        httpd, _thread = self._history
        self._port = httpd.server_address[1]
        self._url = (
            f"http://127.0.0.1:{self._port}/fanout/{self._fanout_id}")

    @property
    def fanout_id(self) -> str:
        return self._fanout_id

    @property
    def url(self) -> str:
        return self._url

    @property
    def snapshot(self) -> dict[str, object]:
        return self._progress.snapshot()

    def add_repo(self, name: str) -> None:
        """Add a row group while the board is live."""
        name = str(name)
        if not name.strip():
            raise ValueError("repo name must not be empty")
        if name in self._repos:
            raise ValueError(f"repo {name!r} is already configured")
        self._progress.add_repo(name)
        self._repos.append(name)

    # -- guards ---------------------------------------------------------
    def _require_repo(self, repo: str) -> None:
        if repo not in self._repos:
            raise ValueError(
                f"unknown repo {repo!r}; configured: {self._repos}")

    def _is_planned(self, repo: str, source: str) -> bool:
        return any(row["repo"] == repo and row["source"] == source
                   for row in self._progress.snapshot()["rows"])

    # -- row lifecycle --------------------------------------------------
    def entry_planned(self, repo: str, source: str, *, label: str = "",
                      branch: str = "") -> None:
        self._require_repo(repo)
        self._progress.entry_planned(repo, {
            "slug": source, "label": label, "branch": branch})

    def entry_started(self, repo: str, source: str, *,
                      viz_url: str = "") -> bool:
        self._require_repo(repo)
        return self._progress.entry_started(repo, {
            "slug": source, "viz_url": viz_url})

    def entry_step(self, repo: str, source: str, step: str) -> bool:
        self._require_repo(repo)
        return self._progress.entry_step(repo, {
            "slug": source, "step": step})

    def entry_final(self, repo: str, source: str, *, state: str,
                    branch: str = "", viz_url: str = "",
                    started_at: str = "", finished_at: str = "") -> None:
        self._require_repo(repo)
        name = str(state).lower()
        if name not in _STATE_NAMES:
            raise ValueError(
                f"unknown state {state!r}; expected passed, failed, aborted, "
                "or skipped")
        if not self._is_planned(repo, source):
            raise ValueError(
                f"source {source!r} was not planned for repo {repo!r}")
        self._progress.entry_final(repo, {
            "slug": source, "outcome": _STATE_NAMES[name],
            "branch": branch, "viz_url": viz_url,
            "started_at": started_at, "finished_at": finished_at,
        })

    def clear_link(self, repo: str, source: str) -> bool:
        self._require_repo(repo)
        return self._progress.clear_link(repo, source)

    def repo_started(self, repo: str) -> None:
        self._require_repo(repo)
        self._progress.repo_started(repo)

    def repo_outcome(self, repo: str, outcome: str) -> None:
        self._require_repo(repo)
        name = str(outcome).lower()
        if name not in _OUTCOME_NAMES:
            raise ValueError(
                f"unknown repo outcome {outcome!r}; expected success or "
                "failure")
        rows = [row for row in self._progress.snapshot()["rows"]
                if row["repo"] == repo]
        if not any(row["source"] != "(resolving)" for row in rows):
            raise RuntimeError(
                f"repo {repo!r} still has only its placeholder row; plan an "
                "entry before recording an outcome")
        self._progress.repo_outcome(repo, _OUTCOME_NAMES[name])

    def finish(self, exit_code: int = 0, interrupted: bool = False) -> None:
        self._progress.finish(exit_code, interrupted)

    def close(self) -> None:
        if self._closed:
            return
        httpd, _thread = self._history
        try:
            httpd.shutdown()
        finally:
            httpd.server_close()
        self._closed = True

    def __enter__(self) -> "ProgressBoard":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

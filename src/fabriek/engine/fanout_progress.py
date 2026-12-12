"""Shared fanout landing-page progress and history-server helpers.

This module is stdlib-only on purpose: it is imported by both the in-repo
``fanout.py`` orchestrator and the cross-repo ``repo_fanout.py`` parent, so it
must not depend on engine types such as ``ResolvedRepo`` or ``RepoRun``. A
``ProgressRepo`` is the display-only projection those callers build.

``FanoutProgress`` is the thread-safe store behind ``/fanout/<id>``; the
history-server helper lazy-imports ``fabriek.viz.server`` so importing the
progress model stays cheap and side-effect free.
"""

from __future__ import annotations

import os
import sys
import threading
import uuid
import webbrowser
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TextIO

from fabriek.core.fanout import (
    Fanout,
    FanoutEntry,
    FanoutEntryState,
)


PASSED = "PASSED"
FAILED = "FAILED"
ABORTED = "ABORTED"
SKIPPED = "SKIPPED"

PENDING = "PENDING"
STARTING = "STARTING"
RUNNING = "RUNNING"


@dataclass(frozen=True)
class ProgressRepo:
    """Display-only repo identity for the landing page.

    The cross-repo parent maps its ``ResolvedRepo`` to this; the in-repo
    orchestrator passes the repository directory name and root.
    """

    name: str
    path: Path | str | None = None


_PLACEHOLDER = "(resolving)"
_ORCHESTRATOR = "(orchestrator)"

_ENTRY_STATE = {
    PENDING: FanoutEntryState.PENDING,
    STARTING: FanoutEntryState.STARTING,
    RUNNING: FanoutEntryState.RUNNING,
    PASSED: FanoutEntryState.PASSED,
    FAILED: FanoutEntryState.FAILED,
    ABORTED: FanoutEntryState.ABORTED,
    SKIPPED: FanoutEntryState.SKIPPED,
}

_NON_PASSED = (FanoutEntryState.FAILED, FanoutEntryState.ABORTED,
               FanoutEntryState.SKIPPED)


class FanoutProgress:
    """Thread-safe live state behind the fanout landing page.

    The parent's ``_pump_repo`` threads report planned, started, and final
    entries here; the HTTP server reads ``snapshot`` from its own thread. The
    shared :class:`fabriek.core.fanout.Fanout` aggregate owns the entry rows;
    this adapter adds the display-only placeholder/orchestrator semantics and
    the existing page shape.
    """

    def __init__(self, fanout_id: str,
                 repos: Sequence[ProgressRepo], *,
                 aggregate: Fanout | None = None,
                 title: str | None = None,
                 labels: Mapping[str, str] | None = None,
                 show_analytics: bool = True,
                 hint: str | None = None,
                 live_label: str = "graph",
                 show_placeholders: bool = True) -> None:
        self.fanout_id = fanout_id
        self.repos = list(repos)
        self._show_placeholders = bool(show_placeholders)
        self._lock = threading.Lock()
        self._title = title
        self._labels = dict(labels) if labels else {}
        self._show_analytics = bool(show_analytics)
        self._hint = hint
        self._live_label = live_label
        now = _utc_now()
        self._created_at = now
        self._started_at = now
        self._finished_at = ""
        self._state = "starting"
        self._interrupted = False
        self._exit_code: int | None = None
        self._outcomes: dict[str, str] = {}
        self._aggregate = aggregate or Fanout.plan(
            [], backend_name="docker", fanout_id=fanout_id)
        if self._show_placeholders:
            for repo in self.repos:
                if not self._entries_for(repo.name):
                    self._aggregate.entries.append(FanoutEntry(
                        repo=repo.name, slug=_PLACEHOLDER,
                        state=FanoutEntryState.STARTING, started_at=now))

    def add_repo(self, name: str) -> None:
        """Add a row group after construction.

        ``ProgressBoard`` uses this when the consumer discovers another repo
        or story group while the board is already live.
        """
        name = str(name)
        if not name.strip():
            raise ValueError("repo name must not be empty")
        with self._lock:
            if any(repo.name == name for repo in self.repos):
                raise ValueError(f"repo {name!r} is already configured")
            self.repos.append(ProgressRepo(name))
            if self._show_placeholders and not self._entries_for(name):
                self._aggregate.entries.append(FanoutEntry(
                    repo=name, slug=_PLACEHOLDER,
                    state=FanoutEntryState.STARTING, started_at=_utc_now()))

    def _entries_for(self, repo: str) -> list[FanoutEntry]:
        return [entry for entry in self._aggregate.entries
                if entry.repo == repo]

    def _find(self, repo: str, slug: str) -> FanoutEntry | None:
        for entry in self._aggregate.entries:
            if entry.repo == repo and entry.slug == slug:
                return entry
        return None

    def _replace_placeholder(self, repo: str, entry: FanoutEntry) -> bool:
        rows = self._entries_for(repo)
        if len(rows) == 1 and rows[0].slug == _PLACEHOLDER:
            index = self._aggregate.entries.index(rows[0])
            self._aggregate.entries[index] = entry
            return True
        return False

    def repo_started(self, repo: str) -> None:
        with self._lock:
            self._state = "running"
            self._aggregate.repo_started(repo)

    def entry_planned(self, repo: str, payload: dict[str, str]) -> None:
        with self._lock:
            slug = str(payload.get("slug", ""))
            existing = self._find(repo, slug)
            if existing is not None:
                if payload.get("label"):
                    existing.label = str(payload["label"])
                if payload.get("branch"):
                    existing.branch = str(payload["branch"])
                existing.state = FanoutEntryState.PENDING
                existing.step = ""
                existing.viz_url = ""
                existing.finished_at = ""
                existing.started_at = _utc_now()
                return
            entry = FanoutEntry(
                repo=repo,
                slug=slug,
                label=str(payload.get("label", "")),
                branch=str(payload.get("branch", "")),
                state=FanoutEntryState.PENDING,
                started_at=_utc_now(),
            )
            if not self._replace_placeholder(repo, entry):
                self._aggregate.entries.append(entry)

    def entry_started(self, repo: str, payload: dict[str, str]) -> bool:
        with self._lock:
            entry = self._find(repo, str(payload.get("slug", "")))
            if entry is None:
                return False
            entry.start(str(payload.get("viz_url", "")))
            if not entry.started_at:
                entry.started_at = _utc_now()
            return True

    def entry_step(self, repo: str, payload: dict[str, str]) -> bool:
        with self._lock:
            entry = self._find(repo, str(payload.get("slug", "")))
            if entry is None:
                return False
            return entry.mark_step(str(payload.get("step", "")))

    def clear_link(self, repo: str, slug: str) -> bool:
        with self._lock:
            entry = self._find(repo, slug)
            if entry is None or entry.slug == _PLACEHOLDER:
                return False
            entry.viz_url = ""
            return True

    def entry_final(self, repo: str, payload: dict[str, str]) -> None:
        with self._lock:
            slug = str(payload.get("slug", ""))
            outcome = _ENTRY_STATE.get(
                str(payload.get("outcome", "") or ABORTED),
                FanoutEntryState.ABORTED)
            entry = self._find(repo, slug)
            if entry is None:
                entry = FanoutEntry(
                    repo=repo,
                    slug=slug,
                    branch=str(payload.get("branch", "")),
                    state=outcome,
                    started_at=str(payload.get("started_at", "")) or _utc_now(),
                    finished_at=(str(payload.get("finished_at", ""))
                                 or _utc_now()),
                    viz_url=str(payload.get("viz_url", "")),
                )
                if not self._replace_placeholder(repo, entry):
                    self._aggregate.entries.append(entry)
                return
            entry.state = outcome
            entry.step = ""
            entry.branch = str(payload.get("branch", "")) or entry.branch
            entry.viz_url = str(payload.get("viz_url", "")) or entry.viz_url
            entry.finished_at = (str(payload.get("finished_at", ""))
                                 or _utc_now())
            started_at = str(payload.get("started_at", ""))
            if started_at:
                entry.started_at = started_at
            elif not entry.started_at:
                entry.started_at = _utc_now()

    def repo_outcome(self, repo: str, outcome: str) -> None:
        with self._lock:
            if repo in self._outcomes:
                return
            self._outcomes[repo] = outcome
            rows = self._entries_for(repo)
            placeholder_start = rows[0].started_at if rows else self._created_at
            now = _utc_now()
            for entry in rows:
                if entry.slug != _PLACEHOLDER and entry.state.active:
                    entry.abort("repository finished")
                    if not entry.finished_at:
                        entry.finished_at = now
            self._aggregate.repo_finished(
                repo, "success" if outcome.upper() == "SUCCESS" else "failure")
            if outcome == "SUCCESS":
                return
            if not any(e.slug != _PLACEHOLDER for e in rows):
                self._aggregate.entries[:] = [
                    entry for entry in self._aggregate.entries
                    if entry.repo != repo]
                self._aggregate.entries.append(FanoutEntry(
                    repo=repo, slug=_ORCHESTRATOR,
                    state=FanoutEntryState.FAILED,
                    started_at=placeholder_start, finished_at=now))

    def finish(self, exit_code: int, interrupted: bool) -> None:
        with self._lock:
            self._state = "finished"
            self._finished_at = _utc_now()
            self._interrupted = bool(interrupted)
            self._exit_code = exit_code
            if self._interrupted:
                self._aggregate.cancel("interrupted")
            self._aggregate.finish()

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            now = _utc_now()
            rows_out: list[dict[str, str]] = []
            runs_count = passed = failed = 0
            for repo in self.repos:
                for entry in self._entries_for(repo.name):
                    if entry.slug != _PLACEHOLDER:
                        runs_count += 1
                        if entry.state is FanoutEntryState.PASSED:
                            passed += 1
                        elif entry.state in _NON_PASSED:
                            failed += 1
                    rows_out.append({
                        "repo": entry.repo,
                        "source": entry.slug,
                        "label": entry.label,
                        "branch": entry.branch,
                        "state": entry.state.value.lower(),
                        "step": (entry.step
                                 if entry.state is FanoutEntryState.RUNNING
                                 else ""),
                        "age": _format_age(entry.started_at, entry.finished_at),
                        "live": entry.viz_url,
                    })
            start = _parse_iso(self._started_at)
            end = (_parse_iso(self._finished_at) or _parse_iso(now))
            elapsed = 0
            if start is not None and end is not None:
                elapsed = int(max((end - start).total_seconds(), 0.0))
            snapshot: dict[str, object] = {
                "fanout_id": self.fanout_id,
                "state": self._state,
                "started_at": self._started_at,
                "finished_at": self._finished_at,
                "interrupted": self._interrupted,
                "show_analytics": self._show_analytics,
                "summary": {
                    "repos": len(self.repos),
                    "runs": runs_count,
                    "passed": passed,
                    "failed": failed,
                    "elapsed_seconds": elapsed,
                },
                "rows": rows_out,
            }
            if self._title is not None:
                snapshot["title"] = self._title
            if self._labels:
                snapshot["labels"] = dict(self._labels)
            if self._hint is not None:
                snapshot["hint"] = self._hint
            if self._live_label != "graph":
                snapshot["live_label"] = self._live_label
            return snapshot


def new_fanout_id(now: datetime | None = None, pid: int | None = None) -> str:
    """A per-invocation id: ``<UTC timestamp>-<parent pid>``."""
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}-{os.getpid() if pid is None else pid}"


def unique_fanout_id() -> str:
    """A process-unique-ish id: ``new_fanout_id()`` plus 4 random hex digits.

    Two phases started in the same process second are very unlikely to share a
    ``FANOUT_ID`` and history filter. The suffix is not a uniqueness
    guarantee, and the id stays immutable input to the state machine.
    """
    return f"{new_fanout_id()}-{uuid.uuid4().hex[:4]}"


def start_history(port: int, *, fanout: FanoutProgress | None = None,
                  home_url: str | None = None) -> tuple:
    """Bind the history/landing server; the caller reads the bound port."""
    from fabriek.viz.server import serve_history
    return serve_history(port, fanout=fanout, home_url=home_url)


def open_fanout_page(url: str, out: TextIO | None = None) -> None:
    out = out or sys.stdout
    try:
        opened = webbrowser.open(url)
    except Exception:
        opened = False
    if not opened:
        print(f"Could not open the fanout page automatically; open {url}",
              file=out, flush=True)


def start_fanout_browser(url: str,
                         opener: Callable[[str], None] | None = None
                         ) -> threading.Thread:
    """Open the landing page off the main thread.

    A console browser that blocks must not delay child spawn, so the opener
    runs on a daemon thread and its outcome never affects the run.
    """
    thread = threading.Thread(target=opener or open_fanout_page, args=(url,),
                              daemon=True)
    thread.start()
    return thread


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _format_age(started_at: str, finished_at: str) -> str:
    start = _parse_iso(started_at)
    end = _parse_iso(finished_at) or datetime.now(timezone.utc)
    if start is None:
        return "-"
    seconds = max((end - start).total_seconds(), 0.0)
    if seconds < 60:
        return "<1m"
    if seconds < 3600:
        return f"{int(seconds // 60)}m"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h"
    return f"{int(seconds // 86400)}d"


def _parse_iso(value: str) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed

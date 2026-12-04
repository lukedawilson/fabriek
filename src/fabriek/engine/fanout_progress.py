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
import webbrowser
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TextIO


PASSED = "PASSED"
FAILED = "FAILED"
ABORTED = "ABORTED"
SKIPPED = "SKIPPED"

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


@dataclass
class _ProgressRow:
    repo: str
    source: str
    branch: str = ""
    state: str = STARTING
    started_at: str = ""
    finished_at: str = ""
    live: str = ""


class FanoutProgress:
    """Thread-safe live state behind the fanout landing page.

    The parent's ``_pump_repo`` threads report planned, started, and final
    entries here; the HTTP server reads ``snapshot`` from its own thread. This
    object owns the pending-row store and is its only writer, so a poll never
    reads a list the pump is mutating.
    """

    def __init__(self, fanout_id: str,
                 repos: Sequence[ProgressRepo]) -> None:
        self.fanout_id = fanout_id
        self.repos = list(repos)
        self._lock = threading.Lock()
        now = _utc_now()
        self._created_at = now
        self._started_at = now
        self._finished_at = ""
        self._state = "starting"
        self._interrupted = False
        self._exit_code: int | None = None
        self._outcomes: dict[str, str] = {}
        self._rows: dict[str, list[_ProgressRow]] = {}
        for repo in self.repos:
            self._rows[repo.name] = [
                _ProgressRow(repo=repo.name, source="(resolving)",
                             state=STARTING, started_at=now)]

    def repo_started(self, repo: str) -> None:
        with self._lock:
            self._state = "running"

    def entry_planned(self, repo: str, payload: dict[str, str]) -> None:
        with self._lock:
            rows = self._rows.setdefault(repo, [])
            row = _ProgressRow(
                repo=repo,
                source=str(payload.get("slug", "")),
                branch=str(payload.get("branch", "")),
                state=STARTING,
                started_at=_utc_now(),
            )
            if not self._replace_placeholder(rows, row):
                rows.append(row)

    def entry_started(self, repo: str, payload: dict[str, str]) -> bool:
        with self._lock:
            slug = str(payload.get("slug", ""))
            for row in self._rows.get(repo, []):
                if row.source == slug:
                    row.state = RUNNING
                    row.live = str(payload.get("viz_url", ""))
                    if not row.started_at:
                        row.started_at = _utc_now()
                    return True
            return False

    def entry_final(self, repo: str, payload: dict[str, str]) -> None:
        with self._lock:
            rows = self._rows.setdefault(repo, [])
            slug = str(payload.get("slug", ""))
            outcome = str(payload.get("outcome", "") or ABORTED)
            for row in rows:
                if row.source == slug:
                    row.state = outcome
                    row.branch = str(payload.get("branch", "")) or row.branch
                    row.live = str(payload.get("viz_url", "")) or row.live
                    row.finished_at = (
                        str(payload.get("finished_at", "")) or _utc_now())
                    if not row.started_at:
                        row.started_at = (
                            str(payload.get("started_at", "")) or _utc_now())
                    return
            row = _ProgressRow(
                repo=repo,
                source=slug,
                branch=str(payload.get("branch", "")),
                state=outcome,
                started_at=str(payload.get("started_at", "")) or _utc_now(),
                finished_at=(str(payload.get("finished_at", ""))
                             or _utc_now()),
                live=str(payload.get("viz_url", "")),
            )
            if not self._replace_placeholder(rows, row):
                rows.append(row)

    def repo_outcome(self, repo: str, outcome: str) -> None:
        with self._lock:
            if repo in self._outcomes:
                return
            self._outcomes[repo] = outcome
            rows = self._rows.setdefault(repo, [])
            placeholder_start = rows[0].started_at if rows else self._created_at
            now = _utc_now()
            for row in rows:
                if (row.source != "(resolving)"
                        and row.state in (STARTING, RUNNING)):
                    row.state = ABORTED
                    if not row.finished_at:
                        row.finished_at = now
            if outcome == "SUCCESS":
                return
            if not any(r.source != "(resolving)" for r in rows):
                self._rows[repo] = [_ProgressRow(
                    repo=repo, source="(orchestrator)", state=FAILED,
                    started_at=placeholder_start, finished_at=now)]

    def finish(self, exit_code: int, interrupted: bool) -> None:
        with self._lock:
            self._state = "finished"
            self._finished_at = _utc_now()
            self._interrupted = bool(interrupted)
            self._exit_code = exit_code

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            now = _utc_now()
            rows_out: list[dict[str, str]] = []
            runs_count = passed = failed = 0
            for repo in self.repos:
                for row in self._rows.get(repo.name, []):
                    if row.source != "(resolving)":
                        runs_count += 1
                        if row.state == PASSED:
                            passed += 1
                        elif row.state in (FAILED, ABORTED, SKIPPED):
                            failed += 1
                    rows_out.append({
                        "repo": row.repo,
                        "source": row.source,
                        "branch": row.branch,
                        "state": row.state.lower(),
                        "age": _format_age(row.started_at, row.finished_at),
                        "live": row.live,
                    })
            start = _parse_iso(self._started_at)
            end = (_parse_iso(self._finished_at) or _parse_iso(now))
            elapsed = 0
            if start is not None and end is not None:
                elapsed = int(max((end - start).total_seconds(), 0.0))
            return {
                "fanout_id": self.fanout_id,
                "state": self._state,
                "started_at": self._started_at,
                "finished_at": self._finished_at,
                "interrupted": self._interrupted,
                "summary": {
                    "repos": len(self.repos),
                    "runs": runs_count,
                    "passed": passed,
                    "failed": failed,
                    "elapsed_seconds": elapsed,
                },
                "rows": rows_out,
            }

    @staticmethod
    def _replace_placeholder(rows: list[_ProgressRow],
                             row: _ProgressRow) -> bool:
        if len(rows) == 1 and rows[0].source == "(resolving)":
            rows[0] = row
            return True
        return False


def new_fanout_id(now: datetime | None = None, pid: int | None = None) -> str:
    """A per-invocation id: ``<UTC timestamp>-<parent pid>``."""
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}-{os.getpid() if pid is None else pid}"


def start_history(port: int, *, fanout: FanoutProgress | None = None
                  ) -> tuple:
    """Bind the history/landing server; the caller reads the bound port."""
    from fabriek.viz.server import serve_history
    return serve_history(port, fanout=fanout)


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

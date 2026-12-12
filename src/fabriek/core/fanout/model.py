"""In-memory fanout aggregate and thread-safe progress store (unit-7).

One ``Fanout`` owns the entry set, the single backend choice, interruption
state, final outcome, and the read-only snapshot the landing page polls. It is
process-local: a process exit destroys the aggregate. A child failure never
cancels siblings; only operator interruption aborts active entries.
"""

from __future__ import annotations

import threading
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from enum import Enum


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class FanoutState(str, Enum):
    STARTING = "STARTING"
    RUNNING = "RUNNING"
    FINISHED = "FINISHED"
    CANCELLED = "CANCELLED"


class FanoutOutcome(str, Enum):
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class FanoutEntryState(str, Enum):
    PENDING = "PENDING"
    STARTING = "STARTING"
    RUNNING = "RUNNING"
    PASSED = "PASSED"
    FAILED = "FAILED"
    ABORTED = "ABORTED"
    SKIPPED = "SKIPPED"

    @property
    def active(self) -> bool:
        return self in (FanoutEntryState.PENDING,
                        FanoutEntryState.STARTING,
                        FanoutEntryState.RUNNING)


@dataclass
class FanoutEntry:
    repo: str
    slug: str
    label: str = ""
    branch: str = ""
    state: FanoutEntryState = FanoutEntryState.STARTING
    step: str = ""
    viz_url: str = ""
    started_at: str = field(default_factory=_now)
    finished_at: str = ""

    @property
    def key(self) -> tuple[str, str]:
        return (self.repo, self.slug)

    def start(self, viz_url: str = "") -> None:
        self.state = FanoutEntryState.RUNNING
        if viz_url:
            self.viz_url = viz_url

    def mark_step(self, step: str) -> bool:
        if self.state is not FanoutEntryState.RUNNING or not step:
            return False
        self.step = step
        return True

    def finish(self, outcome: FanoutEntryState, *, branch: str = "",
               viz_url: str = "") -> None:
        if not outcome in (FanoutEntryState.PASSED, FanoutEntryState.FAILED,
                           FanoutEntryState.SKIPPED):
            raise ValueError(f"not a terminal entry state: {outcome.value}")
        self.state = outcome
        self.step = ""
        if branch:
            self.branch = branch
        if viz_url:
            self.viz_url = viz_url
        self.finished_at = _now()

    def abort(self, reason: str) -> None:
        if not self.state.active:
            return
        self.state = FanoutEntryState.ABORTED
        self.step = ""
        self.finished_at = _now()

    def to_view_row(self) -> dict:
        return {
            "repo": self.repo,
            "source": self.slug,
            "label": self.label,
            "branch": self.branch,
            "state": self.state.value,
            "step": self.step,
            "live": self.viz_url,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
        }


@dataclass(frozen=True)
class FanoutSnapshot:
    fanout_id: str
    backend_name: str
    state: FanoutState
    interrupted: bool
    outcome: FanoutOutcome | None
    rows: tuple[dict, ...]
    counts: dict[str, int]
    started_at: str
    finished_at: str
    exit_code: int


def _summary_counts(entries: Iterable[FanoutEntry]) -> dict[str, int]:
    counts = {"runs": 0, "passed": 0, "failed": 0, "aborted": 0,
              "skipped": 0, "active": 0}
    for entry in entries:
        counts["runs"] += 1
        state = entry.state
        if state is FanoutEntryState.PASSED:
            counts["passed"] += 1
        elif state in (FanoutEntryState.FAILED, FanoutEntryState.ABORTED,
                       FanoutEntryState.SKIPPED):
            counts[state.value.lower()] += 1
        else:
            counts["active"] += 1
    return counts


class Fanout:
    """The fanout aggregate root."""

    def __init__(self) -> None:
        self.fanout_id = ""
        self.backend_name = ""
        self.entries: list[FanoutEntry] = []
        self.state = FanoutState.STARTING
        self.interrupted = False
        self.outcome: FanoutOutcome | None = None
        self.started_at = ""
        self.finished_at = ""
        self._repo_outcomes: dict[str, str] = {}
        self._repos: set[str] = set()
        self._lock = threading.Lock()

    @classmethod
    def plan(cls, entries: Iterable[FanoutEntry], backend_name: str, *,
             fanout_id: str) -> "Fanout":
        if not backend_name:
            raise ValueError("fanout requires exactly one backend name")
        if not fanout_id:
            raise ValueError("fanout requires a non-empty id")
        fanout = cls()
        fanout.fanout_id = fanout_id
        fanout.backend_name = backend_name
        seen: set[tuple[str, str]] = set()
        for entry in entries:
            if entry.key in seen:
                raise ValueError(
                    f"duplicate fanout entry {entry.repo!r}/{entry.slug!r}")
            seen.add(entry.key)
            fanout.entries.append(entry)
            fanout._repos.add(entry.repo)
        fanout.state = FanoutState.RUNNING
        fanout.started_at = _now()
        return fanout

    def _find(self, entry: FanoutEntry) -> FanoutEntry:
        for candidate in self.entries:
            if candidate.key == entry.key:
                return candidate
        raise ValueError(f"unknown fanout entry {entry.repo!r}/{entry.slug!r}")

    def repo_started(self, repo_name: str) -> None:
        self._repos.add(repo_name)

    def entry_started(self, entry: FanoutEntry) -> None:
        self._find(entry).start()

    def entry_final(self, entry: FanoutEntry) -> None:
        target = self._find(entry)
        target.state = entry.state
        target.step = ""
        target.branch = entry.branch
        target.viz_url = entry.viz_url
        target.finished_at = entry.finished_at or _now()

    def repo_finished(self, repo_name: str, outcome: str) -> None:
        self._repos.add(repo_name)
        self._repo_outcomes[repo_name] = outcome
        for entry in self.entries:
            if entry.repo == repo_name and entry.state.active:
                entry.abort(f"repository {repo_name} finished ({outcome})")

    def cancel(self, reason: str) -> None:
        with self._lock:
            self.interrupted = True
            for entry in self.entries:
                entry.abort(reason)
            self.state = FanoutState.CANCELLED
            self.outcome = FanoutOutcome.CANCELLED
            self.finished_at = _now()

    def _compute_outcome(self) -> FanoutOutcome:
        if self.interrupted:
            return FanoutOutcome.CANCELLED
        if not self.entries:
            return FanoutOutcome.FAILED
        repos_with_entries = {entry.repo for entry in self.entries}
        for repo in self._repos:
            # A planned repository that produced no real entry is never a
            # success, even when another repo passed and reported success.
            if repo not in repos_with_entries:
                return FanoutOutcome.FAILED
            if self._repo_outcomes.get(repo) != "success":
                return FanoutOutcome.FAILED
        if any(entry.state is not FanoutEntryState.PASSED
               for entry in self.entries):
            return FanoutOutcome.FAILED
        return FanoutOutcome.SUCCEEDED

    def finish(self) -> FanoutSnapshot:
        with self._lock:
            self.outcome = self._compute_outcome()
            if self.outcome is FanoutOutcome.CANCELLED:
                self.state = FanoutState.CANCELLED
            else:
                self.state = FanoutState.FINISHED
            self.finished_at = self.finished_at or _now()
        return self.snapshot()

    def exit_code(self) -> int:
        if self.state is FanoutState.CANCELLED or self.interrupted:
            return 1
        outcome = self.outcome or self._compute_outcome()
        return 0 if outcome is FanoutOutcome.SUCCEEDED else 1

    def snapshot(self) -> FanoutSnapshot:
        with self._lock:
            entries = tuple(replace(e) for e in self.entries)
            counts = _summary_counts(entries)
            return FanoutSnapshot(
                fanout_id=self.fanout_id,
                backend_name=self.backend_name,
                state=self.state,
                interrupted=self.interrupted,
                outcome=self.outcome,
                rows=tuple(e.to_view_row() for e in entries),
                counts=counts,
                started_at=self.started_at,
                finished_at=self.finished_at,
                exit_code=self.exit_code() if self.state in (
                    FanoutState.FINISHED, FanoutState.CANCELLED) else 1,
            )


class FanoutProgress:
    """Thread-safe progress store behind the fanout landing page.

    The parent reports transitions from its pump thread; the HTTP server polls
    ``snapshot`` from another thread. All mutation and reads take the lock.
    """

    def __init__(self, fanout_id: str, backend_name: str = "container") -> None:
        self._fanout = Fanout.plan([], backend_name, fanout_id=fanout_id)

    def add_entry(self, repo: str, slug: str, *, label: str = "",
                  branch: str = "") -> FanoutEntry:
        with self._fanout._lock:
            entry = FanoutEntry(repo=repo, slug=slug, label=label,
                                branch=branch)
            self._fanout.entries.append(entry)
            self._fanout._repos.add(repo)
            return entry

    def entry_started(self, repo: str, slug: str, viz_url: str = "") -> None:
        with self._fanout._lock:
            self._fanout._find(FanoutEntry(repo, slug)).start(viz_url)

    def entry_final(self, repo: str, slug: str, state: FanoutEntryState,
                    *, branch: str = "", viz_url: str = "") -> None:
        with self._fanout._lock:
            self._fanout._find(FanoutEntry(repo, slug)).finish(
                state, branch=branch, viz_url=viz_url)

    def repo_finished(self, repo: str, outcome: str) -> None:
        self._fanout.repo_finished(repo, outcome)

    def cancel(self, reason: str) -> None:
        self._fanout.cancel(reason)

    def finish(self) -> FanoutSnapshot:
        return self._fanout.finish()

    def snapshot(self) -> FanoutSnapshot:
        return self._fanout.snapshot()

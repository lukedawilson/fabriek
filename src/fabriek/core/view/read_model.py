"""Read-only payload assembly for the existing local UI (unit-7).

The view model reads injected run and fanout snapshots and returns the payload
shapes the current pages already consume. It never renders markup, serves HTTP,
mutates a run or fanout, or computes reporting metrics.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Protocol, TypedDict

from fabriek.core.fanout import FanoutSnapshot
from fabriek.core.run import RunSnapshot


class ViewPayload(TypedDict, total=False):
    shape: str
    error: str
    run: dict
    fanout: dict
    runs: list
    stats: dict


class RunViewSource(Protocol):
    def load(self, run_id: str) -> RunSnapshot | None: ...


class FanoutViewSource(Protocol):
    def snapshot(self) -> FanoutSnapshot | None: ...


HistorySource = Callable[[Mapping], Sequence[dict] | Mapping]
StatsSource = Callable[[Mapping], Mapping]
RunDetailSource = Callable[[str], Mapping | None]


def _missing(kind: str, identity: str | None) -> ViewPayload:
    payload: ViewPayload = {"error": f"{kind} not found"}
    if identity is not None:
        payload["shape"] = kind
    return payload


class ViewReadModel:
    """Assemble existing payloads from injected sources. Read-only."""

    def __init__(self, *, run_source: RunViewSource | None = None,
                 fanout_source: FanoutViewSource | None = None,
                 history_source: HistorySource | None = None,
                 stats_source: StatsSource | None = None,
                 run_detail_source: RunDetailSource | None = None) -> None:
        self._run_source = run_source
        self._fanout_source = fanout_source
        self._history_source = history_source
        self._stats_source = stats_source
        self._run_detail_source = run_detail_source

    def run_page(self, run_id: str) -> ViewPayload:
        snapshot = None if self._run_source is None else \
            self._run_source.load(run_id)
        if snapshot is None:
            return _missing("run", run_id)
        return {"shape": "run", "run": self._run_payload(snapshot)}

    @staticmethod
    def _run_payload(snapshot: RunSnapshot) -> dict:
        return {
            "run_id": snapshot.run_id,
            "subject": snapshot.subject,
            "status": snapshot.status.value,
            "attempt": snapshot.attempt,
            "max_attempts": snapshot.max_attempts,
            "steps": [r.to_dict() for r in snapshot.step_results],
            "verdicts": dict(snapshot.verdicts),
            "artifacts": dict(snapshot.artifacts),
            "notes": list(snapshot.notes),
            "failure_class": snapshot.failure_class,
            "failed_step": snapshot.failed_step,
            "outcome": snapshot.outcome,
            "started_at": snapshot.started_at,
            "finished_at": snapshot.finished_at,
        }

    def fanout_page(self) -> ViewPayload:
        snapshot = None if self._fanout_source is None else \
            self._fanout_source.snapshot()
        if snapshot is None:
            return _missing("fanout", None)
        return {"shape": "fanout", "fanout": {
            "fanout_id": snapshot.fanout_id,
            "backend_name": snapshot.backend_name,
            "state": snapshot.state.value,
            "interrupted": snapshot.interrupted,
            "outcome": None if snapshot.outcome is None
            else snapshot.outcome.value,
            "counts": dict(snapshot.counts),
            "rows": [dict(row) for row in snapshot.rows],
            "started_at": snapshot.started_at,
            "finished_at": snapshot.finished_at,
            "exit_code": snapshot.exit_code,
        }}

    def history_page(self, filters: Mapping | None = None) -> ViewPayload:
        """The run list as an iterable record sequence.

        The existing history payload already carries its records under
        ``records``; a source that supplies the bare sequence keeps working.
        """
        if self._history_source is None:
            return _missing("history", None)
        payload = self._history_source(filters or {})
        rows = payload["records"] if isinstance(payload, Mapping) else payload
        runs = [dict(row) for row in rows]
        return {"shape": "history", "runs": runs}

    def stats_page(self, filters: Mapping | None = None) -> ViewPayload:
        if self._stats_source is None:
            return _missing("stats", None)
        return {"shape": "stats",
                "stats": dict(self._stats_source(filters or {}))}

    def fanout_data(self) -> object | None:
        """The raw fanout snapshot the landing page route serves.

        The fanout progress store already produces the existing page shape;
        this passthrough keeps that contract while routing the read through
        the read model.
        """
        if self._fanout_source is None:
            return None
        return self._fanout_source.snapshot()

    def history_data(self, filters: Mapping | None = None) -> object | None:
        if self._history_source is None:
            return None
        return self._history_source(filters or {})

    def stats_data(self, filters: Mapping | None = None) -> object | None:
        if self._stats_source is None:
            return None
        return self._stats_source(filters or {})

    def run_detail(self, run_id: str) -> object | None:
        if self._run_detail_source is None:
            return None
        return self._run_detail_source(run_id)

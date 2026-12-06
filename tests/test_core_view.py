"""Unit-7: read-only view model payload stability."""

from __future__ import annotations

from pathlib import Path

from fabriek.core.backend import BackendResult
from fabriek.core.fanout import Fanout, FanoutEntry
from fabriek.core.run import Run, StepOutcome
from fabriek.core.view import ViewReadModel


class _RunSource:
    def __init__(self, snapshots):
        self.snapshots = snapshots
        self.reads = 0

    def load(self, run_id):
        self.reads += 1
        return self.snapshots.get(run_id)


class _FanoutSource:
    def __init__(self, snapshot):
        self._snapshot = snapshot

    def snapshot(self):
        return self._snapshot


def _run_snapshot():
    run = Run.start("subj", "pipe", 3, run_id="r1")
    attempt = run.begin_step("test")
    attempt.complete(BackendResult(exit_code=0, backend_name="host"),
                     StepOutcome.PASSED)
    run.record_step_result(attempt)
    run.record_verdict("test", "pass")
    run.succeed()
    return run.snapshot()


def test_run_page_payload_shape_and_stability():
    source = _RunSource({"r1": _run_snapshot()})
    model = ViewReadModel(run_source=source)
    first = model.run_page("r1")
    second = model.run_page("r1")
    assert first == second
    assert first["shape"] == "run"
    body = first["run"]
    assert body["status"] == "SUCCEEDED"
    assert body["steps"][0]["step_name"] == "test"
    assert body["verdicts"] == {"test": "pass"}


def test_missing_run_returns_error_shape_and_does_not_fabricate():
    model = ViewReadModel(run_source=_RunSource({}))
    payload = model.run_page("absent")
    assert "error" in payload and "run" not in payload


def test_fanout_page_reads_snapshot():
    entry = FanoutEntry(repo="r", slug="a")
    entry.state = entry.state.PASSED
    fanout = Fanout.plan([entry], "container", fanout_id="f1")
    fanout.repo_finished("r", "success")
    snapshot = fanout.finish()
    model = ViewReadModel(fanout_source=_FanoutSource(snapshot))
    payload = model.fanout_page()
    assert payload["fanout"]["fanout_id"] == "f1"
    assert payload["fanout"]["rows"][0]["repo"] == "r"
    assert payload["fanout"]["exit_code"] == 0


def test_history_and_stats_delegate_without_computing_metrics():
    def history(filters):
        return [{"run_id": filters.get("run", "all")}]

    def stats(filters):
        return {"provided": True}

    model = ViewReadModel(history_source=history, stats_source=stats)
    assert model.history_page({"run": "r9"})["runs"] == [{"run_id": "r9"}]
    assert model.stats_page({})["stats"] == {"provided": True}


def test_build_view_model_history_page_is_a_record_sequence(tmp_path):
    import shutil

    from fabriek.viz.runs_view import build_view_model

    source = Path(__file__).resolve().parent / "fixtures" / "unit12" / "runs"
    runs = tmp_path / "runs"
    shutil.copytree(source, runs)
    model = build_view_model(runs_root=str(runs))
    payload = model.history_page()
    assert payload["shape"] == "history"
    assert isinstance(payload["runs"], list) and payload["runs"]
    assert all(isinstance(row, dict) for row in payload["runs"])
    data = model.history_data()
    assert isinstance(data, dict)
    assert payload["runs"] == data["records"]


def test_absent_sources_yield_error_shapes():
    model = ViewReadModel()
    assert "error" in model.fanout_page()
    assert "error" in model.history_page()
    assert "error" in model.stats_page()


def test_view_is_read_only(monkeypatch):
    source = _RunSource({"r1": _run_snapshot()})
    model = ViewReadModel(run_source=source)
    before = source.snapshots["r1"]
    model.run_page("r1")
    assert source.snapshots["r1"] is before


def test_view_payload_carries_new_step_result_fields_without_raw_output():
    run = Run.start("subj", "pipe", 3, run_id="r1")
    attempt = run.begin_step("test", is_replay=True)
    attempt.complete(BackendResult(exit_code=0, stdout="SECRET-STDOUT",
                                   stderr="SECRET-STDERR", duration_seconds=1.2,
                                   wrote_workspace=True, backend_name="peer"),
                     StepOutcome.PASSED)
    run.record_step_result(attempt)
    run.succeed()
    model = ViewReadModel(run_source=_RunSource({"r1": run.snapshot()}))
    payload = model.run_page("r1")
    step = payload["run"]["steps"][0]
    assert step["invocation_no"] == 1 and step["is_replay"] is True
    assert step["duration_seconds"] == 1.2 and step["wrote_workspace"] is True
    assert "SECRET-STDOUT" not in repr(payload)
    assert "SECRET-STDERR" not in repr(payload)

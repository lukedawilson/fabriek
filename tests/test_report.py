"""Pure report rendering tests (unit 6, step 6)."""

from __future__ import annotations

import json

from fabriek.cluster.report import (read_audit, render_from_store,
                                    render_report)
from fabriek.cluster.run_store import RunStore, StepState


def _run(**overrides):
    payload = {
        "run_id": "run-1", "pipeline_path": "fabriek/pipeline.yaml",
        "git_ref": "main", "state": "COMPLETED",
        "created_at": "2026-01-01T00:00:00+00:00",
        "completed_at": "2026-01-01T00:01:30+00:00",
        "branch": "loop/fanout/run-1",
    }
    payload.update(overrides)
    return payload


def test_report_contains_summary_steps_and_qa():
    text = render_report(
        run=_run(),
        steps=[
            {"step_name": "dev", "state": "PASSED", "exit_code": 0,
             "attempt": 0},
            {"step_name": "qa", "state": "PASSED", "exit_code": 0,
             "attempt": 1, "gate_verdict": "PASS"},
        ],
        viz_url="http://viz/runs/run-1",
        outstanding=["decide on schema"])
    assert "## fabriek run `run-1`" in text
    assert "Duration: 1m 30s" in text
    assert "| dev | PASSED | 0 | 0 |" in text
    assert "- qa: PASSED (gate: PASS)" in text
    assert "- decide on schema" in text
    assert "http://viz/runs/run-1" in text


def test_report_with_no_steps_and_no_items():
    text = render_report(run=_run(state="FAILED", completed_at=None),
                         steps=[])
    assert "No step results recorded." in text
    assert "None reported." in text
    assert "Duration: unknown" in text


def test_audit_events_are_listed():
    events = [{"event": "step_pod", "pod": "pod-1", "step": "dev",
               "state": "created"}]
    text = render_report(run=_run(), steps=[], audit_events=events)
    assert "### Pod audit" in text
    assert "`pod-1` dev: created" in text


def test_read_audit_skips_blank_lines(tmp_path):
    path = tmp_path / "audit.jsonl"
    path.write_text(json.dumps({"event": "x"}) + "\n\n", encoding="utf-8")
    assert read_audit(path) == [{"event": "x"}]
    assert read_audit(tmp_path / "missing.jsonl") == []
    assert read_audit(None) == []


def test_render_from_store(tmp_path):
    store = RunStore(tmp_path / "runs.sqlite")
    try:
        run = store.submit_run(tenant_id="t", owner_id="o", repo_url="u",
                               git_ref="main")
        store.record_step(run_id=run.run_id, step_name="test",
                          state=StepState.PASSED, exit_code=0)
        from fabriek.cluster.run_store import RunState
        for state in (RunState.CLONING, RunState.PROVISIONING,
                      RunState.READY, RunState.RUNNING, RunState.SYNC_BACK,
                      RunState.COMMIT, RunState.COMPLETED):
            store.transition(run.run_id, state)
        text = render_from_store(store, run.run_id)
        assert run.run_id in text
        assert "| test | PASSED | 0 | 0 |" in text
    finally:
        store.close()

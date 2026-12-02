"""Central viz tests: viewer scoping, cards, and reporting (unit 6, step 7)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

import pytest

from fabriek.cluster.run_store import RunState, RunStore
from fabriek.viz.cluster_views import (ClusterViewData, age, render_landing,
                                       render_per_run, render_reporting,
                                       serve_cluster_viz,
                                       serve_cluster_viz_at, viewer_from)


@pytest.fixture()
def store(tmp_path):
    store = RunStore(tmp_path / "runs.sqlite")
    yield store
    store.close()


def _run(store, owner="o1", repo="https://example.test/a", **fields):
    run = store.submit_run(tenant_id="t", owner_id=owner, repo_url=repo,
                           git_ref="main", **fields)
    return run


def test_viewer_from_headers_and_query():
    class Headers(dict):
        def get(self, key, default=None):
            return super().get(key.lower(), default)

    headers = Headers({"x-fabriek-viewer": "alice"})
    assert viewer_from(headers=headers) == "alice"
    assert viewer_from(query={"viewer": ["bob"]}) == "bob"
    assert viewer_from() == ""


def test_runs_are_scoped_to_the_viewer(store):
    _run(store, owner="o1")
    _run(store, owner="o2")
    data = ClusterViewData(store)
    assert [run.owner_id for run in data.runs_for("o1")] == ["o1"]
    assert data.runs_for("") == []


def test_run_for_rejects_another_owner(store):
    run = _run(store, owner="o1")
    data = ClusterViewData(store)
    assert data.run_for("o1", run.run_id) is not None
    assert data.run_for("o2", run.run_id) is None


def test_landing_renders_cards_and_submit_hint(store):
    run = _run(store, owner="o1")
    html = render_landing("o1", [run])
    assert 'data-testid="run-card"' in html
    assert 'data-testid="submit-hint"' in html
    assert "--cluster" in html
    assert run.run_id in html


def test_per_run_view_has_all_panels(store):
    run = _run(store, owner="o1")
    store.record_step(run_id=run.run_id, step_name="test",
                      state=__import__("fabriek.cluster.run_store",
                                       fromlist=["StepState"]).StepState.PASSED,
                      attempt=2)
    html = render_per_run(viewer_id="o1", run=run,
                          steps=store.steps_for_run(run.run_id),
                          logs=["line one"], lease_held=True,
                          re_adopted=True,
                          gate_verdicts={"test": "PASS"})
    for testid in ("step-timeline", "log-pane", "gate-panel",
                   "sync-back-panel", "retry-badge", "re-adopt-notice"):
        assert f'data-testid="{testid}"' in html
    assert "line one" in html


def test_reporting_aggregates_per_repo(store):
    now = datetime(2026, 1, 10, tzinfo=timezone.utc)
    first = _run(store, owner="o1", repo="https://example.test/a")
    second = _run(store, owner="o1", repo="https://example.test/a")
    store.transition(first.run_id, RunState.COMPLETED)
    store.transition(second.run_id, RunState.FAILED)
    data = ClusterViewData(store)
    rows = data.reporting_rows("o1", days=30, now=now)
    assert len(rows) == 1
    assert rows[0].repo == "https://example.test/a"
    assert rows[0].runs == 2
    assert rows[0].success_rate == 0.5


def test_reporting_window_filter(store):
    run = _run(store, owner="o1")
    old = datetime.now(timezone.utc) - timedelta(days=60)
    store._conn.execute("UPDATE runs SET created_at = ? WHERE run_id = ?",
                        (old.isoformat(), run.run_id))
    store._conn.commit()
    data = ClusterViewData(store)
    assert data.reporting_rows("o1", days=7) == []
    assert len(data.reporting_rows("o1", days=90)) == 1


def test_reporting_html_has_filter_cards_and_drilldown(store):
    run = _run(store, owner="o1")
    data = ClusterViewData(store)
    rows = data.reporting_rows("o1", days=30)
    html = render_reporting(viewer_id="o1", aggregates=rows,
                            runs_by_repo={run.repo_url: [run]})
    assert 'data-testid="time-window-filter"' in html
    assert 'data-testid="repo-aggregate-card"' in html
    assert 'data-testid="drilldown-row"' in html


def test_age_formatting():
    now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    assert age((now - timedelta(seconds=30)).isoformat(), now=now) == "30s"
    assert age((now - timedelta(minutes=5)).isoformat(), now=now) == "5m"
    assert age((now - timedelta(hours=3)).isoformat(), now=now) == "3h"


def test_http_surface_scopes_by_header(store, tmp_path):
    visible = _run(store, owner="o1")
    hidden = _run(store, owner="o2")
    httpd, _thread = serve_cluster_viz(store, 0)
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        request = urllib.request.Request(
            base + "/", headers={"X-Fabriek-Viewer": "o1"})
        with urllib.request.urlopen(request) as response:
            html = response.read().decode()
        assert visible.run_id in html
        assert hidden.run_id not in html
        request = urllib.request.Request(
            base + f"/runs/{hidden.run_id}", headers={"X-Fabriek-Viewer": "o1"})
        with pytest.raises(urllib.error.HTTPError) as excinfo:
            urllib.request.urlopen(request)
        assert excinfo.value.code == 404
        with urllib.request.urlopen(base + "/reporting/data?viewer=o1") as resp:
            assert "aggregates" in json.loads(resp.read())
    finally:
        httpd.shutdown()


def test_cluster_page_loads_vendored_carbon(store):
    run = _run(store, owner="o1")
    html = render_landing("o1", [run])
    assert "/vendor/ui-shell.min.js" in html
    assert "/vendor/data-table.min.js" in html
    assert "cds-theme-zone-g100" in html
    assert "--cds-" in html
    assert 'data-testid="theme-toggle"' in html


def test_vendor_assets_are_served(store):
    import urllib.request

    httpd, _thread = serve_cluster_viz(store, 0)
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        with urllib.request.urlopen(base + "/vendor/tag.min.js") as resp:
            assert resp.status == 200
            assert "javascript" in resp.headers.get("Content-Type", "")
        with pytest.raises(urllib.error.HTTPError) as excinfo:
            urllib.request.urlopen(base + "/vendor/../secret")
        assert excinfo.value.code == 404
    finally:
        httpd.shutdown()


def test_http_per_run_wires_logs_gates_and_readoption(store, tmp_path):
    import urllib.request

    from fabriek.cluster.run_store import StepState

    log_file = tmp_path / "test.log"
    log_file.write_text("pytest says: 3 passed\n", encoding="utf-8")
    audit_file = tmp_path / "audit.jsonl"
    audit_file.write_text(json.dumps({
        "event": "step_pod", "pod": "fabriek-test-x", "step": "test",
        "state": "finished:Succeeded"}) + "\n", encoding="utf-8")
    run = _run(store, owner="o1", overrides={"audit_path": str(audit_file)})
    store.record_step(run_id=run.run_id, step_name="test",
                      state=StepState.PASSED, gate_verdict="PASS",
                      log_ref=str(log_file))
    store.transition(run.run_id, RunState.RUNNING)
    store.claim_run("dead-worker")
    store.transition(run.run_id, RunState.RUNNING, "re-adopted; resuming")

    httpd, _thread = serve_cluster_viz(store, 0)
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        request = urllib.request.Request(
            base + f"/runs/{run.run_id}", headers={"X-Fabriek-Viewer": "o1"})
        with urllib.request.urlopen(request) as response:
            html = response.read().decode()
    finally:
        httpd.shutdown()
    assert "pytest says: 3 passed" in html
    assert "PASS" in html
    assert 'data-testid="re-adopt-notice"' in html


def test_serve_cluster_viz_at_opens_the_store_read_only(tmp_path):
    store = RunStore(tmp_path / "runs.sqlite")
    run = _run(store, owner="o1")
    store.close()

    httpd, _thread = serve_cluster_viz_at(tmp_path / "runs.sqlite", 0)
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        request = urllib.request.Request(
            base + "/", headers={"X-Fabriek-Viewer": "o1"})
        with urllib.request.urlopen(request) as response:
            assert run.run_id in response.read().decode()
    finally:
        httpd.shutdown()


def test_run_logs_reads_the_run_audit_path_without_an_override(
        store, tmp_path, monkeypatch):
    monkeypatch.setenv("FABRIEK_CLUSTER_WORKSPACES", str(tmp_path))
    run = _run(store, owner="o1")
    audit = tmp_path / run.run_id / "audit.jsonl"
    audit.parent.mkdir(parents=True)
    audit.write_text(json.dumps({
        "event": "step_pod", "pod": "fabriek-dev-x", "step": "dev",
        "state": "finished:Succeeded"}) + "\n", encoding="utf-8")

    data = ClusterViewData(store)
    details = data.run_for("o1", run.run_id)
    run_record, steps = details
    lines = data.run_logs(run_record, steps)

    assert any("fabriek-dev-x" in line for line in lines)

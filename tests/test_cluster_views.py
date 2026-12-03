"""Central viz tests: cookie auth, scoping, cards, reporting (plan 074)."""

from __future__ import annotations

import http.client
import json
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import pytest

from fabriek.cluster.auth import Identity, TokenMap
from fabriek.cluster.run_store import RunState, RunStore
from fabriek.viz.cluster_views import (ClusterViewData, age, render_landing,
                                       render_login, render_per_run,
                                       render_reporting, serve_cluster_viz,
                                       serve_cluster_viz_at)

OWNER_1 = Identity("token-o1", "t", "o1", "viewer")
OWNER_2 = Identity("token-o2", "t", "o2", "viewer")
TOKENS = TokenMap({OWNER_1.token: OWNER_1, OWNER_2.token: OWNER_2})


@pytest.fixture()
def store(tmp_path):
    store = RunStore(tmp_path / "runs.sqlite")
    yield store
    store.close()


def _drive(store, run_id, *states):
    for state in states:
        store.transition(run_id, state)


def _run(store, owner="o1", repo="https://example.test/a", **fields):
    return store.submit_run(tenant_id="t", owner_id=owner, repo_url=repo,
                            git_ref="main", **fields)


def _serve(store):
    httpd, _thread = serve_cluster_viz(store, 0, token_map=TOKENS)
    return httpd


def _get(port, path, *, cookie=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    sent = dict(headers or {})
    if cookie:
        sent["Cookie"] = f"fabriek_session={cookie}"
    try:
        conn.request("GET", path, headers=sent)
        response = conn.getresponse()
        body = response.read()
        return response.status, dict(response.getheaders()), body
    finally:
        conn.close()


def test_runs_are_scoped_to_the_viewer(store):
    _run(store, owner="o1")
    _run(store, owner="o2")
    data = ClusterViewData(store)
    assert [run.owner_id for run in data.runs_for(OWNER_1)] == ["o1"]


def test_run_for_rejects_another_owner(store):
    run = _run(store, owner="o1")
    data = ClusterViewData(store)
    assert data.run_for(OWNER_1, run.run_id) is not None
    assert data.run_for(OWNER_2, run.run_id) is None


def test_run_for_rejects_another_tenant_with_the_same_owner(store):
    run = store.submit_run(tenant_id="other", owner_id="o1",
                           repo_url="u", git_ref="main")
    data = ClusterViewData(store)
    assert data.run_for(OWNER_1, run.run_id) is None


def test_landing_renders_cards_and_submit_hint(store):
    run = _run(store, owner="o1")
    html = render_landing("o1", [run])
    assert 'data-testid="run-card"' in html
    assert 'data-testid="submit-hint"' in html
    assert "--cluster" in html
    assert run.run_id in html


def test_login_page_wires_the_vendored_text_input():
    html = render_login()
    assert 'data-testid="login-form"' in html
    assert "<cds-text-input" in html
    assert "/assets/text-input.js" in html
    assert "HttpOnly" not in html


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
                   "sync-back-panel", "retry-badge", "re-adopt-notice",
                   "sync-commit"):
        assert f'data-testid="{testid}"' in html
    assert "line one" in html


def test_per_run_page_wires_the_sse_feed(store):
    run = _run(store, owner="o1")
    html = render_per_run(viewer_id="o1", run=run, steps=[])
    assert "EventSource(" in html
    assert "'/runs/' + encodeURIComponent(runId) + '/events'" in html
    assert run.run_id in html
    assert "source.close()" in html


def test_reporting_aggregates_per_repo(store):
    now = datetime(2026, 1, 10, tzinfo=timezone.utc)
    first = _run(store, owner="o1", repo="https://example.test/a")
    second = _run(store, owner="o1", repo="https://example.test/a")
    _drive(store, first.run_id, RunState.CLONING, RunState.PROVISIONING,
           RunState.READY, RunState.RUNNING, RunState.SYNC_BACK,
           RunState.COMMIT, RunState.COMPLETED)
    store.transition(second.run_id, RunState.FAILED)
    data = ClusterViewData(store)
    rows = data.reporting_rows(OWNER_1, days=30, now=now)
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
    assert data.reporting_rows(OWNER_1, days=7) == []
    assert len(data.reporting_rows(OWNER_1, days=90)) == 1


def test_reporting_html_has_filter_cards_and_drilldown(store):
    run = _run(store, owner="o1")
    data = ClusterViewData(store)
    rows = data.reporting_rows(OWNER_1, days=30)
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


def test_pages_redirect_without_a_cookie(store):
    httpd = _serve(store)
    port = httpd.server_address[1]
    try:
        status, headers, _body = _get(port, "/")
        assert status == 303
        assert headers["Location"] == "/login"
        status, headers, _body = _get(port, "/?viewer=o1")
        assert status == 303
        status, headers, _body = _get(
            port, "/", headers={"X-Fabriek-Viewer": "o1"})
        assert status == 303
    finally:
        httpd.shutdown()


def test_json_routes_require_a_cookie(store):
    httpd = _serve(store)
    port = httpd.server_address[1]
    try:
        assert _get(port, "/runs/data")[0] == 401
        assert _get(port, "/reporting/data?viewer=o1")[0] == 401
    finally:
        httpd.shutdown()


def test_login_and_vendor_render_unauthenticated(store):
    httpd = _serve(store)
    port = httpd.server_address[1]
    try:
        status, _headers, body = _get(port, "/login")
        assert status == 200
        assert b"login-form" in body
        status, _headers, body = _get(port, "/vendor/tag.min.js")
        assert status == 200
    finally:
        httpd.shutdown()


def test_http_surface_scopes_by_cookie(store):
    visible = _run(store, owner="o1")
    hidden = _run(store, owner="o2")
    httpd = _serve(store)
    port = httpd.server_address[1]
    try:
        status, _headers, body = _get(port, "/", cookie=OWNER_1.token)
        html = body.decode()
        assert status == 200
        assert visible.run_id in html
        assert hidden.run_id not in html
        status, _headers, _body = _get(
            port, f"/runs/{hidden.run_id}", cookie=OWNER_1.token)
        assert status == 404
        status, _headers, body = _get(
            port, "/reporting/data", cookie=OWNER_1.token)
        assert status == 200
        assert "aggregates" in json.loads(body)
    finally:
        httpd.shutdown()


def test_cluster_page_loads_vendored_carbon(store):
    run = _run(store, owner="o1")
    html = render_landing("o1", [run])
    assert "/vendor/ui-shell.min.js" in html
    assert "/vendor/data-table.min.js" in html
    assert "/assets/text-input.js" in html
    assert "cds-theme-zone-g100" in html
    assert "--cds-" in html
    assert 'data-testid="theme-toggle"' in html


def test_vendor_assets_are_served(store):
    httpd = _serve(store)
    port = httpd.server_address[1]
    try:
        status, headers, _body = _get(port, "/vendor/tag.min.js")
        assert status == 200
        assert "javascript" in headers.get("Content-Type", "")
        status, _headers, _body = _get(port, "/vendor/../secret")
        assert status == 404
        status, headers, body = _get(port, "/assets/text-input.js")
        assert status == 200
        assert "javascript" in headers.get("Content-Type", "")
        assert b"cds-text-input" in body
        status, _headers, _body = _get(port, "/assets/../secret")
        assert status == 404
    finally:
        httpd.shutdown()


def test_http_per_run_wires_logs_gates_and_readoption(store, tmp_path):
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
    _drive(store, run.run_id, RunState.CLONING, RunState.PROVISIONING,
           RunState.READY, RunState.RUNNING)
    store.claim_run("dead-worker")
    store.transition(run.run_id, RunState.RUNNING, "re-adopted; resuming")

    httpd = _serve(store)
    port = httpd.server_address[1]
    try:
        status, _headers, body = _get(
            port, f"/runs/{run.run_id}", cookie=OWNER_1.token)
    finally:
        httpd.shutdown()
    html = body.decode()
    assert status == 200
    assert "pytest says: 3 passed" in html
    assert "PASS" in html
    assert 'data-testid="re-adopt-notice"' in html


def test_serve_cluster_viz_at_opens_the_store_read_only(tmp_path):
    store = RunStore(tmp_path / "runs.sqlite")
    run = _run(store, owner="o1")
    store.close()

    httpd, _thread = serve_cluster_viz_at(tmp_path / "runs.sqlite", 0,
                                          token_map=TOKENS)
    port = httpd.server_address[1]
    try:
        status, _headers, body = _get(port, "/", cookie=OWNER_1.token)
        assert status == 200
        assert run.run_id in body.decode()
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
    details = data.run_for(OWNER_1, run.run_id)
    run_record, steps = details
    lines = data.run_logs(run_record, steps)

    assert any("fabriek-dev-x" in line for line in lines)


def test_login_post_round_trip_via_http(store):
    httpd = _serve(store)
    port = httpd.server_address[1]
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        body = urlencode({"token": OWNER_1.token})
        conn.request("POST", "/login", body,
                     {"Content-Type": "application/x-www-form-urlencoded"})
        response = conn.getresponse()
        response.read()
        assert response.status == 303
        conn.close()
    finally:
        httpd.shutdown()

def test_views_read_through_the_api_client(tmp_path, monkeypatch):
    import json

    from fabriek.cluster.api import serve_api
    from fabriek.cluster.api_client import RunApiStore
    from fabriek.cluster.run_store import StepState
    from fabriek.cluster.workers import ApiClient

    monkeypatch.setenv("FABRIEK_API_TOKENS", json.dumps(
        {"view-tok": {"tenant_id": "t", "owner_id": "o1"}}))
    real = RunStore(tmp_path / "runs.sqlite")
    run = _run(real, owner="o1")
    real.record_step(run_id=run.run_id, step_name="test",
                     state=StepState.PASSED, gate_verdict="PASS")
    httpd, _thread = serve_api(real, 0)
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        data = ClusterViewData(
            RunApiStore(ApiClient(base, token="view-tok")))
        assert [item.run_id for item in data.runs_for(OWNER_1)] == [run.run_id]
        fetched = data.run_for(OWNER_1, run.run_id)
        assert fetched is not None
        fetched_run, steps = fetched
        assert fetched_run.owner_id == "o1"
        assert [step.step_name for step in steps] == ["test"]
    finally:
        httpd.shutdown()
        real.close()


def test_a_terminal_run_is_not_shown_as_leased(store):
    from fabriek.viz.cluster_views import lease_held

    run = _run(store, owner="o1")
    store.claim_run("worker")
    assert lease_held(store.get_run(run.run_id)) is True
    _drive(store, run.run_id, RunState.CLONING, RunState.PROVISIONING,
           RunState.READY, RunState.RUNNING, RunState.SYNC_BACK,
           RunState.COMMIT, RunState.COMPLETED)
    assert lease_held(store.get_run(run.run_id)) is False
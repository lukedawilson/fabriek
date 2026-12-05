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
    block = dict(fields.pop("overrides", {}) or {})
    block.setdefault("submission_version", 2)
    return store.submit_run(tenant_id="t", owner_id=owner, repo_url=repo,
                            git_ref="main", overrides=block, **fields)


def _serve(store):
    httpd, _thread = serve_cluster_viz(store, 0, token_map=TOKENS)
    return httpd


def _login(port, token):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    body = urlencode({"token": token})
    try:
        conn.request("POST", "/login", body,
                     {"Content-Type": "application/x-www-form-urlencoded"})
        response = conn.getresponse()
        response.read()
        header = response.getheader("Set-Cookie") or ""
    finally:
        conn.close()
    for part in header.split(";"):
        name, _sep, value = part.strip().partition("=")
        if name == "fabriek_session":
            return value
    raise AssertionError("login did not set fabriek_session")


def _get(port, path, *, token=None, cookie=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    sent = dict(headers or {})
    if token:
        cookie = _login(port, token)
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
                           repo_url="u", git_ref="main",
                           overrides={"submission_version": 2})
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


def test_login_page_uses_the_shared_viz_stylesheet_and_layout():
    html = render_login()
    assert ".login-panel" in html
    assert ".login-form" in html
    assert 'class="hdr"' in html
    assert 'class="runs-shell"' in html
    assert 'class="panel login-panel"' in html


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
        status, _headers, body = _get(port, "/", token=OWNER_1.token)
        html = body.decode()
        assert status == 200
        assert visible.run_id in html
        assert hidden.run_id not in html
        status, _headers, _body = _get(
            port, f"/runs/{hidden.run_id}", token=OWNER_1.token)
        assert status == 404
        status, _headers, body = _get(
            port, "/reporting/data", token=OWNER_1.token)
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
    assert 'class="hdr"' in html
    assert 'class="runs-shell"' in html
    assert 'class="run-list"' in html
    assert 'class="panel run-card"' in html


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


def test_http_per_run_wires_logs_gates_and_readoption(store, tmp_path,
                                                       monkeypatch):
    from fabriek.cluster.run_store import StepState

    monkeypatch.setenv("FABRIEK_CLUSTER_WORKSPACES", str(tmp_path))
    run_id = "unit-wire-logs"
    run_dir = tmp_path / run_id
    run_dir.mkdir(parents=True)
    log_file = run_dir / "test.log"
    log_file.write_text("pytest says: 3 passed\n", encoding="utf-8")
    audit_file = run_dir / "audit.jsonl"
    audit_file.write_text(json.dumps({
        "event": "step_pod", "pod": "fabriek-test-x", "step": "test",
        "state": "finished:Succeeded"}) + "\n", encoding="utf-8")
    run = _run(store, owner="o1", run_id=run_id,
               overrides={"audit_path": str(audit_file)})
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
            port, f"/runs/{run.run_id}", token=OWNER_1.token)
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
        status, _headers, body = _get(port, "/", token=OWNER_1.token)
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

def test_reporting_window_is_a_get_form():
    html = render_reporting(viewer_id="o1", aggregates=[])
    assert 'data-testid="window-form"' in html
    assert '<form method="get" action="/reporting"' in html
    assert 'name="window"' in html
    assert 'data-testid="window-apply"' in html
    for days in (7, 30, 90):
        assert f'value="{days}"' in html
    assert 'value="custom"' not in html
    assert ">custom<" not in html


def _age_run(store, run_id, repo, days):
    run = _run(store, owner="o1", repo=repo, run_id=run_id)
    when = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    with store._lock, store._conn:
        store._conn.execute("UPDATE runs SET created_at = ? WHERE run_id = ?",
                            (when, run_id))
        store._conn.commit()
    return run


def test_reporting_route_filters_cards_and_drilldown_together(store):
    recent = _age_run(store, "run-recent", "https://example.test/recent", 1)
    mid = _age_run(store, "run-mid", "https://example.test/mid", 20)
    old = _age_run(store, "run-old", "https://example.test/old", 60)
    httpd = _serve(store)
    port = httpd.server_address[1]
    try:
        status, _headers, body = _get(port, "/reporting",
                                      token=OWNER_1.token)
        html = body.decode()
        assert status == 200
        # The default window shows both recent and 20-day runs.
        assert recent.run_id in html and mid.run_id in html
        assert "https://example.test/recent" in html
        assert "https://example.test/mid" in html
        # The 60-day run is gone from both the cards and the drilldown.
        assert old.run_id not in html
        assert "https://example.test/old" not in html

        status, _headers, body = _get(port, "/reporting?window=7",
                                      token=OWNER_1.token)
        html = body.decode()
        assert recent.run_id in html
        assert mid.run_id not in html
        assert "https://example.test/mid" not in html
    finally:
        httpd.shutdown()


def test_audit_events_ignore_a_path_outside_the_run_workspace(
        store, tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("FABRIEK_CLUSTER_WORKSPACES", str(tmp_path))
    outside = tmp_path.parent / "outside-audit.jsonl"
    outside.write_text(json.dumps({
        "event": "step_pod", "pod": "escaped", "step": "dev",
        "state": "finished:Succeeded"}) + "\n", encoding="utf-8")
    _run(store, owner="o1", run_id="run-a",
         overrides={"audit_path": str(outside)})
    data = ClusterViewData(store)
    with caplog.at_level("WARNING"):
        events = data.audit_events(store.get_run("run-a"))
    assert events == []
    assert "outside the run workspace" in caplog.text


def test_audit_events_ignore_traversal_and_another_runs_dir(
        store, tmp_path, monkeypatch):
    monkeypatch.setenv("FABRIEK_CLUSTER_WORKSPACES", str(tmp_path))
    other = tmp_path / "run-b"
    other.mkdir()
    (other / "audit.jsonl").write_text(json.dumps({
        "event": "step_pod", "pod": "other-run"}) + "\n", encoding="utf-8")
    for run_id, candidate in (("run-a", "../run-b/audit.jsonl"),
                              ("run-c", str(other / "audit.jsonl"))):
        _run(store, owner="o1", run_id=run_id,
             overrides={"audit_path": candidate})
    data = ClusterViewData(store)
    for run_id in ("run-a", "run-c"):
        assert data.audit_events(store.get_run(run_id)) == []


def test_audit_events_ignore_a_symlink_escape(store, tmp_path, monkeypatch):
    monkeypatch.setenv("FABRIEK_CLUSTER_WORKSPACES", str(tmp_path))
    run_dir = tmp_path / "run-sym"
    run_dir.mkdir()
    outside = tmp_path.parent / "outside-symlink.jsonl"
    outside.write_text(json.dumps({"event": "step_pod", "pod": "escape"})
                       + "\n", encoding="utf-8")
    (run_dir / "audit.jsonl").symlink_to(outside)
    _run(store, owner="o1", run_id="run-sym",
         overrides={"audit_path": str(run_dir / "audit.jsonl")})
    data = ClusterViewData(store)
    assert data.audit_events(store.get_run("run-sym")) == []


def test_run_logs_ignore_a_log_ref_outside_the_run_workspace(
        store, tmp_path, monkeypatch, caplog):
    from fabriek.cluster.run_store import StepState

    monkeypatch.setenv("FABRIEK_CLUSTER_WORKSPACES", str(tmp_path))
    outside = tmp_path.parent / "secret.log"
    outside.write_text("SECRET OUTPUT\n", encoding="utf-8")
    _run(store, owner="o1", run_id="run-log")
    store.record_step(run_id="run-log", step_name="dev",
                      state=StepState.PASSED, log_ref=str(outside))
    data = ClusterViewData(store)
    with caplog.at_level("WARNING"):
        lines = data.run_logs(store.get_run("run-log"),
                              store.steps_for_run("run-log"))
    assert lines == []
    assert "outside the run workspace" in caplog.text


def test_run_logs_read_a_contained_log_ref(store, tmp_path, monkeypatch):
    from fabriek.cluster.run_store import StepState

    monkeypatch.setenv("FABRIEK_CLUSTER_WORKSPACES", str(tmp_path))
    run_dir = tmp_path / "run-inside"
    run_dir.mkdir()
    log = run_dir / "dev.log"
    log.write_text("inside the run\n", encoding="utf-8")
    _run(store, owner="o1", run_id="run-inside")
    store.record_step(run_id="run-inside", step_name="dev",
                      state=StepState.PASSED, log_ref=str(log))
    data = ClusterViewData(store)
    assert data.run_logs(store.get_run("run-inside"),
                         store.steps_for_run("run-inside")) == [
        "inside the run"]


def test_snapshot_lease_is_terminal_aware(store):
    running = _run(store, owner="o1", run_id="run-running")
    store.claim_run("worker-x")
    done = _run(store, owner="o1", run_id="run-done")
    store.claim_run("worker-y")
    _drive(store, "run-done", RunState.CLONING, RunState.PROVISIONING,
           RunState.READY, RunState.RUNNING, RunState.SYNC_BACK,
           RunState.COMMIT, RunState.COMPLETED)
    data = ClusterViewData(store)
    live = data.run_snapshot(OWNER_1, running.run_id)
    assert live["lease"] == {"held": True, "worker_id": "worker-x"}
    terminal = data.run_snapshot(OWNER_1, done.run_id)
    assert terminal["lease"] == {"held": False, "worker_id": None}


class _StatusClient:
    def __init__(self, status):
        self.status = status

    def get_run(self, run_id):
        from fabriek.cluster.workers import ApiClientError
        raise ApiClientError(f"GET /runs/{run_id} failed with {self.status}",
                             status=self.status)


def test_run_api_store_classifies_404_by_status_not_text():
    from fabriek.cluster.api_client import RunApiStore
    from fabriek.cluster.workers import (ApiClientError,
                                         ApiClientTransportError)

    assert RunApiStore(_StatusClient(404)).get_run("run-404") is None
    for status in (401, 403, 500):
        with pytest.raises(ApiClientError) as excinfo:
            RunApiStore(_StatusClient(status)).get_run("run-404")
        assert excinfo.value.status == status
    with pytest.raises(ApiClientTransportError):
        class _Transport:
            def get_run(self, run_id):
                raise ApiClientTransportError("boom", maybe_sent=False)
        RunApiStore(_Transport()).get_run("run-404")


def test_deployed_viz_forwards_each_viewers_own_bearer():
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from fabriek.cluster.auth import TokenMap
    from fabriek.viz.cluster_views import serve_cluster_viz_api

    seen: list[str] = []

    class Recorder(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            seen.append(self.headers.get("Authorization", ""))
            body = json.dumps({"runs": []}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    api = ThreadingHTTPServer(("127.0.0.1", 0), Recorder)
    threading.Thread(target=api.serve_forever, daemon=True).start()
    api_url = f"http://127.0.0.1:{api.server_address[1]}"
    try:
        httpd, _thread = serve_cluster_viz_api(api_url, 0, token_map=TOKENS)
        try:
            for viewer in (OWNER_1, OWNER_2):
                status, _headers, _body = _get(
                    httpd.server_address[1], "/runs/data",
                    token=viewer.token)
                assert status == 200
            assert f"Bearer {OWNER_1.token}" in seen
            assert f"Bearer {OWNER_2.token}" in seen
        finally:
            httpd.shutdown()
    finally:
        api.shutdown()


def test_vendor_route_rejects_long_hyphen_name_without_backtracking(store):
    httpd = _serve(store)
    port = httpd.server_address[1]
    try:
        status, _headers, _body = _get(
            port, "/vendor/" + "a" * 500 + ".js")
        assert status == 404
    finally:
        httpd.shutdown()


def test_vendor_route_missing_manifest_is_404(store, tmp_path, monkeypatch):
    from fabriek.viz import cluster_views
    from fabriek.viz import server as viz_server

    monkeypatch.setattr(cluster_views, "_VENDOR_DIR", str(tmp_path))
    monkeypatch.setattr(viz_server, "_VENDOR_DIR", str(tmp_path))

    def missing():
        raise OSError("no manifest")

    monkeypatch.setattr(cluster_views, "_vendor_files", missing)
    httpd = _serve(store)
    port = httpd.server_address[1]
    try:
        status, _headers, _body = _get(port, "/vendor/ui-shell.min.js")
        assert status == 404
    finally:
        httpd.shutdown()


def test_vendor_route_file_present_but_not_in_manifest_is_404(
        store, tmp_path, monkeypatch):
    from fabriek.viz import cluster_views
    from fabriek.viz import server as viz_server

    (tmp_path / "stray.js").write_text("x", encoding="ascii")
    (tmp_path / "ui-shell.min.js").write_text("served", encoding="ascii")
    monkeypatch.setattr(cluster_views, "_VENDOR_DIR", str(tmp_path))
    monkeypatch.setattr(viz_server, "_VENDOR_DIR", str(tmp_path))
    monkeypatch.setattr(cluster_views, "_vendor_files",
                        lambda: {"ui-shell.min.js": {"bytes": 6}})
    httpd = _serve(store)
    port = httpd.server_address[1]
    try:
        status, _headers, _body = _get(port, "/vendor/stray.js")
        assert status == 404
        status, headers, body = _get(port, "/vendor/ui-shell.min.js")
        assert status == 200
        assert "javascript" in headers.get("Content-Type", "")
        assert body == b"served"
    finally:
        httpd.shutdown()

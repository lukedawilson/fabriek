"""Retention passes: direct store mode and API-writer mode (unit 6, ID-9)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from fabriek.cluster.api import serve_api
from fabriek.cluster.auth import Identity, TokenMap
from fabriek.cluster.retention import (apply_retention,
                                       apply_retention_via_api)
from fabriek.cluster.run_store import RunState, RunStore

RETENTION = Identity("retention", "t", "", "retention")
TOKENS = TokenMap({RETENTION.token: RETENTION})


@pytest.fixture()
def server(tmp_path):
    store = RunStore(tmp_path / "runs.sqlite")
    httpd, _thread = serve_api(store, 0, token_map=TOKENS)
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    yield store, base
    httpd.shutdown()
    store.close()


def _completed(store, *, age_days=0, legacy=False):
    overrides = {} if legacy else {"submission_version": 2}
    run = store.submit_run(tenant_id="t", owner_id="o", repo_url="u",
                           git_ref="main", overrides=overrides)
    for state in (RunState.CLONING, RunState.PROVISIONING, RunState.READY,
                  RunState.RUNNING, RunState.SYNC_BACK, RunState.COMMIT,
                  RunState.COMPLETED):
        store.transition(run.run_id, state)
    when = (datetime.now(timezone.utc) - timedelta(days=age_days)).isoformat()
    with store._lock, store._conn:
        store._conn.execute(
            "UPDATE runs SET completed_at = ? WHERE run_id = ?",
            (when, run.run_id))
    return run


def test_direct_retention_collects_a_marked_legacy_row_and_keeps_a_fresh_row(tmp_path):
    store = RunStore(tmp_path / "runs.sqlite")
    old = _completed(store, age_days=45, legacy=True)
    store.mark_legacy_resources_retired([old.run_id])
    fresh = _completed(store, age_days=1)
    removed = apply_retention(store, days=30)
    assert removed == [old.run_id]
    assert store.get_run(old.run_id) is None
    assert store.get_run(fresh.run_id) is not None
    store.close()


def test_direct_retention_refuses_a_current_version_2_row(tmp_path):
    store = RunStore(tmp_path / "runs.sqlite")
    old = _completed(store, age_days=45)
    removed = apply_retention(store, days=30)
    assert removed == []
    assert store.get_run(old.run_id) is not None
    store.close()


def test_api_retention_deletes_through_the_submission_api(server):
    store, base = server
    old = _completed(store, age_days=45)
    fresh = _completed(store, age_days=1)
    removed = apply_retention_via_api(base, token=RETENTION.token, days=30)
    assert removed == [old.run_id]
    assert store.get_run(old.run_id) is None
    assert store.get_run(fresh.run_id) is not None


def test_api_retention_cleans_cluster_resources_before_deleting_rows(server):
    store, base = server
    old = _completed(store, age_days=45)
    fresh = _completed(store, age_days=1)
    cleaned: list[str] = []
    removed = apply_retention_via_api(
        base, token=RETENTION.token, days=30,
        cleanup=lambda run: cleaned.append(run["run_id"]))
    assert cleaned == [old.run_id]
    assert removed == [old.run_id]


def test_api_retention_leaves_rows_when_cleanup_fails(server):
    store, base = server
    old = _completed(store, age_days=45)

    def boom(_run):
        raise RuntimeError("namespace still terminating")

    removed = apply_retention_via_api(base, token=RETENTION.token, days=30,
                                      cleanup=boom)
    assert removed == []
    # The run stays discoverable so the next idempotent pass retries cleanup.
    assert store.get_run(old.run_id) is not None


def test_cleanup_run_resources_drains_kubernetes_then_removes_workspace(
        tmp_path, monkeypatch):
    from fabriek.cluster.workers import cleanup_run_resources

    monkeypatch.setenv("FABRIEK_CLUSTER_WORKSPACES", str(tmp_path))
    run = {"run_id": "run-1", "overrides": {"submission_version": 2}}
    workspace = tmp_path / "run-1"
    (workspace / "repo").mkdir(parents=True)
    (workspace / "audit.jsonl").write_text("{}\n", encoding="utf-8")
    calls: list[str] = []

    class Backend:
        def cleanup_run(self):
            calls.append("cleanup")

        def destroy(self):
            calls.append("destroy")

    cleanup_run_resources(run, backend_factory=lambda _run: Backend())

    assert calls == ["cleanup", "destroy"]
    assert not workspace.exists()


def test_api_retention_sends_the_token(server):
    from fabriek.cluster.workers import ApiClientError

    store, base = server
    _completed(store, age_days=45)
    with pytest.raises(ApiClientError):
        apply_retention_via_api(base, token="wrong", days=30)

def test_cleanup_runs_before_the_store_row_is_deleted(server):
    store, base = server
    old = _completed(store, age_days=45)

    def cleanup(run):
        assert store.get_run(run["run_id"]) is not None

    removed = apply_retention_via_api(base, days=30, cleanup=cleanup,
                             token=RETENTION.token)
    assert removed == [old.run_id]
    assert store.get_run(old.run_id) is None


def test_deployed_retention_requires_its_api_token(monkeypatch):
    import sys

    from fabriek.cluster.retention import _main

    monkeypatch.setenv("FABRIEK_API_URL", "http://api")
    monkeypatch.delenv("FABRIEK_API_TOKEN", raising=False)
    monkeypatch.setattr(sys, "argv", ["retention"])
    with pytest.raises(SystemExit, match="FABRIEK_API_TOKEN"):
        _main()

def test_api_retention_client_retries_a_refused_connection(server,
                                                           monkeypatch):
    import urllib.error

    from fabriek.cluster import workers

    store, base = server
    old = _completed(store, age_days=45)
    real_urlopen = workers.urllib.request.urlopen
    calls: list = []

    def flaky(request, timeout=None):
        calls.append(request)
        if len(calls) == 1:
            raise urllib.error.URLError(ConnectionRefusedError())
        return real_urlopen(request, timeout=timeout)

    monkeypatch.setattr(workers.urllib.request, "urlopen", flaky)
    monkeypatch.setattr(workers.time, "sleep", lambda _seconds: None)
    removed = apply_retention_via_api(base, token=RETENTION.token, days=30)
    assert len(calls) >= 2
    assert removed == [old.run_id]


def _capture_retention_token(monkeypatch, argv):
    import sys

    from fabriek.cluster import retention

    captured: dict[str, str] = {}

    def fake(base, *, days, cleanup=None, token=None):
        captured["token"] = token
        return []

    monkeypatch.setattr(retention, "apply_retention_via_api", fake)
    monkeypatch.setenv("FABRIEK_API_URL", "http://api")
    monkeypatch.setattr(sys, "argv", ["retention", *argv])
    retention._main()
    return captured


def test_retention_explicit_token_wins_over_the_environment(monkeypatch):
    monkeypatch.setenv("FABRIEK_API_TOKEN", "env-token")
    captured = _capture_retention_token(monkeypatch, ["--api-token", "flag"])
    assert captured["token"] == "flag"


def test_retention_environment_token_is_the_parser_default(monkeypatch):
    monkeypatch.setenv("FABRIEK_API_TOKEN", "env-token")
    captured = _capture_retention_token(monkeypatch, [])
    assert captured["token"] == "env-token"


def test_direct_retention_preserves_an_unmarked_legacy_row(tmp_path):
    store = RunStore(tmp_path / "runs.sqlite")
    old = _completed(store, age_days=45, legacy=True)
    removed = apply_retention(store, days=30)
    assert removed == []
    assert store.get_run(old.run_id) is not None
    store.close()


def test_direct_retention_collects_a_marked_legacy_row(tmp_path):
    store = RunStore(tmp_path / "runs.sqlite")
    old = _completed(store, age_days=45, legacy=True)
    store.mark_legacy_resources_retired([old.run_id])
    marked = store.get_run(old.run_id)
    assert marked.overrides["legacy_resources_retired"] is True
    removed = apply_retention(store, days=30)
    assert removed == [old.run_id]
    assert store.get_run(old.run_id) is None
    store.close()


def test_api_retention_preserves_an_unmarked_legacy_row(server):
    store, base = server
    old = _completed(store, age_days=45, legacy=True)
    cleaned: list[str] = []
    removed = apply_retention_via_api(
        base, token=RETENTION.token, days=30,
        cleanup=lambda run: cleaned.append(run["run_id"]))
    assert removed == []
    assert cleaned == []
    assert store.get_run(old.run_id) is not None


def test_api_retention_collects_a_marked_legacy_row(server):
    store, base = server
    old = _completed(store, age_days=45, legacy=True)
    store.mark_legacy_resources_retired([old.run_id])
    removed = apply_retention_via_api(base, token=RETENTION.token, days=30)
    assert removed == [old.run_id]
    assert store.get_run(old.run_id) is None


def test_operator_marker_refuses_a_current_version_2_row(tmp_path):
    from fabriek.cluster.run_store import StoreError

    store = RunStore(tmp_path / "runs.sqlite")
    modern = _completed(store, age_days=45)
    with pytest.raises(StoreError, match="legacy row"):
        store.mark_legacy_resources_retired([modern.run_id])
    store.close()


def test_operator_marker_preserves_existing_overrides(tmp_path):
    store = RunStore(tmp_path / "runs.sqlite")
    run = store.submit_run(tenant_id="t", owner_id="o", repo_url="u",
                           git_ref="main",
                           overrides={"slug": "keep-me", "entry": "unit 1"})
    store.mark_legacy_resources_retired([run.run_id])
    marked = store.get_run(run.run_id)
    assert marked.overrides["slug"] == "keep-me"
    assert marked.overrides["entry"] == "unit 1"
    assert marked.overrides["legacy_resources_retired"] is True
    store.close()


def test_direct_store_marker_command_marks_only_named_runs(tmp_path,
                                                           monkeypatch):
    import sys

    from fabriek.cluster.retention import _main

    path = tmp_path / "runs.sqlite"
    store = RunStore(path)
    old = _completed(store, age_days=45, legacy=True)
    other = _completed(store, age_days=45, legacy=True)
    store.close()
    monkeypatch.delenv("FABRIEK_API_URL", raising=False)
    monkeypatch.setattr(sys, "argv", [
        "retention", "--store", str(path),
        "--mark-legacy-retired", old.run_id])
    assert _main() == 0
    reopened = RunStore(path)
    assert reopened.get_run(old.run_id).overrides[
        "legacy_resources_retired"] is True
    assert "legacy_resources_retired" not in reopened.get_run(
        other.run_id).overrides
    reopened.close()

"""Submission API contract against a real loopback server (unit 6, step 4)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import urllib.error
import urllib.request

import pytest

from fabriek.cluster.api import serve_api
from fabriek.cluster.auth import Identity, TokenMap
from fabriek.cluster.run_store import RunState, RunStore

VIEWER = Identity("viewer", "t", "o", "viewer")
WORKER = Identity("worker", "t", "", "worker")
RETENTION = Identity("retention", "t", "", "retention")
TOKENS = TokenMap({identity.token: identity
                   for identity in (VIEWER, WORKER, RETENTION)})


@pytest.fixture()
def server(tmp_path):
    store = RunStore(tmp_path / "runs.sqlite")
    httpd, thread = serve_api(store, 0, token_map=TOKENS)
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    yield store, base
    httpd.shutdown()
    store.close()


def _call(base, method, path, body=None, headers=None,
           token=None):
    data = json.dumps(body).encode() if body is not None else None
    merged_headers = {"Content-Type": "application/json"}
    merged_headers.update(headers or {})
    if token:
        merged_headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(base + path, data=data, method=method,
                                     headers=merged_headers)
    with urllib.request.urlopen(request) as response:
        return response.status, json.loads(response.read().decode())


def _post(base, path, body, token=None):
    return _call(base, "POST", path, body, token=token)


def _run_body(**extra):
    body = {"repo_url": "https://example.test/repo.git", "git_ref": "main",
            "overrides": {"submission_version": 1,
                          "pipeline_relpath": "fabriek/pipeline.yaml"}}
    body.update(extra)
    return body


def test_health(server):
    _, base = server
    assert _call(base, "GET", "/health") == (200, {"status": "ok"})


def test_submit_claim_and_complete(server):
    store, base = server
    status, run = _post(base, "/runs", _run_body(), token=VIEWER.token)
    assert status == 201
    assert (run["tenant_id"], run["owner_id"]) == ("t", "o")
    assert run["state"] == "SUBMITTED"
    _, claimed = _post(base, "/runs/claim", {"worker_id": "w1"},
                       token=WORKER.token)
    assert claimed["run"]["worker_id"] == "w1"
    _, same = _post(base, "/runs/claim", {"worker_id": "w2"},
                    token=WORKER.token)
    assert same["run"] is None
    for state in ("CLONING", "PROVISIONING", "READY", "RUNNING"):
        _, updated = _post(base, f"/runs/{run['run_id']}/state",
                           {"state": state, "detail": "go"},
                           token=WORKER.token)
    assert updated["state"] == "RUNNING"
    _, step = _post(base, f"/runs/{run['run_id']}/steps", {
        "step_name": "test", "state": "PASSED", "exit_code": 0},
        token=WORKER.token)
    assert step["state"] == "PASSED"
    _, detail = _call(base, "GET", f"/runs/{run['run_id']}",
                      token=WORKER.token)
    assert detail["run"]["state"] == "RUNNING"
    assert [item["step_name"] for item in detail["steps"]] == ["test"]
    assert [event["state"] for event in detail["events"]] == [
        "SUBMITTED", "SUBMITTED", "CLONING", "PROVISIONING", "READY",
        "RUNNING"]
    assert store.get_run(run["run_id"]).worker_id == "w1"


def test_submit_derives_identity_from_the_token(server):
    _, base = server
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        _post(base, "/runs", _run_body(tenant_id="other"),
                              token=VIEWER.token)
    assert excinfo.value.code == 403
    _, run = _post(base, "/runs", _run_body(), token=VIEWER.token)
    assert run["tenant_id"] == "t"
    assert run["owner_id"] == "o"


def test_unknown_run_is_404(server):
    _, base = server
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        _call(base, "GET", "/runs/missing", token=WORKER.token)
    assert excinfo.value.code == 404


def test_cancel_and_delete(server):
    store, base = server
    _, run = _post(base, "/runs", _run_body(), token=VIEWER.token)
    _, cancelled = _post(base, f"/runs/{run['run_id']}/cancel", {},
                         token=VIEWER.token)
    assert cancelled["state"] == "CANCELLED"
    status, deleted = _call(base, "DELETE", f"/runs/{run['run_id']}",
                            token=RETENTION.token)
    assert (status, deleted) == (200, {"deleted": True})
    assert store.get_run(run["run_id"]) is None


def test_list_is_scoped_to_the_token(server):
    store, base = server
    store.submit_run(tenant_id="t", owner_id="o", repo_url="https://example.test/repo.git", git_ref="main")
    store.submit_run(tenant_id="t", owner_id="other", repo_url="https://example.test/repo.git",
                     git_ref="main")
    _, payload = _call(base, "GET", "/runs", token=VIEWER.token)
    assert len(payload["runs"]) == 1
    assert payload["runs"][0]["owner_id"] == "o"


def test_autoscale_hook_sees_pending_depth(server):
    depths: list[int] = []
    store = server[0]
    httpd, _thread = serve_api(store, 0, autoscale=depths.append,
                               token_map=TOKENS)
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        _post(base, "/runs", _run_body(), token=VIEWER.token)
        assert depths[-1] == 1
    finally:
        httpd.shutdown()


def test_heartbeat_returns_conflict_for_wrong_worker(server):
    _, base = server
    _, run = _post(base, "/runs", _run_body(), token=VIEWER.token)
    _post(base, "/runs/claim", {"worker_id": "w1"}, token=WORKER.token)
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        _post(base, f"/runs/{run['run_id']}/heartbeat", {"worker_id": "w2"},
              token=WORKER.token)
    assert excinfo.value.code == 409


def test_state_machine_lists_only_known_states(server):
    _, base = server
    _, run = _post(base, "/runs", _run_body(), token=VIEWER.token)
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        _post(base, f"/runs/{run['run_id']}/state", {"state": "NOPE"},
              token=WORKER.token)
    assert excinfo.value.code == 400


def test_run_state_enum_covers_the_lifecycle(server):
    assert [state.value for state in RunState][:6] == [
        "SUBMITTED", "CLONING", "PROVISIONING", "READY", "RUNNING",
        "SYNC_BACK"]


def test_replica_count_stepped_by_pending_depth_and_clamped():
    from fabriek.cluster.api import replica_count
    assert replica_count(0) == 1
    assert replica_count(3) == 4
    assert replica_count(100) == 30
    assert replica_count(0, min_replicas=2, max_replicas=10) == 2
    assert replica_count(50, min_replicas=2, max_replicas=10) == 10


def test_deployment_autoscaler_maps_depth_to_patched_replicas():
    from fabriek.cluster.api import deployment_autoscaler
    patched = []
    autoscale = deployment_autoscaler(
        namespace="fabriek-system", deployment="fabriek-workers",
        min_replicas=1, max_replicas=30,
        patcher=lambda ns, name, replicas: patched.append(
            (ns, name, replicas)))
    autoscale(0)
    autoscale(4)
    autoscale(999)
    assert patched == [("fabriek-system", "fabriek-workers", 1),
                       ("fabriek-system", "fabriek-workers", 5),
                       ("fabriek-system", "fabriek-workers", 30)]


def test_autoscaler_from_env_is_absent_without_a_deployment(monkeypatch):
    from fabriek.cluster.api import autoscaler_from_env
    monkeypatch.delenv("FABRIEK_WORKER_DEPLOYMENT", raising=False)
    assert autoscaler_from_env() is None


def test_autoscaler_from_env_reads_the_deployment_name(monkeypatch):
    from fabriek.cluster.api import autoscaler_from_env
    monkeypatch.setenv("FABRIEK_WORKER_DEPLOYMENT", "fabriek-workers")
    monkeypatch.setenv("FABRIEK_WORKER_NAMESPACE", "fabriek-system")
    assert callable(autoscaler_from_env())


def _readline_within(stream, seconds):
    """Read one line from a pipe with a bound; None when nothing arrives.

    A readiness probe must never block forever on a child's stdout (see the
    qa.agent.md service-probe rule).
    """
    result: dict = {}

    def read() -> None:
        result["line"] = stream.readline()

    thread = threading.Thread(target=read, daemon=True)
    thread.start()
    thread.join(seconds)
    return result.get("line")


def test_startup_banner_is_flushed_and_readable_from_a_pipe(tmp_path):
    """The API's banner must arrive on a piped stdout while it still runs.

    With block buffering, `readline()` on the pipe only returns at process
    exit, which deadlocked the 074 qa probe: the server was already serving
    but the probe waited forever for the line.
    """
    env = os.environ.copy()
    env["FABRIEK_RUN_STORE"] = str(tmp_path / "runs.sqlite")
    env["FABRIEK_API_PORT"] = "0"
    env["FABRIEK_BIND_HOST"] = "127.0.0.1"
    env["FABRIEK_API_TOKENS"] = json.dumps(
        {"probe-token": {"tenant_id": "t", "owner_id": "o"}})
    proc = subprocess.Popen(
        [sys.executable, "-m", "fabriek.cluster.api"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        text=True,
    )
    try:
        line = _readline_within(proc.stdout, 5)
        assert line is not None, "no banner line within 5s: stdout not flushed"
        assert line.startswith("submission API on"), f"unexpected banner: {line!r}"
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_invalid_run_ids_are_rejected(server):
    _, base = server
    for bad in ("..", "a/b", "/absolute", "x" * 52, "trailing-"):
        with pytest.raises(urllib.error.HTTPError) as excinfo:
            _post(base, "/runs", _run_body(tenant_id="t", owner_id="o",
                                             run_id=bad),
                  token=VIEWER.token)
        assert excinfo.value.code == 400, bad


def test_a_valid_run_id_is_accepted(server):
    _, base = server
    status, run = _post(base, "/runs", _run_body(tenant_id="t", owner_id="o",
                                     run_id="unit-3"), token=VIEWER.token)
    assert status == 201
    assert run["run_id"] == "unit-3"


def test_clear_steps_removes_passed_rows(server):
    store, base = server
    _, run = _post(base, "/runs", _run_body(tenant_id="t", owner_id="o"),
                   token=VIEWER.token)
    for name in ("dev", "test", "review"):
        _post(base, f"/runs/{run['run_id']}/steps", {
            "step_name": name, "state": "PASSED"}, token=WORKER.token)
    status, payload = _call(
        base, "DELETE", f"/runs/{run['run_id']}/steps",
        {"step_names": ["test", "review"]}, token=WORKER.token)
    assert (status, payload) == (200, {"cleared": 2})
    remaining = [step["step_name"] for step in
                 _call(base, "GET", f"/runs/{run['run_id']}/steps",
                       token=WORKER.token)[1]["steps"]]
    assert remaining == ["dev"]


def test_a_stale_fencing_token_is_409(server):
    import time

    store, base = server
    _, run = _post(base, "/runs", _run_body(tenant_id="t", owner_id="o"),
                   token=VIEWER.token)
    _, claimed = _post(base, "/runs/claim", {"worker_id": "w1"},
                       token=WORKER.token)
    stale = claimed["run"]["fencing_token"]
    # Re-adopt through the store to mint a new token.
    store.claim_run("w2", now=time.time() + 100)
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        _post(base, f"/runs/{run['run_id']}/state",
              {"state": "CLONING", "fencing_token": stale},
              token=WORKER.token)
    assert excinfo.value.code == 409


def test_bearer_token_is_required_when_configured(tmp_path):
    store = RunStore(tmp_path / "runs.sqlite")
    httpd, _thread = serve_api(store, 0, token_map=TokenMap(
        {"s3cret": Identity("s3cret", "t", "", "worker")}))
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        # /health is exempt so readiness probes work without a token.
        assert _call(base, "GET", "/health") == (200, {"status": "ok"})
        with pytest.raises(urllib.error.HTTPError) as missing:
            _call(base, "GET", "/runs")
        assert missing.value.code == 401
        with pytest.raises(urllib.error.HTTPError) as invalid:
            _call(base, "GET", "/runs",
                  headers={"Authorization": "Bearer wrong"})
        assert invalid.value.code == 401
        status, payload = _call(base, "GET", "/runs",
                                headers={"Authorization": "Bearer s3cret"})
        assert status == 200
        assert payload["runs"] == []
    finally:
        httpd.shutdown()
        store.close()


def test_post_steps_clear_removes_passed_rows(server):
    _, base = server
    _, run = _post(base, "/runs", _run_body(tenant_id="t", owner_id="o"),
                   token=VIEWER.token)
    for name in ("dev", "test", "review"):
        _post(base, f"/runs/{run['run_id']}/steps", {
            "step_name": name, "state": "PASSED"}, token=WORKER.token)
    status, payload = _post(
        base, f"/runs/{run['run_id']}/steps/clear",
        {"step_names": ["test", "review"]}, token=WORKER.token)
    assert (status, payload) == (200, {"cleared": 2})


BAD_REPO_URLS = [
    "",
    "u",
    "-rf",
    "ssh://example.test/org/repo.git",
    "git@example.test:org/repo.git",
    "http://example.test/org/repo.git",
]


@pytest.mark.parametrize("repo_url", BAD_REPO_URLS)
def test_submit_rejects_a_bad_repo_url(server, repo_url):
    _, base = server
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        _post(base, "/runs", _run_body(repo_url=repo_url), token=VIEWER.token)
    assert excinfo.value.code == 400


BAD_GIT_REFS = ["", "..", "-oops", "a..b", "x" * 256, "with space"]


@pytest.mark.parametrize("git_ref", BAD_GIT_REFS)
def test_submit_rejects_a_bad_git_ref(server, git_ref):
    _, base = server
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        _post(base, "/runs", _run_body(git_ref=git_ref), token=VIEWER.token)
    assert excinfo.value.code == 400


def test_unknown_state_query_returns_400(server):
    store, base = server
    store.submit_run(tenant_id="t", owner_id="o",
                     repo_url="https://example.test/repo.git", git_ref="main")
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        _call(base, "GET", "/runs?state=unknown", token=VIEWER.token)
    assert excinfo.value.code == 400
    assert b"unknown run state" in excinfo.value.read()


def test_valid_state_query_still_filters(server):
    store, base = server
    keep = store.submit_run(tenant_id="t", owner_id="o",
                            repo_url="https://example.test/repo.git",
                            git_ref="main")
    drop = store.submit_run(tenant_id="t", owner_id="o",
                            repo_url="https://example.test/repo.git",
                            git_ref="main")
    store.transition(drop.run_id, RunState.CANCELLED)
    _, payload = _call(base, "GET", "/runs?state=CANCELLED",
                       token=VIEWER.token)
    assert [run["run_id"] for run in payload["runs"]] == [drop.run_id]
    assert keep.run_id != drop.run_id


def _rejected(base, body, token):
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        _post(base, "/runs", body, token=token)
    assert excinfo.value.code == 400
    return excinfo.value.read().decode()


def test_submit_requires_submission_version(server):
    _, base = server
    body = {"repo_url": "https://example.test/repo.git", "git_ref": "main",
            "overrides": {}}
    assert "submission_version" in _rejected(base, body, VIEWER.token)


def test_submit_rejects_privileged_worker_path_overrides(server):
    _, base = server
    for key in ("state_dir", "workspace", "pod_workspace", "manage_namespace"):
        body = _run_body()
        body["overrides"][key] = "/tmp/elsewhere"
        assert key in _rejected(base, body, VIEWER.token)


def test_submit_rejects_an_absolute_pipeline_path(server):
    _, base = server
    body = _run_body()
    body["pipeline_path"] = "/etc/passwd"
    assert "repo-relative" in _rejected(base, body, VIEWER.token)


def test_submit_rejects_env_and_file_secret_specs(server):
    _, base = server
    for from_ in ("env", "file"):
        body = _run_body()
        body["overrides"]["secrets"] = {
            "pat": {"from": from_, "key": "TENANT_PAT"}}
        assert "from: kubernetes" in _rejected(base, body, VIEWER.token)


def test_submit_rejects_a_physical_secret_name_locator(server):
    _, base = server
    body = _run_body()
    body["overrides"]["secrets"] = {
        "pat": {"from": "kubernetes", "key": "control-plane-token"}}
    assert "tenant/<key>" in _rejected(base, body, VIEWER.token)


def test_submit_rejects_a_token_ref_to_an_unknown_secret(server):
    _, base = server
    body = _run_body()
    body["overrides"]["git_token_ref"] = "undeclared"
    assert "git_token_ref" in _rejected(base, body, VIEWER.token)


def test_submit_rejects_an_env_only_llm_credential(server):
    _, base = server
    body = _run_body()
    body["overrides"]["llm_auth"] = {"default": {"api_key_env": "OPENAI_KEY"}}
    assert "api_key_secret" in _rejected(base, body, VIEWER.token)


def test_submit_accepts_a_fully_authorized_cluster_body(server):
    _, base = server
    body = _run_body()
    body["pipeline_path"] = "fabriek/pipeline.yaml"
    body["overrides"]["secrets"] = {
        "pat": {"from": "kubernetes", "key": "tenant/GIT_PAT"}}
    body["overrides"]["git_token_ref"] = "pat"
    body["overrides"]["llm_auth"] = {
        "default": {"api_key_env": "OPENAI_API_KEY",
                    "api_key_secret": {"from": "kubernetes",
                                       "key": "tenant/OPENAI_API_KEY"}},
        "profiles": {"flash": {"api_key_secret": {
            "from": "kubernetes", "key": "tenant/OPENAI_API_KEY"}}},
    }
    status, run = _post(base, "/runs", body, token=VIEWER.token)
    assert status == 201
    assert run["pipeline_path"] == "fabriek/pipeline.yaml"


def test_submit_rejects_a_forged_legacy_retirement_marker(server):
    _, base = server
    body = _run_body()
    body["overrides"]["legacy_resources_retired"] = True
    assert "operator-only" in _rejected(base, body, VIEWER.token)


def test_submit_rejects_non_empty_companions(server):
    _, base = server
    body = _run_body()
    body["overrides"]["companions"] = {
        "platform": {"path": "/host/platform", "description": "types"}}
    assert "companion" in _rejected(base, body, VIEWER.token)


def _server_with_map(tmp_path, tenant_map, identities=None):
    from fabriek.cluster.secret_provider import TenantSecretMap

    tokens = TokenMap({identity.token: identity
                       for identity in (identities or ())}) if identities else TOKENS
    store = RunStore(tmp_path / "runs.sqlite")
    httpd, _thread = serve_api(
        store, 0, token_map=tokens,
        tenant_map=TenantSecretMap(tenant_map))
    return store, f"http://127.0.0.1:{httpd.server_address[1]}", httpd


def test_submit_rejects_an_unmapped_tenant_secret(tmp_path):
    ghost = Identity("ghost", "ghost", "o", "viewer")
    store, base, httpd = _server_with_map(
        tmp_path, {"t": "tenant-t"},
        identities=(VIEWER, WORKER, RETENTION, ghost))
    try:
        body = _run_body(tenant_id="ghost", owner_id="o")
        body["overrides"]["secrets"] = {
            "pat": {"from": "kubernetes", "key": "tenant/GIT_PAT"}}
        with pytest.raises(urllib.error.HTTPError) as excinfo:
            _post(base, "/runs", body, token=ghost.token)
        assert excinfo.value.code in (400, 403)
        error = excinfo.value.read().decode()
        assert "mapped Kubernetes Secret" in error or "token" in error
    finally:
        httpd.shutdown()
        store.close()


def test_submit_accepts_a_mapped_tenant_secret(tmp_path):
    store, base, httpd = _server_with_map(tmp_path, {"t": "tenant-t"})
    try:
        body = _run_body(tenant_id="t", owner_id="o")
        body["overrides"]["secrets"] = {
            "pat": {"from": "kubernetes", "key": "tenant/GIT_PAT"}}
        status, run = _post(base, "/runs", body, token=VIEWER.token)
        assert status == 201
        assert run["overrides"]["secrets"]["pat"]["key"] == "tenant/GIT_PAT"
    finally:
        httpd.shutdown()
        store.close()

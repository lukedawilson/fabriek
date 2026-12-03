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


def _call(base, method, path, body=None, token=None):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(base + path, data=data, method=method,
                                     headers=headers)
    with urllib.request.urlopen(request) as response:
        return response.status, json.loads(response.read().decode())


def _post(base, path, body, token=None):
    return _call(base, "POST", path, body, token=token)


def test_health(server):
    _, base = server
    assert _call(base, "GET", "/health") == (200, {"status": "ok"})


def test_submit_claim_and_complete(server):
    store, base = server
    status, run = _post(base, "/runs",
                        {"repo_url": "u", "git_ref": "main"}, token=VIEWER.token)
    assert status == 201
    assert (run["tenant_id"], run["owner_id"]) == ("t", "o")
    assert run["state"] == "SUBMITTED"
    _, claimed = _post(base, "/runs/claim", {"worker_id": "w1"},
                       token=WORKER.token)
    assert claimed["run"]["worker_id"] == "w1"
    _, same = _post(base, "/runs/claim", {"worker_id": "w2"},
                    token=WORKER.token)
    assert same["run"] is None
    _, updated = _post(base, f"/runs/{run['run_id']}/state",
                       {"state": "RUNNING", "detail": "go"}, token=WORKER.token)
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
        "SUBMITTED", "SUBMITTED", "RUNNING"]
    assert store.get_run(run["run_id"]).worker_id == "w1"


def test_submit_derives_identity_from_the_token(server):
    _, base = server
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        _post(base, "/runs", {"repo_url": "u", "git_ref": "main",
                              "tenant_id": "other"}, token=VIEWER.token)
    assert excinfo.value.code == 403
    _, run = _post(base, "/runs", {"repo_url": "u", "git_ref": "main"},
                   token=VIEWER.token)
    assert run["tenant_id"] == "t"
    assert run["owner_id"] == "o"


def test_unknown_run_is_404(server):
    _, base = server
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        _call(base, "GET", "/runs/missing", token=WORKER.token)
    assert excinfo.value.code == 404


def test_cancel_and_delete(server):
    store, base = server
    _, run = _post(base, "/runs", {"repo_url": "u", "git_ref": "main"},
                   token=VIEWER.token)
    _, cancelled = _post(base, f"/runs/{run['run_id']}/cancel", {},
                         token=VIEWER.token)
    assert cancelled["state"] == "CANCELLED"
    status, deleted = _call(base, "DELETE", f"/runs/{run['run_id']}",
                            token=RETENTION.token)
    assert (status, deleted) == (200, {"deleted": True})
    assert store.get_run(run["run_id"]) is None


def test_list_is_scoped_to_the_token(server):
    store, base = server
    store.submit_run(tenant_id="t", owner_id="o", repo_url="u", git_ref="main")
    store.submit_run(tenant_id="t", owner_id="other", repo_url="u",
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
        _post(base, "/runs", {"repo_url": "u", "git_ref": "main"},
              token=VIEWER.token)
        assert depths[-1] == 1
    finally:
        httpd.shutdown()


def test_heartbeat_returns_conflict_for_wrong_worker(server):
    _, base = server
    _, run = _post(base, "/runs", {"repo_url": "u", "git_ref": "main"},
                   token=VIEWER.token)
    _post(base, "/runs/claim", {"worker_id": "w1"}, token=WORKER.token)
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        _post(base, f"/runs/{run['run_id']}/heartbeat", {"worker_id": "w2"},
              token=WORKER.token)
    assert excinfo.value.code == 409


def test_state_machine_lists_only_known_states(server):
    _, base = server
    _, run = _post(base, "/runs", {"repo_url": "u", "git_ref": "main"},
                   token=VIEWER.token)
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

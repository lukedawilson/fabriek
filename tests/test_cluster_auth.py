"""Bearer-token auth: token map, route matrix, derived identity (plan 074)."""

from __future__ import annotations

import http.client
import json
import socket
import urllib.error
import urllib.parse
import urllib.request

import pytest

from fabriek.cluster.api import serve_api
from fabriek.cluster.auth import (Identity, SessionMap, TokenConfigError,
                                  TokenMap, api_token_from_env,
                                  load_token_map,
                                  viewer_token_map_from_env)
from fabriek.cluster.run_store import RunStore
from fabriek.viz.cluster_views import serve_cluster_viz

VIEWER_A = Identity("viewer-a", "tenant-a", "owner-a", "viewer")
VIEWER_A2 = Identity("viewer-a2", "tenant-b", "owner-a", "viewer")
VIEWER_B = Identity("viewer-b", "tenant-a", "owner-b", "viewer")
WORKER_A = Identity("worker-a", "tenant-a", "", "worker")
WORKER_B = Identity("worker-b", "tenant-b", "", "worker")
RET_A = Identity("ret-a", "tenant-a", "", "retention")
RET_ALL = Identity("ret-all", "ops", "", "retention", "all")

TOKENS = TokenMap({identity.token: identity for identity in (
    VIEWER_A, VIEWER_A2, VIEWER_B, WORKER_A, WORKER_B, RET_A, RET_ALL)})


@pytest.fixture()
def server(tmp_path):
    store = RunStore(tmp_path / "runs.sqlite")
    httpd, _thread = serve_api(store, 0, token_map=TOKENS)
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    yield store, base
    httpd.shutdown()
    store.close()


def _call(base, method, path, *, token=None, body=None):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(base + path, data=data, method=method,
                                     headers=headers)
    with urllib.request.urlopen(request) as response:
        return response.status, json.loads(response.read().decode())


def _error(base, method, path, *, token=None, body=None):
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        _call(base, method, path, token=token, body=body)
    return excinfo.value


def _submit(base, token, **fields):
    body = {"repo_url": "https://example.test/repo.git", "git_ref": "main",
            "overrides": {"submission_version": 2,
                          "pipeline_relpath": "fabriek/pipeline.yaml"}}
    body.update(fields)
    return _call(base, "POST", "/runs", token=token, body=body)


def test_health_is_exempt(server):
    _, base = server
    assert _call(base, "GET", "/health") == (200, {"status": "ok"})


def test_missing_token_is_401_with_bearer_challenge(server):
    _, base = server
    exc = _error(base, "GET", "/runs")
    assert exc.code == 401
    assert exc.headers.get("WWW-Authenticate") == "Bearer"


def test_wrong_token_is_401(server):
    _, base = server
    assert _error(base, "GET", "/runs", token="nope").code == 401


def test_viewer_submits_and_reads_its_own_runs(server):
    store, base = server
    status, run = _submit(base, VIEWER_A.token)
    assert status == 201
    assert (run["tenant_id"], run["owner_id"]) == ("tenant-a", "owner-a")
    _, listed = _call(base, "GET", "/runs", token=VIEWER_A.token)
    assert [item["run_id"] for item in listed["runs"]] == [run["run_id"]]
    _, detail = _call(base, "GET", f"/runs/{run['run_id']}",
                      token=VIEWER_A.token)
    assert detail["run"]["run_id"] == run["run_id"]
    assert detail["steps"] == []


def test_viewer_cannot_claim(server):
    _, base = server
    _submit(base, VIEWER_A.token)
    assert _error(base, "POST", "/runs/claim", token=VIEWER_A.token,
                  body={"worker_id": "w"}).code == 403


def test_worker_claims_only_its_tenant(server):
    store, base = server
    _submit(base, VIEWER_A.token)
    _, claimed = _call(base, "POST", "/runs/claim", token=WORKER_A.token,
                       body={"worker_id": "w1"})
    assert claimed["run"]["worker_id"] == "w1"
    assert claimed["run"]["tenant_id"] == "tenant-a"


def test_viewer_cannot_read_another_owners_run(server):
    _, base = server
    _, run = _submit(base, VIEWER_A.token)
    _submit(base, VIEWER_B.token)
    assert _error(base, "GET", f"/runs/{run['run_id']}",
                  token=VIEWER_B.token).code == 403
    _, listed = _call(base, "GET", "/runs", token=VIEWER_B.token)
    assert all(item["owner_id"] == "owner-b" for item in listed["runs"])


def test_viewer_cannot_delete_another_owners_run(server):
    store, base = server
    _, run = _submit(base, VIEWER_A.token)
    assert _error(base, "DELETE", f"/runs/{run['run_id']}",
                  token=VIEWER_B.token).code == 403
    assert store.get_run(run["run_id"]) is not None


def test_two_tenants_sharing_an_owner_id_stay_isolated(server):
    _, base = server
    _, run_a = _submit(base, VIEWER_A.token)
    _, run_b = _submit(base, VIEWER_A2.token)
    assert run_a["owner_id"] == run_b["owner_id"] == "owner-a"
    _, listed_a = _call(base, "GET", "/runs", token=VIEWER_A.token)
    _, listed_b = _call(base, "GET", "/runs", token=VIEWER_A2.token)
    assert [item["run_id"] for item in listed_a["runs"]] == [run_a["run_id"]]
    assert [item["run_id"] for item in listed_b["runs"]] == [run_b["run_id"]]
    assert _error(base, "GET", f"/runs/{run_b['run_id']}",
                  token=VIEWER_A.token).code == 403


def test_submit_rejects_body_identity_mismatch(server):
    _, base = server
    assert _error(base, "POST", "/runs", token=VIEWER_A.token,
                  body={"tenant_id": "tenant-b", "repo_url": "https://example.test/repo.git",
                        "git_ref": "main"}).code == 403
    assert _error(base, "POST", "/runs", token=VIEWER_A.token,
                  body={"owner_id": "owner-b", "repo_url": "https://example.test/repo.git",
                        "git_ref": "main"}).code == 403


def test_submit_fills_omitted_identity_from_the_token(server):
    _, base = server
    _, run = _submit(base, VIEWER_A.token, repo_url="https://example.test/x")
    assert (run["tenant_id"], run["owner_id"]) == ("tenant-a", "owner-a")


def test_tenant_a_worker_cannot_touch_a_tenant_b_run(server):
    store, base = server
    run = store.submit_run(tenant_id="tenant-b", owner_id="owner-b",
                           repo_url="https://example.test/repo.git", git_ref="main")
    _, claimed = _call(base, "POST", "/runs/claim", token=WORKER_A.token,
                       body={"worker_id": "w1"})
    assert claimed["run"] is None
    assert store.get_run(run.run_id).worker_id is None
    assert _error(base, "GET", f"/runs/{run.run_id}",
                  token=WORKER_A.token).code == 403
    assert _error(base, "POST", f"/runs/{run.run_id}/steps",
                  token=WORKER_A.token,
                  body={"step_name": "x", "state": "PASSED"}).code == 403


def test_retention_lists_and_deletes_within_its_tenant(server):
    store, base = server
    run_a = store.submit_run(tenant_id="tenant-a", owner_id="owner-a",
                             repo_url="https://example.test/repo.git",
                             git_ref="main",
                             overrides={"submission_version": 2})
    run_b = store.submit_run(tenant_id="tenant-b", owner_id="owner-b",
                             repo_url="https://example.test/repo.git",
                             git_ref="main",
                             overrides={"submission_version": 2})
    _, listed = _call(base, "GET", "/runs", token=RET_A.token)
    assert [item["run_id"] for item in listed["runs"]] == [run_a.run_id]
    assert _error(base, "DELETE", f"/runs/{run_b.run_id}",
                  token=RET_A.token).code == 403
    assert _call(base, "DELETE", f"/runs/{run_a.run_id}",
                 token=RET_A.token) == (200, {"deleted": True})


def test_retention_scope_all_lists_and_deletes_every_tenant(server):
    store, base = server
    run_a = store.submit_run(tenant_id="tenant-a", owner_id="owner-a",
                             repo_url="https://example.test/repo.git",
                             git_ref="main",
                             overrides={"submission_version": 2})
    run_b = store.submit_run(tenant_id="tenant-b", owner_id="owner-b",
                             repo_url="https://example.test/repo.git",
                             git_ref="main",
                             overrides={"submission_version": 2})
    _, listed = _call(base, "GET", "/runs", token=RET_ALL.token)
    assert {item["run_id"] for item in listed["runs"]} == {
        run_a.run_id, run_b.run_id}
    assert _call(base, "DELETE", f"/runs/{run_a.run_id}",
                 token=RET_ALL.token) == (200, {"deleted": True})
    assert _call(base, "DELETE", f"/runs/{run_b.run_id}",
                 token=RET_ALL.token) == (200, {"deleted": True})


def _viz_login(port, token):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    body = urllib.parse.urlencode({"token": token})
    try:
        conn.request("POST", "/login", body,
                     {"Content-Type": "application/x-www-form-urlencoded"})
        response = conn.getresponse()
        response.read()
        header = response.getheader("Set-Cookie") or ""
        status = response.status
    finally:
        conn.close()
    session_id = ""
    for part in header.split(";"):
        name, _sep, value = part.strip().partition("=")
        if name == "fabriek_session":
            session_id = value
    return status, session_id, header


def _viz_get(port, path, *, session_id=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {}
    if session_id:
        headers["Cookie"] = f"fabriek_session={session_id}"
    try:
        conn.request("GET", path, headers=headers)
        response = conn.getresponse()
        response.read()
        return response.status, response.getheader("Location")
    finally:
        conn.close()


def test_viz_login_sets_and_clears_an_httponly_cookie(tmp_path):
    store = RunStore(tmp_path / "runs.sqlite")
    httpd, _thread = serve_cluster_viz(
        store, 0, token_map=TokenMap({VIEWER_A.token: VIEWER_A}))
    port = httpd.server_address[1]
    try:
        status, session_id, header = _viz_login(port, VIEWER_A.token)
        assert status == 303
        assert session_id
        assert session_id != VIEWER_A.token
        assert "HttpOnly" in header
        assert "SameSite=Strict" in header

        assert _viz_get(port, "/", session_id=session_id)[0] == 200

        conn = http.client.HTTPConnection("127.0.0.1", port)
        conn.request("POST", "/logout", "",
                     {"Cookie": f"fabriek_session={session_id}"})
        response = conn.getresponse()
        response.read()
        assert response.status == 303
        assert "Max-Age=0" in response.getheader("Set-Cookie")
        conn.close()

        assert _viz_get(port, "/", session_id=session_id) == (303, "/login")
    finally:
        httpd.shutdown()
        store.close()


def test_session_map_creates_opaque_ids():
    sessions = SessionMap()
    first = sessions.create(VIEWER_A)
    second = sessions.create(VIEWER_A)
    assert first and first != VIEWER_A.token
    assert second and second != first
    assert sessions.identity(first) == VIEWER_A
    assert sessions.identity(second) == VIEWER_A


def test_session_map_expires_and_deletes():
    now = [0.0]
    sessions = SessionMap(ttl_seconds=10, clock=lambda: now[0])
    session_id = sessions.create(VIEWER_A)
    assert sessions.identity(session_id) == VIEWER_A
    now[0] = 11.0
    assert sessions.identity(session_id) is None
    sessions.delete(session_id)
    sessions.delete(session_id)
    sessions.delete(None)


def test_session_map_caps_each_identity_not_the_whole_map():
    sessions = SessionMap(max_sessions_per_identity=2)
    a_ids = [sessions.create(VIEWER_A) for _ in range(2)]
    b_ids = [sessions.create(VIEWER_B) for _ in range(2)]
    third_a = sessions.create(VIEWER_A)
    assert sessions.identity(a_ids[0]) is None
    assert sessions.identity(a_ids[1]) == VIEWER_A
    assert sessions.identity(third_a) == VIEWER_A
    for session_id in b_ids:
        assert sessions.identity(session_id) == VIEWER_B


def test_one_identity_cannot_evict_another():
    sessions = SessionMap(max_sessions_per_identity=2)
    b_ids = [sessions.create(VIEWER_B) for _ in range(2)]
    for _ in range(10):
        sessions.create(VIEWER_A)
    for session_id in b_ids:
        assert sessions.identity(session_id) == VIEWER_B


def test_login_cookie_is_opaque_and_authenticates(tmp_path):
    store = RunStore(tmp_path / "runs.sqlite")
    httpd, _thread = serve_cluster_viz(
        store, 0, token_map=TokenMap({VIEWER_A.token: VIEWER_A}))
    port = httpd.server_address[1]
    try:
        status, session_id, header = _viz_login(port, VIEWER_A.token)
        assert status == 303
        assert session_id
        assert VIEWER_A.token not in session_id
        assert VIEWER_A.token not in header
        assert _viz_get(port, "/", session_id=session_id)[0] == 200
    finally:
        httpd.shutdown()
        store.close()


def test_logout_invalidates_the_session(tmp_path):
    store = RunStore(tmp_path / "runs.sqlite")
    httpd, _thread = serve_cluster_viz(
        store, 0, token_map=TokenMap({VIEWER_A.token: VIEWER_A}))
    port = httpd.server_address[1]
    try:
        _status, session_id, _header = _viz_login(port, VIEWER_A.token)
        conn = http.client.HTTPConnection("127.0.0.1", port)
        conn.request("POST", "/logout", "",
                     {"Cookie": f"fabriek_session={session_id}"})
        response = conn.getresponse()
        response.read()
        conn.close()
        assert _viz_get(port, "/", session_id=session_id) == (303, "/login")
    finally:
        httpd.shutdown()
        store.close()


def test_crafted_token_cannot_split_the_set_cookie_header(tmp_path):
    token = "evil\r\nX-Injected: 1"
    identity = Identity(token, "t", "o", "viewer")
    store = RunStore(tmp_path / "runs.sqlite")
    httpd, _thread = serve_cluster_viz(
        store, 0, token_map=TokenMap({token: identity}))
    port = httpd.server_address[1]
    try:
        status, session_id, header = _viz_login(port, token)
        assert status == 303
        assert "\r" not in header and "\n" not in header
        assert token not in header
        assert _viz_get(port, "/", session_id=session_id)[0] == 200
    finally:
        httpd.shutdown()
        store.close()


def test_illegal_cookie_key_redirects_to_login(tmp_path):
    store = RunStore(tmp_path / "runs.sqlite")
    httpd, _thread = serve_cluster_viz(
        store, 0, token_map=TokenMap({VIEWER_A.token: VIEWER_A}))
    try:
        with socket.create_connection(
                ("127.0.0.1", httpd.server_address[1]), timeout=5) as sock:
            sock.sendall(
                b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Cookie: fabriek_session=x; a(b=1\r\n"
                b"Connection: close\r\n\r\n")
            response = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                response += chunk
        assert response.split(b"\r\n", 1)[0].split(b" ")[1] == b"303"
        assert b"Location: /login" in response
    finally:
        httpd.shutdown()
        store.close()


def test_token_maps_fail_fast():
    with pytest.raises(TokenConfigError):
        load_token_map({})
    with pytest.raises(TokenConfigError):
        viewer_token_map_from_env({})
    with pytest.raises(TokenConfigError):
        api_token_from_env({})


def test_token_map_rejects_duplicate_and_malformed_entries():
    with pytest.raises(TokenConfigError, match="more than once"):
        load_token_map({
            "FABRIEK_API_TOKENS": json.dumps(
                {"t": {"tenant_id": "a", "owner_id": "o"}}),
            "FABRIEK_SYSTEM_TOKENS": json.dumps(
                {"t": {"tenant_id": "a", "role": "worker"}})})
    with pytest.raises(TokenConfigError, match="tenant_id"):
        load_token_map({"FABRIEK_API_TOKENS": json.dumps(
            {"t": {"owner_id": "o"}})})


def test_worker_entry_point_fails_fast_without_a_token():
    from fabriek.cluster.workers import api_client_from_env
    with pytest.raises(TokenConfigError):
        api_client_from_env({"FABRIEK_API_URL": "http://api"})
    client = api_client_from_env({"FABRIEK_API_URL": "http://api",
                                  "FABRIEK_API_TOKEN": "tok"})
    assert client.token == "tok"


def test_retention_direct_store_mode_needs_no_token(tmp_path):
    from fabriek.cluster.retention import apply_retention
    store = RunStore(tmp_path / "runs.sqlite")
    try:
        assert apply_retention(store, days=30) == []
    finally:
        store.close()


def test_token_map_non_ascii_candidate_is_no_match():
    assert TOKENS.identity_for_token("\u00e1bc") is None


def test_non_ascii_bearer_token_is_401_not_a_crash(server):
    _, base = server
    host, port = base[len("http://"):].split(":")
    with socket.create_connection((host, int(port)), timeout=5) as sock:
        sock.sendall(
            b"GET /runs HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\n"
            b"Authorization: Bearer \xc3\xa1bc\r\n"
            b"Connection: close\r\n\r\n")
        chunks = []
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            chunks.append(chunk)
    response = b"".join(chunks)
    status_line = response.split(b"\r\n", 1)[0]
    assert status_line.split(b" ")[1] == b"401"
    assert b"WWW-Authenticate: Bearer" in response


def test_non_ascii_viz_cookie_redirects_to_login(tmp_path):
    store = RunStore(tmp_path / "runs.sqlite")
    httpd, _thread = serve_cluster_viz(store, 0, token_map=TOKENS)
    try:
        with socket.create_connection(
                ("127.0.0.1", httpd.server_address[1]), timeout=5) as sock:
            sock.sendall(
                b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Cookie: fabriek_session=\xc3\xa1bc\r\n"
                b"Connection: close\r\n\r\n")
            response = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                response += chunk
        assert response.split(b"\r\n", 1)[0].split(b" ")[1] == b"303"
        assert b"Location: /login" in response
    finally:
        httpd.shutdown()
        store.close()


def test_viewer_token_map_rejects_scope_all():
    with pytest.raises(TokenConfigError, match="viewer token"):
        load_token_map({"FABRIEK_API_TOKENS": json.dumps(
            {"v": {"tenant_id": "a", "owner_id": "o", "scope": "all"}})})


SENTINEL_TOKEN = "SENTINEL-CREDENTIAL-do-not-leak"


def _token_error(environ):
    with pytest.raises(TokenConfigError) as excinfo:
        load_token_map(environ)
    return str(excinfo.value)


def test_every_token_error_redacts_the_credential_and_keeps_its_message():
    duplicate = _token_error({
        "FABRIEK_API_TOKENS": json.dumps(
            {SENTINEL_TOKEN: {"tenant_id": "a", "owner_id": "o"}}),
        "FABRIEK_SYSTEM_TOKENS": json.dumps(
            {SENTINEL_TOKEN: {"tenant_id": "a", "role": "worker"}})})
    not_object = _token_error({"FABRIEK_API_TOKENS": json.dumps(
        {SENTINEL_TOKEN: "nope"})})
    no_tenant = _token_error({"FABRIEK_API_TOKENS": json.dumps(
        {SENTINEL_TOKEN: {"owner_id": "o"}})})
    no_owner = _token_error({"FABRIEK_API_TOKENS": json.dumps(
        {SENTINEL_TOKEN: {"tenant_id": "a"}})})
    bad_scope = _token_error({"FABRIEK_API_TOKENS": json.dumps(
        {SENTINEL_TOKEN: {"tenant_id": "a", "owner_id": "o",
                          "scope": "all"}})})
    assert "more than once" in duplicate
    assert "must be an object" in not_object
    assert "tenant_id" in no_tenant
    assert "viewer token" in no_owner
    assert "viewer token" in bad_scope
    for message in (duplicate, not_object, no_tenant, no_owner, bad_scope):
        assert SENTINEL_TOKEN not in message


def test_v1_rows_are_read_only_and_never_claimed(server):
    store, base = server
    run = store.submit_run(tenant_id="tenant-a", owner_id="owner-a",
                           repo_url="https://example.test/repo.git",
                           git_ref="main",
                           overrides={"submission_version": 1})
    _, claimed = _call(base, "POST", "/runs/claim",
                       token=WORKER_A.token, body={"worker_id": "w-a"})
    assert claimed == {"run": None}
    assert _error(base, "DELETE", f"/runs/{run.run_id}",
                  token=RET_A.token).code == 409
    _, detail = _call(base, "GET", f"/runs/{run.run_id}",
                      token=VIEWER_A.token)
    assert detail["run"]["state"] == "SUBMITTED"

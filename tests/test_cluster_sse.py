"""Per-run SSE feed: snapshot, change, heartbeat, terminal close (plan 074)."""

from __future__ import annotations

import http.client
import json
import threading
import time
from urllib.parse import urlencode

import pytest

from fabriek.cluster.auth import Identity, TokenMap
from fabriek.cluster.run_store import RunStore
from fabriek.viz.cluster_views import serve_cluster_viz

VIEWER = Identity("viewer-a", "tenant-a", "owner-a", "viewer")
TOKENS = TokenMap({VIEWER.token: VIEWER})

S0 = {
    "run_id": "run-1",
    "state": "RUNNING",
    "terminal": False,
    "timeline": [{"step_name": "dev", "state": "PASSED", "attempt": 0,
                  "exit_code": 0, "started_at": None, "finished_at": None,
                  "gate_verdict": None}],
    "gate_verdicts": {"review": "APPROVED"},
    "logs": ["line one"],
    "feedback": [],
    "re_adopted": False,
    "branch": "loop/fanout/s",
    "commit_sha": "abc123",
    "lease": {"held": True, "worker_id": "w1"},
}
S1 = dict(S0, state="COMPLETED", terminal=True)


class FakeSource:
    def __init__(self, frames):
        self.frames = list(frames)
        self.calls = 0

    def run_snapshot(self, identity, run_id):
        if run_id != "run-1":
            return None
        index = min(self.calls, len(self.frames) - 1)
        self.calls += 1
        return dict(self.frames[index])


@pytest.fixture()
def store(tmp_path):
    return RunStore(tmp_path / "runs.sqlite")


def _serve(store, source, **kwargs):
    httpd, _thread = serve_cluster_viz(store, 0, token_map=TOKENS,
                                       source=source, **kwargs)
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


def _read_stream(port, path, *, token=None, cookie=None, deadline=5.0):
    headers = {}
    if token:
        cookie = _login(port, token)
    if cookie:
        headers["Cookie"] = f"fabriek_session={cookie}"
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=deadline)
    conn.request("GET", path, headers=headers)
    response = conn.getresponse()
    status = response.status
    content_type = response.getheader("Content-Type")
    frames = []
    heartbeats = 0
    end = time.time() + deadline
    try:
        if status == 200:
            while time.time() < end:
                line = response.readline()
                if not line:
                    break
                text = line.decode("utf-8").strip()
                if text == ":hb":
                    heartbeats += 1
                    continue
                if text.startswith("data: "):
                    frames.append(json.loads(text[len("data: "):]))
                    if frames[-1].get("type") == "terminal":
                        break
    finally:
        conn.close()
    return status, content_type, frames, heartbeats


def test_stream_requires_the_cookie(store):
    httpd = _serve(store, FakeSource([S0]))
    try:
        status, _ctype, frames, _hb = _read_stream(
            httpd.server_address[1], "/runs/run-1/events")
        assert status == 401
        assert frames == []
    finally:
        httpd.shutdown()


def test_query_viewer_is_not_accepted(store):
    httpd = _serve(store, FakeSource([S0]))
    try:
        status, _ctype, _frames, _hb = _read_stream(
            httpd.server_address[1], "/runs/run-1/events?viewer=owner-a")
        assert status == 401
    finally:
        httpd.shutdown()


def test_stream_content_type_and_first_snapshot(store):
    httpd = _serve(store, FakeSource([S1]))
    try:
        status, ctype, frames, _hb = _read_stream(
            httpd.server_address[1], "/runs/run-1/events", token=VIEWER.token)
        assert status == 200
        assert ctype == "text/event-stream"
        first = frames[0]
        assert first["type"] == "snapshot"
        assert first["timeline"][0]["step_name"] == "dev"
        assert first["gate_verdicts"] == {"review": "APPROVED"}
        assert first["logs"] == ["line one"]
        assert first["lease"] == {"held": True, "worker_id": "w1"}
        assert first["commit_sha"] == "abc123"
    finally:
        httpd.shutdown()


def test_change_produces_a_changed_frame_and_terminal_closes(store):
    httpd = _serve(store, FakeSource([S0, S0, S1, S1]),
                   poll_interval=0.01, heartbeat_interval=10.0)
    try:
        status, _ctype, frames, _hb = _read_stream(
            httpd.server_address[1], "/runs/run-1/events", token=VIEWER.token)
        assert status == 200
        types = [frame["type"] for frame in frames]
        assert types[0] == "snapshot"
        assert "change" in types
        assert types[-1] == "terminal"
        change = next(frame for frame in frames if frame["type"] == "change")
        assert change["state"] == "COMPLETED"
    finally:
        httpd.shutdown()


def test_heartbeat_frames_are_written(store):
    httpd = _serve(store, FakeSource([S0] * 12 + [S1]),
                   poll_interval=0.01, heartbeat_interval=0.02)
    try:
        _status, _ctype, frames, heartbeats = _read_stream(
            httpd.server_address[1], "/runs/run-1/events", token=VIEWER.token)
        assert heartbeats >= 1
        assert frames[-1]["type"] == "terminal"
    finally:
        httpd.shutdown()


def test_unknown_run_is_404(store):
    httpd = _serve(store, FakeSource([S0]))
    try:
        status, _ctype, _frames, _hb = _read_stream(
            httpd.server_address[1], "/runs/missing/events", token=VIEWER.token)
        assert status == 404
    finally:
        httpd.shutdown()


def test_real_snapshot_producer_emits_the_full_schema(tmp_path):
    from fabriek.cluster.run_store import StepState
    from fabriek.viz.cluster_views import ClusterViewData

    store = RunStore(tmp_path / "runs.sqlite")
    try:
        run = store.submit_run(
            tenant_id="tenant-a", owner_id="owner-a", repo_url="u",
            git_ref="main",
            overrides={"submission_version": 2,
                      "commit_sha": "abc123"})
        store.set_branch(run.run_id, "loop/fanout/s")
        store.claim_run("w1")
        store.record_step(run_id=run.run_id, step_name="dev",
                          state=StepState.PASSED, attempt=1, exit_code=0,
                          gate_verdict="APPROVED")
        snapshot = ClusterViewData(store).run_snapshot(VIEWER, run.run_id)
    finally:
        store.close()

    assert snapshot is not None
    assert snapshot["run_id"] == run.run_id
    assert snapshot["state"] == "SUBMITTED"
    assert snapshot["terminal"] is False
    assert snapshot["timeline"] == [{
        "step_name": "dev", "state": "PASSED", "attempt": 1,
        "exit_code": 0, "started_at": None, "finished_at": None,
        "gate_verdict": "APPROVED"}]
    assert snapshot["gate_verdicts"] == {"dev": "APPROVED"}
    assert snapshot["logs"] == []
    assert snapshot["feedback"] == []
    assert snapshot["re_adopted"] is False
    assert snapshot["branch"] == "loop/fanout/s"
    assert snapshot["commit_sha"] == "abc123"
    assert snapshot["lease"] == {"held": True, "worker_id": "w1"}


def test_real_snapshot_leaves_commit_sha_empty_until_present(tmp_path):
    from fabriek.viz.cluster_views import ClusterViewData

    store = RunStore(tmp_path / "runs.sqlite")
    try:
        run = store.submit_run(tenant_id="tenant-a", owner_id="owner-a",
                               repo_url="u", git_ref="main",
                               overrides={"submission_version": 2})
        snapshot = ClusterViewData(store).run_snapshot(VIEWER, run.run_id)
    finally:
        store.close()

    assert snapshot is not None
    assert snapshot["commit_sha"] is None
    assert snapshot["lease"] == {"held": False, "worker_id": None}


def test_stream_terminalizes_after_logout(store):
    from fabriek.cluster.auth import SessionMap

    sessions = SessionMap()
    httpd = _serve(store, FakeSource([S0]), session_map=sessions,
                   poll_interval=0.02, heartbeat_interval=10.0)
    session_id = sessions.create(VIEWER)

    def logout_soon():
        time.sleep(0.08)
        sessions.delete(session_id)

    threading.Thread(target=logout_soon, daemon=True).start()
    try:
        status, _ctype, frames, _hb = _read_stream(
            httpd.server_address[1], "/runs/run-1/events", cookie=session_id)
        assert status == 200
        assert frames[0]["type"] == "snapshot"
        assert frames[-1]["type"] == "terminal"
        assert frames[-1]["state"] is None
    finally:
        httpd.shutdown()


def test_stream_terminalizes_after_session_expiry(store):
    from fabriek.cluster.auth import SessionMap

    now = [0.0]
    sessions = SessionMap(ttl_seconds=100, clock=lambda: now[0])
    session_id = sessions.create(VIEWER)
    httpd = _serve(store, FakeSource([S0]), session_map=sessions,
                   poll_interval=0.02, heartbeat_interval=10.0)

    def expire_soon():
        time.sleep(0.08)
        now[0] = 101.0

    threading.Thread(target=expire_soon, daemon=True).start()
    try:
        status, _ctype, frames, _hb = _read_stream(
            httpd.server_address[1], "/runs/run-1/events", cookie=session_id)
        assert status == 200
        assert frames[0]["type"] == "snapshot"
        assert frames[-1]["type"] == "terminal"
        assert frames[-1]["state"] is None
    finally:
        httpd.shutdown()


def test_logout_between_identity_check_and_first_frame(store):
    from fabriek.cluster.auth import SessionMap

    class RaceSessions(SessionMap):
        def __init__(self):
            super().__init__()
            self.calls = 0

        def identity(self, session_id):
            if not session_id:
                return None
            self.calls += 1
            return VIEWER if self.calls == 1 else None

    sessions = RaceSessions()
    httpd = _serve(store, FakeSource([S0]), session_map=sessions,
                   poll_interval=0.02, heartbeat_interval=10.0)
    try:
        status, _ctype, frames, _hb = _read_stream(
            httpd.server_address[1], "/runs/run-1/events", cookie="race-session")
        assert status == 200
        assert frames[0]["type"] == "snapshot"
        assert frames[-1]["type"] == "terminal"
        assert frames[-1]["state"] is None
    finally:
        httpd.shutdown()

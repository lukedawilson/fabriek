"""Heartbeat, fence, holder, and handle behavior."""

from __future__ import annotations

import threading
import time

import pytest

from fabriek_kubernetes.concurrency.lease import LeaseGuard, new_holder
from fabriek_kubernetes.concurrency.maintenance import (
    Fence,
    LeaseHeartbeat,
    ProfileLeaseHandle,
    ReferenceHeartbeat,
)
from fabriek_kubernetes.errors import LeaseLostError
from fabriek_kubernetes.settings import LeaseSettings
from tests.support.unit15_fake_gateway import FakeClusterGateway


def _settings():
    return LeaseSettings(duration_seconds=30, renew_seconds=1,
                         acquire_timeout_seconds=5)


def test_new_holder_is_a_fresh_non_pid_token():
    first = new_holder("run")
    second = new_holder("run")
    assert first.startswith("run:")
    assert first != second
    assert not first.split(":")[1].isdigit()


def test_lease_heartbeat_renews_and_stops():
    gateway = FakeClusterGateway()
    guard = LeaseGuard(gateway, "fabriek", "fk-lock-run-x", "run:h",
                       _settings())
    guard.acquire()
    first_version = gateway.get_lease("fk-lock-run-x", "fabriek").resource_version
    lost = threading.Event()
    heartbeat = LeaseHeartbeat(guard, 0.02, lost)
    heartbeat.start()
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        version = gateway.get_lease("fk-lock-run-x", "fabriek").resource_version
        if version != first_version:
            break
        time.sleep(0.01)
    else:
        pytest.fail("the heartbeat did not renew within its bound")
    heartbeat.stop()
    after = gateway.get_lease("fk-lock-run-x", "fabriek").resource_version
    time.sleep(0.1)
    assert gateway.get_lease("fk-lock-run-x", "fabriek").resource_version == after
    assert lost.is_set() is False


def test_transient_renewal_failure_does_not_set_lost():
    class _Guard:
        def __init__(self):
            self.calls = 0

        def renew(self):
            self.calls += 1
            raise RuntimeError("transient")

        def check(self):
            return None

    lost = threading.Event()
    heartbeat = LeaseHeartbeat(_Guard(), 0.01, lost)
    heartbeat.start()
    time.sleep(0.1)
    heartbeat.stop()
    assert lost.is_set() is False


def test_definitive_loss_sets_lost_and_stops():
    class _Guard:
        def __init__(self):
            self.renews = 0

        def renew(self):
            self.renews += 1
            raise RuntimeError("gone")

        def check(self):
            raise LeaseLostError("gone")

    guard = _Guard()
    lost = threading.Event()
    heartbeat = LeaseHeartbeat(guard, 0.01, lost)
    heartbeat.start()
    deadline = time.monotonic() + 2.0
    while not lost.is_set() and time.monotonic() < deadline:
        time.sleep(0.01)
    heartbeat.stop()
    assert lost.is_set() is True
    assert guard.renews == 1


def test_reference_heartbeat_marks_lost_only_when_confirmed_gone():
    class _Store:
        def __init__(self, live):
            self._live = live

        def renew(self):
            raise RuntimeError("renew failed")

        def is_live(self):
            if isinstance(self._live, Exception):
                raise self._live
            return self._live

    lost = threading.Event()
    heartbeat = ReferenceHeartbeat(_Store(True), 0.01, lost)
    heartbeat.start()
    time.sleep(0.1)
    heartbeat.stop()
    assert lost.is_set() is False

    lost = threading.Event()
    heartbeat = ReferenceHeartbeat(_Store(False), 0.01, lost)
    heartbeat.start()
    deadline = time.monotonic() + 2.0
    while not lost.is_set() and time.monotonic() < deadline:
        time.sleep(0.01)
    heartbeat.stop()
    assert lost.is_set() is True

    lost = threading.Event()
    heartbeat = ReferenceHeartbeat(_Store(RuntimeError("flaky")), 0.01, lost)
    heartbeat.start()
    time.sleep(0.1)
    heartbeat.stop()
    assert lost.is_set() is False


def test_fence_raises_when_lost_or_check_fails():
    lost = threading.Event()
    fence = Fence(lost, lambda: None)
    fence()
    lost.set()
    with pytest.raises(LeaseLostError):
        fence()

    class _Guard:
        def check(self):
            raise LeaseLostError("gone")

    with pytest.raises(LeaseLostError):
        Fence(threading.Event(), _Guard().check)()


def test_profile_lease_handle_assert_live_after_loss():
    class _Guard:
        def check(self):
            return None

    lost = threading.Event()
    handle = ProfileLeaseHandle(_Guard(), _Stop(), lost)
    handle.assert_live()
    lost.set()
    with pytest.raises(LeaseLostError):
        handle.assert_live()


class _Stop:
    def stop(self, timeout=None):
        return None


def test_heartbeats_wait_on_the_event_not_time_sleep():
    import inspect
    from fabriek_kubernetes.concurrency import maintenance

    source = inspect.getsource(maintenance)
    assert "time.sleep" not in source
    assert ".wait(" in source


def test_reference_heartbeat_uses_the_store_it_was_given():
    class _Store:
        def __init__(self):
            self.renews = 0

        def renew(self):
            self.renews += 1

        def is_live(self):
            return True

    store = _Store()
    heartbeat = ReferenceHeartbeat(store, 0.01, threading.Event())
    heartbeat.start()
    deadline = time.monotonic() + 2.0
    while store.renews == 0 and time.monotonic() < deadline:
        time.sleep(0.01)
    heartbeat.stop()
    assert store.renews >= 1


def test_le_heartbeat_start_is_idempotent():
    gateway = FakeClusterGateway()
    guard = LeaseGuard(gateway, "fabriek", "fk-lock-run-idem", "run:h",
                       _settings())
    guard.acquire()
    heartbeat = LeaseHeartbeat(guard, 0.02, threading.Event())
    heartbeat.start()
    first = heartbeat._thread
    heartbeat.start()
    assert heartbeat._thread is first, "a second start does not spawn a thread"
    heartbeat.stop()

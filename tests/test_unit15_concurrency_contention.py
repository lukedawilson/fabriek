"""Contested acquisition, takeover epochs, and conflict typing."""

from __future__ import annotations

import time

import pytest

from fabriek.plugin import BackendTimeoutError
from fabriek_kubernetes.cluster.gateway import LeaseState
from fabriek_kubernetes.concurrency.lease import LeaseGuard, new_holder
from fabriek_kubernetes.errors import LeaseConflictError
from fabriek_kubernetes.settings import LeaseSettings
from tests.support.unit15_fake_gateway import FakeClusterGateway

_NAME = "fk-lock-run-x"


def _settings(acquire=5):
    return LeaseSettings(acquire_timeout_seconds=acquire, duration_seconds=30,
                         renew_seconds=10)


def _install(gateway, holder="other", renew_time=None, epoch=0,
             resource_version="1"):
    now = renew_time or time.strftime("%Y-%m-%dT%H:%M:%S.000000Z",
                                      time.gmtime())
    annotations = {"fabriek.io/epoch": str(epoch)} if epoch else {}
    state = LeaseState(
        name=_NAME, resource_version=resource_version, holder_identity=holder,
        renew_time=now, lease_duration_seconds=30, annotations=annotations)
    gateway.leases[_NAME] = {"state": state, "manifest": {}}


def test_create_race_loser_times_out_not_conflict():
    gateway = FakeClusterGateway()
    winner = LeaseGuard(gateway, "fabriek", _NAME, new_holder("run"),
                        _settings())
    winner.acquire()
    loser = LeaseGuard(gateway, "fabriek", _NAME, new_holder("run"),
                       _settings(acquire=1))
    with pytest.raises(BackendTimeoutError):
        loser.acquire()


def test_first_acquire_is_not_reacquired_and_takeover_is():
    gateway = FakeClusterGateway()
    guard = LeaseGuard(gateway, "fabriek", _NAME, "run:a", _settings())
    first = guard.acquire()
    assert first.reacquired is False
    assert first.epoch == 1

    other = LeaseGuard(gateway, "fabriek", _NAME, "run:b", _settings())
    _install(gateway, holder="dead", renew_time="2000-01-01T00:00:00.000000Z",
             epoch=first.epoch)
    taken = other.acquire()
    assert taken.reacquired is True
    assert taken.epoch == first.epoch + 1


def test_same_holder_unexpired_keeps_epoch():
    gateway = FakeClusterGateway()
    guard = LeaseGuard(gateway, "fabriek", _NAME, "run:a", _settings())
    first = guard.acquire()
    again = guard.acquire()
    assert again.epoch == first.epoch
    assert again.reacquired is False


def test_same_holder_expired_gets_new_epoch():
    gateway = FakeClusterGateway()
    _install(gateway, holder="run:a", epoch=3,
             renew_time="2000-01-01T00:00:00.000000Z")
    guard = LeaseGuard(gateway, "fabriek", _NAME, "run:a", _settings())
    result = guard.acquire()
    assert result.reacquired is True
    assert result.epoch == 4


def test_stale_resource_version_during_takeover_is_retried():
    gateway = FakeClusterGateway()
    _install(gateway, holder="dead", epoch=1,
             renew_time="2000-01-01T00:00:00.000000Z",
             resource_version="1")
    # First read reports a stale version; the second reports the fresh one.
    real_get = gateway.get_lease
    calls = {"n": 0}

    def flaky_get(name, namespace):
        calls["n"] += 1
        state = real_get(name, namespace)
        if calls["n"] == 1:
            return LeaseState(
                name=state.name, resource_version="stale",
                holder_identity=state.holder_identity,
                renew_time=state.renew_time,
                lease_duration_seconds=state.lease_duration_seconds,
                annotations=state.annotations)
        return state

    gateway.get_lease = flaky_get
    guard = LeaseGuard(gateway, "fabriek", _NAME, "run:winner", _settings())
    result = guard.acquire()
    assert result.reacquired is True


def test_fake_stale_resource_version_raises_lease_conflict():
    gateway = FakeClusterGateway()
    guard = LeaseGuard(gateway, "fabriek", _NAME, "run:a", _settings())
    guard.acquire()
    with pytest.raises(LeaseConflictError):
        gateway.update_lease(_NAME, "fabriek", guard._manifest(1), "stale")

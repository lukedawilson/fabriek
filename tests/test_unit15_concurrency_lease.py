"""Lease acquire, conflict, expiry takeover, renewal, loss, and release."""

from __future__ import annotations

import time

import pytest

from fabriek.plugin import BackendExecutionError, BackendTimeoutError
from fabriek_kubernetes.cluster.gateway import LeaseState
from fabriek_kubernetes.concurrency.lease import LeaseGuard
from fabriek_kubernetes.settings import LeaseSettings
from tests.support.unit15_fake_gateway import FakeClusterGateway


def _settings(acquire=5):
    return LeaseSettings(acquire_timeout_seconds=acquire, duration_seconds=30,
                         renew_seconds=10)


def _install_held(gateway, holder="other", renew_time=None):
    now = renew_time or time.strftime("%Y-%m-%dT%H:%M:%S.000000Z",
                                      time.gmtime())
    gateway.leases["fk-lock-run-x"] = {"manifest": {}, "state": LeaseState(
        name="fk-lock-run-x", resource_version="1", holder_identity=holder,
        renew_time=now, lease_duration_seconds=30)}


def test_acquire_renew_release_round_trip():
    gateway = FakeClusterGateway()
    guard = LeaseGuard(gateway, "fabriek", "fk-lock-run-x", "holder-1",
                       _settings())
    guard.acquire()
    assert gateway.get_lease("fk-lock-run-x", "fabriek").holder_identity == \
        "holder-1"
    guard.renew()
    guard.release()
    assert gateway.get_lease("fk-lock-run-x", "fabriek") is None


def test_conflict_times_out():
    gateway = FakeClusterGateway()
    _install_held(gateway)
    guard = LeaseGuard(gateway, "fabriek", "fk-lock-run-x", "holder-1",
                       _settings(acquire=1))
    with pytest.raises(BackendTimeoutError):
        guard.acquire()


def test_takes_over_expired_lease():
    gateway = FakeClusterGateway()
    _install_held(gateway, renew_time="2000-01-01T00:00:00.000000Z")
    guard = LeaseGuard(gateway, "fabriek", "fk-lock-run-x", "holder-1",
                       _settings())
    guard.acquire()
    assert gateway.get_lease("fk-lock-run-x", "fabriek").holder_identity == \
        "holder-1"


def test_renew_marks_lost_when_holder_changes():
    gateway = FakeClusterGateway()
    guard = LeaseGuard(gateway, "fabriek", "fk-lock-run-x", "holder-1",
                       _settings())
    guard.acquire()
    _install_held(gateway, holder="intruder")
    with pytest.raises(BackendExecutionError):
        guard.renew()
    assert guard.lost is True


def test_release_only_by_holder():
    gateway = FakeClusterGateway()
    _install_held(gateway, holder="other")
    guard = LeaseGuard(gateway, "fabriek", "fk-lock-run-x", "holder-1",
                       _settings())
    guard.release()
    assert gateway.get_lease("fk-lock-run-x", "fabriek") is not None


def test_resource_version_conflict_surfaces():
    gateway = FakeClusterGateway()
    guard = LeaseGuard(gateway, "fabriek", "fk-lock-run-x", "holder-1",
                       _settings())
    guard.acquire()
    # A stale resourceVersion (a compare-and-swap conflict) is surfaced.
    with pytest.raises(BackendExecutionError):
        gateway.update_lease("fk-lock-run-x", "fabriek",
                             guard._manifest(), "stale-version")


def _state(renew_time, duration=30, holder="holder-1"):
    return LeaseState(name="l", resource_version="1", holder_identity=holder,
                      renew_time=renew_time, lease_duration_seconds=duration)


def test_parse_renew_time_returns_none_for_empty_or_malformed():
    from fabriek_kubernetes.concurrency.lease import parse_renew_time
    assert parse_renew_time("") is None
    assert parse_renew_time("   ") is None
    assert parse_renew_time("not-a-timestamp") is None
    assert parse_renew_time("2026-12-10T22:00:00.000000Z") is not None


def test_lease_live_treats_malformed_or_zero_duration_as_live():
    from fabriek_kubernetes.concurrency.lease import lease_live
    now = time.time()
    assert lease_live(_state(""), _settings(), now) is True
    assert lease_live(_state("garbage"), _settings(), now) is True
    assert lease_live(_state("2000-01-01T00:00:00.000000Z", duration=0),
                      _settings(), now) is True
    assert lease_live(_state("2000-01-01T00:00:00.000000Z"), _settings(),
                      now) is False


def test_malformed_lease_is_not_taken_over():
    from fabriek_kubernetes.concurrency.lease import LeaseGuard
    gateway = FakeClusterGateway()
    gateway.leases["fk-lock-run-x"] = {"manifest": {}, "state": _state(
        "garbage", holder="other")}
    guard = LeaseGuard(gateway, "fabriek", "fk-lock-run-x", "holder-1",
                       _settings(acquire=1))
    with pytest.raises(BackendTimeoutError):
        guard.acquire()


def test_check_raises_after_takeover():
    from fabriek_kubernetes.concurrency.lease import LeaseGuard
    from fabriek_kubernetes.errors import LeaseLostError
    gateway = FakeClusterGateway()
    guard = LeaseGuard(gateway, "fabriek", "fk-lock-run-x", "holder-1",
                       _settings())
    guard.acquire()
    _install_held(gateway, holder="intruder")
    with pytest.raises(LeaseLostError):
        guard.check()


def test_renew_after_expiry_fails_with_lease_lost():
    from fabriek_kubernetes.concurrency.lease import LeaseGuard
    from fabriek_kubernetes.errors import LeaseLostError
    gateway = FakeClusterGateway()
    guard = LeaseGuard(gateway, "fabriek", "fk-lock-run-x", "holder-1",
                       _settings())
    guard.acquire()
    gateway.leases["fk-lock-run-x"] = {"manifest": {}, "state": _state(
        "2000-01-01T00:00:00.000000Z")}
    with pytest.raises(LeaseLostError):
        guard.renew()

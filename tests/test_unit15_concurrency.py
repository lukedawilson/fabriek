"""Concurrency keys, state, guards, leases, references, and queueing."""

from __future__ import annotations

import asyncio
import time

import pytest

from fabriek.plugin import (BackendConfigurationError, BackendExecutionError,
                            BackendTimeoutError)
from fabriek_kubernetes.cluster.gateway import LeaseState
from fabriek_kubernetes.concurrency.keys import (ClusterIdentity, ProfileKey,
                                                 RunKey, validate_run_id)
from fabriek_kubernetes.concurrency.lease import LeaseGuard
from fabriek_kubernetes.concurrency.local_guard import LocalWorkspaceGuard
from fabriek_kubernetes.concurrency.references import RunReferenceStore
from fabriek_kubernetes.concurrency.state import (InvalidTransition,
                                                  RunReferenceState,
                                                  transition)
from fabriek_kubernetes.concurrency.supervisor import CommandQueue
from fabriek_kubernetes.settings import LeaseSettings
from tests.support.unit15_fake_gateway import FakeClusterGateway


def test_run_key_names_are_bounded_and_scopeless():
    key = RunKey(cluster_id="c", namespace="fabriek", run_id="thread-123")
    assert len(key.lease_name()) <= 63
    assert len(key.reference_name("session-xyz")) <= 63
    assert key.lease_name().startswith("fk-lock-run-")
    assert "scope" not in key.lease_name()
    long_key = RunKey("c", "fabriek", "r" * 200)
    assert len(long_key.lease_name()) <= 63


def test_run_id_validation():
    with pytest.raises(BackendConfigurationError):
        validate_run_id("a/b")
    with pytest.raises(BackendConfigurationError):
        validate_run_id("")


def test_cluster_identity_changes_with_inputs():
    a = ClusterIdentity.compute("https://a", "ca", "cluster")
    b = ClusterIdentity.compute("https://b", "ca", "cluster")
    assert a.value != b.value
    assert len(a.value) == 16


def test_profile_key_name():
    key = ProfileKey("c", "fabriek", "work-profile")
    assert key.lease_name() == "fk-lock-profile-work-profile"


def test_state_transitions():
    assert transition(RunReferenceState.PREPARING,
                      RunReferenceState.ACTIVE) == RunReferenceState.ACTIVE
    with pytest.raises(InvalidTransition):
        transition(RunReferenceState.DELETED, RunReferenceState.ACTIVE)


def test_local_guard_is_exclusive_and_releases(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    first = LocalWorkspaceGuard(str(tmp_path), str(workspace))
    second = LocalWorkspaceGuard(str(tmp_path), str(workspace))
    first.acquire()
    with pytest.raises(BackendExecutionError):
        second.acquire()
    first.release()
    second.acquire()
    second.release()


def _lease_settings(acquire=5):
    return LeaseSettings(acquire_timeout_seconds=acquire, duration_seconds=30,
                         renew_seconds=10)


def test_lease_acquire_renew_release():
    gateway = FakeClusterGateway()
    guard = LeaseGuard(gateway, "fabriek", "fk-lock-run-x", "holder-1",
                       _lease_settings())
    guard.acquire()
    state = gateway.get_lease("fk-lock-run-x", "fabriek")
    assert state.holder_identity == "holder-1"
    guard.renew()
    guard.release()
    assert gateway.get_lease("fk-lock-run-x", "fabriek") is None


def test_lease_conflict_times_out():
    gateway = FakeClusterGateway()
    now = time.strftime("%Y-%m-%dT%H:%M:%S.000000Z", time.gmtime())
    gateway.leases["fk-lock-run-x"] = {"manifest": {}, "state": LeaseState(
        name="fk-lock-run-x", resource_version="1", holder_identity="other",
        renew_time=now, lease_duration_seconds=30)}
    guard = LeaseGuard(gateway, "fabriek", "fk-lock-run-x", "holder-1",
                       _lease_settings(acquire=1))
    with pytest.raises(BackendTimeoutError):
        guard.acquire()


def test_lease_takes_over_expired():
    gateway = FakeClusterGateway()
    gateway.leases["fk-lock-run-x"] = {"manifest": {}, "state": LeaseState(
        name="fk-lock-run-x", resource_version="1", holder_identity="other",
        renew_time="2000-01-01T00:00:00.000000Z", lease_duration_seconds=30)}
    guard = LeaseGuard(gateway, "fabriek", "fk-lock-run-x", "holder-1",
                       _lease_settings())
    guard.acquire()
    assert gateway.get_lease("fk-lock-run-x", "fabriek").holder_identity == \
        "holder-1"


def test_reference_lifecycle():
    gateway = FakeClusterGateway()
    key = RunKey("c", "fabriek", "thread-123")
    store = RunReferenceStore(gateway, key, "sess-1", "owner-1",
                              _lease_settings())
    store.publish()
    assert store.is_live() is True
    store.activate()
    assert gateway.get_config_map(store._name(), "fabriek").data["state"] == \
        "active"
    store.drain()
    assert gateway.get_config_map(store._name(), "fabriek").data["state"] == \
        "draining"
    store.delete()
    assert gateway.get_config_map(store._name(), "fabriek") is None


def test_command_queue_serializes():
    async def scenario():
        queue = CommandQueue()
        order = []

        async def first():
            order.append("first")
            await asyncio.sleep(0.02)
            return 1

        def second():
            order.append("second")
            return 2

        results = await asyncio.gather(queue.submit(first),
                                       queue.submit(second))
        await queue.stop()
        return results, order

    results, order = asyncio.run(scenario())
    assert results == [1, 2]
    assert order == ["first", "second"]

"""Command queue serialization and background renewal."""

from __future__ import annotations

import asyncio
import time

from fabriek_kubernetes.concurrency.keys import RunKey
from fabriek_kubernetes.concurrency.lease import LeaseGuard
from fabriek_kubernetes.concurrency.maintenance import (
    LeaseHeartbeat,
    ReferenceHeartbeat,
)
from fabriek_kubernetes.concurrency.references import RunReferenceStore
from fabriek_kubernetes.concurrency.supervisor import CommandQueue, RunSupervisor
from fabriek_kubernetes.settings import LeaseSettings
from tests.support.unit15_fake_gateway import FakeClusterGateway


def test_command_queue_serializes_in_order():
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


def test_command_queue_surfaces_failure():
    async def scenario():
        queue = CommandQueue()

        def boom():
            raise RuntimeError("boom")

        try:
            await queue.submit(boom)
        except RuntimeError:
            return "raised"
        finally:
            await queue.stop()
        return "swallowed"

    assert asyncio.run(scenario()) == "raised"


def test_lost_lease_stops_the_reference_heartbeat():
    import threading
    settings = LeaseSettings(duration_seconds=30, renew_seconds=0.01,
                             acquire_timeout_seconds=5)

    async def scenario():
        gateway = FakeClusterGateway()
        key = RunKey("c", "fabriek", "thread-lost")
        lease = LeaseGuard(gateway, "fabriek", key.lease_name(), "holder",
                           settings)
        lease.acquire()
        reference = RunReferenceStore(gateway, key, "sess", "holder",
                                      settings)
        reference.publish()
        reference.activate()
        lease_lost = threading.Event()
        reference_lost = threading.Event()
        supervisor = RunSupervisor(
            CommandQueue(),
            LeaseHeartbeat(lease, settings.renew_seconds, lease_lost),
            ReferenceHeartbeat(reference, settings.renew_seconds,
                               reference_lost),
            lease_lost, reference_lost)
        supervisor.start_lease_heartbeat()
        supervisor.start_reference_heartbeat()
        gateway.leases.clear()
        deadline = time.monotonic() + 2.0
        while not lease_lost.is_set() and time.monotonic() < deadline:
            await asyncio.sleep(0.01)
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            thread = supervisor.reference_heartbeat._thread
            if thread is None or not thread.is_alive():
                break
            await asyncio.sleep(0.01)
        thread = supervisor.reference_heartbeat._thread
        stopped = thread is None or not thread.is_alive()
        supervisor.stop()
        return lease_lost.is_set(), stopped

    lost, stopped = asyncio.run(scenario())
    assert lost is True
    assert stopped is True, (
        "losing the run Lease must stop the reference heartbeat")


def test_long_operation_keeps_lease_and_reference_alive():
    import threading
    settings = LeaseSettings(duration_seconds=30, renew_seconds=0.05,
                             acquire_timeout_seconds=5)

    async def scenario():
        gateway = FakeClusterGateway()
        key = RunKey("c", "fabriek", "thread-1")
        lease = LeaseGuard(gateway, "fabriek", key.lease_name(), "holder",
                           settings)
        lease.acquire()
        reference = RunReferenceStore(gateway, key, "sess", "holder",
                                      settings)
        reference.publish()
        reference.activate()
        lease_lost = threading.Event()
        reference_lost = threading.Event()
        supervisor = RunSupervisor(
            CommandQueue(),
            LeaseHeartbeat(lease, settings.renew_seconds, lease_lost),
            ReferenceHeartbeat(reference, settings.renew_seconds,
                               reference_lost),
            lease_lost, reference_lost)
        supervisor.start_lease_heartbeat()
        supervisor.start_reference_heartbeat()
        before = gateway.get_lease(key.lease_name(), "fabriek").renew_time
        await asyncio.sleep(0.25)
        after = gateway.get_lease(key.lease_name(), "fabriek").renew_time
        supervisor.stop()
        return before, after, lease_lost.is_set()

    before, after, lost = asyncio.run(scenario())
    assert lost is False
    assert after != before

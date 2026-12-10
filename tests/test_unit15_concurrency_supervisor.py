"""Command queue serialization and background renewal."""

from __future__ import annotations

import asyncio
import time

from fabriek_kubernetes.concurrency.keys import RunKey
from fabriek_kubernetes.concurrency.lease import LeaseGuard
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


def test_long_operation_keeps_lease_and_reference_alive():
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
        supervisor = RunSupervisor(lease, reference,
                                   settings.renew_seconds)
        supervisor.start()
        before = gateway.get_lease(key.lease_name(), "fabriek").renew_time
        await asyncio.sleep(0.25)
        after = gateway.get_lease(key.lease_name(), "fabriek").renew_time
        await supervisor.stop()
        return before, after, supervisor.lease_lost

    before, after, lost = asyncio.run(scenario())
    assert lost is False
    assert after != before

"""Command serialization, heartbeat lifetimes, and profile-Lease ownership.

``CommandQueue`` serializes the session lifecycle operations. The queue is
loop-aware: production runs every operation on one persistent loop, while a
test may drive each operation on a fresh loop; a new loop resets the worker.

``RunSupervisor`` owns the command queue and the lifetimes of the two daemon
heartbeats. It no longer renews anything itself: a synchronous archive or
transfer on the asyncio loop can no longer starve renewal. ``ProfileSupervisor``
is the single owner of the profile Lease.
"""

from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from fabriek.plugin import BackendConfigurationError

from ..cluster.gateway import ClusterGateway
from ..errors import LeaseLostError
from ..settings import KubernetesSettings
from .keys import ProfileKey
from .lease import LeaseGuard, new_holder
from .maintenance import (
    Fence,
    GatewayFactory,
    LeaseHeartbeat,
    ProfileLeaseHandle,
    ReferenceHeartbeat,
)
from .references import RunReferenceStore


@dataclass
class CommandQueue:
    _queue: asyncio.Queue | None = None
    _worker: asyncio.Task | None = None
    _loop: object | None = None

    def _ensure(self) -> asyncio.Queue:
        loop = asyncio.get_running_loop()
        if self._loop is not loop:
            # A fresh loop (test harness) cannot reuse a worker bound to a
            # previous, now-closed loop.
            self._queue = None
            self._worker = None
            self._loop = loop
        if self._queue is None:
            self._queue = asyncio.Queue()

        async def run():
            while True:
                fn, future = await self._queue.get()
                if fn is None:
                    self._queue.task_done()
                    return
                try:
                    result = fn()
                    if asyncio.iscoroutine(result):
                        result = await result
                except Exception as exc:
                    if not future.done():
                        future.set_exception(exc)
                else:
                    if not future.done():
                        future.set_result(result)
                finally:
                    self._queue.task_done()

        if self._worker is None or self._worker.done():
            self._worker = asyncio.create_task(run())
        return self._queue

    async def submit(self, fn: Callable[[], Awaitable]):
        queue = self._ensure()
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        await queue.put((fn, future))
        return await future

    async def stop(self) -> None:
        if self._queue is not None and self._worker is not None:
            future: asyncio.Future = asyncio.get_running_loop().create_future()
            await self._queue.put((None, future))
            try:
                await self._worker
            except Exception:
                pass
        self._queue = None
        self._worker = None
        self._loop = None


@dataclass
class RunSupervisor:
    queue: CommandQueue
    lease_heartbeat: LeaseHeartbeat
    reference_heartbeat: ReferenceHeartbeat | None
    lease_lost: threading.Event
    reference_lost: threading.Event

    def __post_init__(self) -> None:
        # A run-Lease loss stops the reference heartbeat immediately: the
        # reference is no longer backed by a current holder.
        self.lease_heartbeat.on_lost = self._on_lease_lost

    def _on_lease_lost(self) -> None:
        try:
            self.stop_reference_heartbeat()
        except Exception:
            pass

    def start_lease_heartbeat(self) -> None:
        self.lease_heartbeat.start()

    def start_reference_heartbeat(self) -> None:
        if self.reference_heartbeat is not None:
            self.reference_heartbeat.start()

    def stop_reference_heartbeat(self) -> None:
        if self.reference_heartbeat is not None:
            self.reference_heartbeat.stop()

    def stop_lease_heartbeat(self) -> None:
        self.lease_heartbeat.stop()

    def stop(self) -> None:
        self.stop_reference_heartbeat()
        self.stop_lease_heartbeat()

    @property
    def lost(self) -> bool:
        return self.lease_lost.is_set()


@dataclass
class ProfileSupervisor:
    """The single owner of the egress profile Lease.

    ``ensure`` is the prepare-time path and requires a run fence; ``hold`` is
    the no-run maintenance path and returns a ``ProfileLeaseHandle`` whose
    ``assert_live`` a caller checks before each delete.
    """

    proxy: object
    settings: KubernetesSettings
    factory: GatewayFactory
    run_fence: Fence | None = None
    _check_generation_hook: Callable[[object, object], None] | None = field(
        default=None, repr=False)

    def _labels(self, profile_label: str) -> dict:
        return {
            "fabriek.io/profile": profile_label,
            "fabriek.io/role": "profile-lease",
        }

    def hold(self, profile_label: str) -> ProfileLeaseHandle:
        gateway = self.factory.create()
        key = ProfileKey(cluster_id="", namespace=self.settings.namespace,
                         profile_label=profile_label)
        guard = LeaseGuard(
            gateway, self.settings.namespace, key.lease_name(),
            new_holder("profile"), self.settings.leases,
            labels=self._labels(profile_label))
        guard.acquire()
        lost = threading.Event()
        heartbeat = LeaseHeartbeat(guard, self.settings.leases.renew_seconds,
                                   lost)
        heartbeat.start()
        return ProfileLeaseHandle(guard, heartbeat, lost)

    def ensure(self, profile, reference: RunReferenceStore) -> bool:
        if self.run_fence is None:
            raise BackendConfigurationError(
                "ProfileSupervisor.ensure requires a run fence")
        if not getattr(profile, "targets", ()):
            # A no-target profile publishes no reference and runs no proxy.
            return False
        handle = self.hold(profile.name)
        published = False
        try:
            self.run_fence()
            self.proxy.ensure(profile)
            handle.assert_live()
            self.run_fence()
            reference.publish()
            published = True
            self.run_fence()
            reference.set_generation(profile.digest)
            self.run_fence()
            self._check_generation(profile, reference)
            handle.assert_live()
            self.run_fence()
            reference.activate()
            return True
        except BaseException:
            if published:
                try:
                    reference.drain()
                    reference.delete()
                except Exception:
                    pass
            raise
        finally:
            handle.__exit__(None, None, None)

    def _check_generation(self, profile, reference) -> None:
        hook = getattr(self.proxy, "check_generation", None)
        if hook is not None:
            hook(profile)

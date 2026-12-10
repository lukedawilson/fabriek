"""Command serialization and background Lease/reference renewal.

``CommandQueue`` serializes the session lifecycle operations. The queue is
loop-aware: production runs every operation on one persistent loop, while a
test may drive each operation on a fresh loop; a new loop resets the worker.
``RunSupervisor`` renews the run Lease and the run reference independently of
the command queue, so a long execute keeps both alive. Lease loss is surfaced
to the session, which refuses further mutation.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from .lease import LeaseGuard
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
    lease: LeaseGuard
    reference: RunReferenceStore
    renew_seconds: float
    _tasks: list[asyncio.Task] = field(default_factory=list)
    lease_lost: bool = False
    reference_lost: bool = False

    def start(self) -> None:
        self.lease_lost = False
        self.reference_lost = False
        self._tasks = [
            asyncio.create_task(self._renew_lease()),
            asyncio.create_task(self._renew_reference()),
        ]

    async def _renew_lease(self) -> None:
        while True:
            await asyncio.sleep(self.renew_seconds)
            try:
                self.lease.renew()
            except Exception:
                self.lease_lost = True
                return

    async def _renew_reference(self) -> None:
        while True:
            await asyncio.sleep(self.renew_seconds)
            try:
                self.reference.renew()
            except Exception:
                try:
                    self.reference.recreate()
                except Exception:
                    self.reference_lost = True
                    return

    @property
    def lost(self) -> bool:
        return self.lease_lost

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        self._tasks = []


@dataclass
class ProfileSupervisor:
    lease: LeaseGuard
    _held: bool = False

    def acquire(self) -> None:
        self.lease.acquire()
        self._held = True

    def release(self) -> None:
        if not self._held:
            return
        try:
            self.lease.release()
        finally:
            self._held = False

    @property
    def held(self) -> bool:
        return self._held

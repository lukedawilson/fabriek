"""Independent Lease and reference heartbeats, the live fence, and accessors.

Heartbeats are daemon threads so a long synchronous archive or transfer on
the asyncio loop cannot starve renewal. Each heartbeat owns its guard or store
and its own gateway; the shared ``threading.Event`` carries only the lost
state. ``Fence`` is a best-effort live check: it is not a distributed
transaction, and the residual window between the check and the destructive
call is accepted by the design.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Callable, Protocol

from ..cluster.gateway import ClusterGateway
from ..errors import LeaseLostError
from .lease import LeaseGuard, new_holder
from .references import RunReferenceStore

__all__ = [
    "Fence",
    "GatewayFactory",
    "LeaseHeartbeat",
    "ProfileLeaseHandle",
    "ReferenceHeartbeat",
    "new_holder",
]


class GatewayFactory(Protocol):
    def create(self) -> ClusterGateway: ...


def _join(thread: threading.Thread | None, interval: float,
          timeout: float | None) -> None:
    if thread is None:
        return
    bound = timeout if timeout is not None else max(interval * 2.0, 5.0)
    thread.join(bound)


class LeaseHeartbeat:
    """Renew one Lease on a daemon thread, independent of the event loop."""

    def __init__(self, guard: LeaseGuard, interval: float,
                 lost: threading.Event,
                 stop: threading.Event | None = None,
                 on_lost: Callable[[], None] | None = None) -> None:
        self._guard = guard
        self._interval = max(float(interval), 0.001)
        self._lost = lost
        self._stop = stop or threading.Event()
        self._on_lost = on_lost
        self._thread: threading.Thread | None = None

    @property
    def on_lost(self) -> Callable[[], None] | None:
        return self._on_lost

    @on_lost.setter
    def on_lost(self, callback: Callable[[], None] | None) -> None:
        self._on_lost = callback

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="fabriek-lease-heartbeat")
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                self._guard.renew()
            except Exception:
                try:
                    self._guard.check()
                except LeaseLostError:
                    self._lost.set()
                    if self._on_lost is not None:
                        self._on_lost()
                    return
                except Exception:
                    continue

    def stop(self, timeout: float | None = None) -> None:
        self._stop.set()
        _join(self._thread, self._interval, timeout)
        self._thread = None


class ReferenceHeartbeat:
    """Renew only the run-reference ConfigMap; never recreate it."""

    def __init__(self, store: RunReferenceStore, interval: float,
                 lost: threading.Event,
                 stop: threading.Event | None = None) -> None:
        self._store = store
        self._interval = max(float(interval), 0.001)
        self._lost = lost
        self._stop = stop or threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="fabriek-reference-heartbeat")
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                self._store.renew()
            except Exception:
                try:
                    live = self._store.is_live()
                except Exception:
                    continue
                if not live:
                    self._lost.set()
                    return

    def stop(self, timeout: float | None = None) -> None:
        self._stop.set()
        _join(self._thread, self._interval, timeout)
        self._thread = None


class Fence:
    """A callable live guard: raise ``LeaseLostError`` unless still held."""

    def __init__(self, lost: threading.Event,
                 check: Callable[[], None]) -> None:
        self._lost = lost
        self._check = check

    def __call__(self) -> None:
        if self._lost.is_set():
            raise LeaseLostError(
                "the run Lease was lost; refusing further mutation "
                "(retryable)")
        self._check()


@dataclass
class ProfileLeaseHandle:
    lease: LeaseGuard
    heartbeat: LeaseHeartbeat
    lost: threading.Event

    def assert_live(self) -> None:
        if self.lost.is_set():
            raise LeaseLostError(
                "the egress profile Lease was lost; refusing further "
                "mutation (retryable)")
        self.lease.check()

    def __enter__(self) -> "ProfileLeaseHandle":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.heartbeat.stop()
        try:
            self.lease.release()
        except LeaseLostError:
            pass

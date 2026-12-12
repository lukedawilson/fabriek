"""Kubernetes Lease acquire, renew, release, and loss detection.

The run Lease is the cross-machine authority. Acquisition is contested: a
create race or a stale ``resourceVersion`` is a conflict to retry, not a
generic API failure. Takeover is only allowed when the Lease is provably dead,
so a corrupt ``renewTime`` can never be taken over. The Lease carries a
monotonic epoch in its ``fabriek.io/epoch`` annotation so a repeated prepare
can tell an unchanged claim from a takeover.
"""

from __future__ import annotations

import random
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from fabriek.plugin import BackendTimeoutError

from ..cluster.gateway import ClusterGateway, LeaseState
from ..errors import LeaseConflictError, LeaseLostError
from ..settings import LeaseSettings

_LEASE_API = "coordination.k8s.io/v1"
_EPOCH_ANNOTATION = "fabriek.io/epoch"
_SKEW_SECONDS = 5


def new_holder(kind: str) -> str:
    """Return a fresh holder token, never a PID and never a run id alone."""
    return f"{kind}:{uuid.uuid4().hex}"


def _iso(epoch: float | None = None) -> str:
    moment = datetime.fromtimestamp(
        epoch if epoch is not None else time.time(), tz=timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_renew_time(value: str) -> float | None:
    """Parse an RFC3339 ``renewTime``; ``None`` for empty or malformed."""
    text = (value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text).timestamp()
    except (ValueError, TypeError):
        return None


def lease_live(state: LeaseState, settings: LeaseSettings, now: float) -> bool:
    """Return ``False`` only when the Lease is provably dead.

    A malformed ``renewTime`` or a non-positive duration proves nothing, so it
    reads as live. Treating it as expired would let a corrupt Lease be taken
    over and would let prune delete a live stack.
    """
    duration = int(state.lease_duration_seconds or 0)
    if duration <= 0:
        return True
    renew = parse_renew_time(state.renew_time)
    if renew is None:
        return True
    return now <= renew + duration + _SKEW_SECONDS


def _read_epoch(state: LeaseState) -> int:
    raw = (state.annotations or {}).get(_EPOCH_ANNOTATION)
    if raw is None:
        return 0
    try:
        return max(int(raw), 0)
    except (TypeError, ValueError):
        return 0


@dataclass(frozen=True)
class AcquireResult:
    holder: str
    reacquired: bool
    resource_version: str
    epoch: int


@dataclass
class LeaseGuard:
    gateway: ClusterGateway
    namespace: str
    name: str
    holder: str
    settings: LeaseSettings
    labels: dict | None = None
    annotations: dict | None = None
    lost: bool = False
    resource_version: str | None = None
    epoch: int = 0

    def _expired(self, state: LeaseState) -> bool:
        return not lease_live(state, self.settings, time.time())

    def _manifest(self, epoch: int | None = None) -> dict:
        if epoch is None:
            epoch = self.epoch or 1
        annotations = {_EPOCH_ANNOTATION: str(epoch)}
        if self.annotations:
            annotations.update(self.annotations)
        return {
            "apiVersion": _LEASE_API,
            "kind": "Lease",
            "metadata": {
                "name": self.name,
                "namespace": self.namespace,
                "labels": dict(self.labels or {}),
                "annotations": annotations,
            },
            "spec": {
                "holderIdentity": self.holder,
                "leaseDurationSeconds": self.settings.duration_seconds,
                "acquireTime": _iso(),
                "renewTime": _iso(),
            },
        }

    def _accepted(self, state: LeaseState, *, epoch: int,
                  reacquired: bool) -> AcquireResult:
        self.resource_version = state.resource_version
        self.epoch = epoch
        self.lost = False
        return AcquireResult(self.holder, reacquired, state.resource_version,
                             epoch)

    def _wait(self, deadline: float, delay: float) -> float:
        now = time.monotonic()
        if now >= deadline:
            raise BackendTimeoutError(
                f"timed out acquiring the run Lease {self.name!r}")
        pause = min(delay, deadline - now)
        pause += random.uniform(0.0, min(pause, 1.0) * 0.25)
        time.sleep(min(pause, max(deadline - now, 0.0)))
        return min(delay * 2, 1.0)

    def acquire(self) -> AcquireResult:
        deadline = time.monotonic() + self.settings.acquire_timeout_seconds
        delay = 0.05
        while True:
            existing = self.gateway.get_lease(self.name, self.namespace)
            if existing is None:
                try:
                    state = self.gateway.create_lease(self._manifest(1))
                except LeaseConflictError:
                    delay = self._wait(deadline, delay)
                    continue
                return self._accepted(state, epoch=1, reacquired=False)
            stored = _read_epoch(existing)
            if existing.holder_identity == self.holder and not self._expired(
                    existing):
                return self._accepted(existing, epoch=stored,
                                      reacquired=False)
            if self._expired(existing):
                epoch = stored + 1
                try:
                    state = self.gateway.update_lease(
                        self.name, self.namespace, self._manifest(epoch),
                        existing.resource_version)
                except LeaseConflictError:
                    delay = self._wait(deadline, delay)
                    continue
                return self._accepted(state, epoch=epoch, reacquired=True)
            delay = self._wait(deadline, delay)

    def renew(self) -> AcquireResult:
        existing = self.gateway.get_lease(self.name, self.namespace)
        if existing is None or existing.holder_identity != self.holder:
            self.lost = True
            raise LeaseLostError(f"lost the run Lease {self.name!r}")
        if self._expired(existing):
            self.lost = True
            raise LeaseLostError(
                f"the run Lease {self.name!r} expired before renewal")
        epoch = _read_epoch(existing) or self.epoch
        try:
            state = self.gateway.update_lease(
                self.name, self.namespace, self._manifest(epoch),
                existing.resource_version)
        except LeaseConflictError:
            existing = self.gateway.get_lease(self.name, self.namespace)
            if existing is None or existing.holder_identity != self.holder:
                self.lost = True
                raise LeaseLostError(f"lost the run Lease {self.name!r}")
            try:
                state = self.gateway.update_lease(
                    self.name, self.namespace, self._manifest(epoch),
                    existing.resource_version)
            except LeaseConflictError as exc:
                self.lost = True
                raise LeaseLostError(
                    f"lost the run Lease {self.name!r} during renewal"
                ) from exc
        return self._accepted(state, epoch=epoch, reacquired=False)

    def release(self) -> None:
        existing = self.gateway.get_lease(self.name, self.namespace)
        if existing is None or existing.holder_identity != self.holder:
            return
        try:
            self.gateway.delete_lease(self.name, self.namespace,
                                      existing.resource_version)
        except LeaseConflictError:
            existing = self.gateway.get_lease(self.name, self.namespace)
            if existing is None or existing.holder_identity != self.holder:
                return
            try:
                self.gateway.delete_lease(self.name, self.namespace,
                                          existing.resource_version)
            except LeaseConflictError as exc:
                raise LeaseLostError(
                    f"could not release the run Lease {self.name!r}") from exc

    def check(self) -> None:
        existing = self.gateway.get_lease(self.name, self.namespace)
        if existing is None or existing.holder_identity != self.holder:
            self.lost = True
            raise LeaseLostError(f"lost the run Lease {self.name!r}")
        if self._expired(existing):
            self.lost = True
            raise LeaseLostError(f"the run Lease {self.name!r} expired")
        self.resource_version = existing.resource_version
        stored = _read_epoch(existing)
        if stored:
            self.epoch = stored
        self.lost = False

"""Kubernetes Lease acquire, renew, release, and loss detection."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fabriek.plugin import BackendExecutionError, BackendTimeoutError

from ..cluster.gateway import ClusterGateway
from ..settings import LeaseSettings

_LEASE_API = "coordination.k8s.io/v1"
_SKEW_SECONDS = 5


def _iso(epoch: float | None = None) -> str:
    moment = datetime.fromtimestamp(
        epoch if epoch is not None else time.time(), tz=timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _parse(value: str) -> float:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return 0.0


@dataclass
class LeaseGuard:
    gateway: ClusterGateway
    namespace: str
    name: str
    holder: str
    settings: LeaseSettings
    labels: dict | None = None
    lost: bool = False
    resource_version: str | None = None

    def _expired(self, state) -> bool:
        deadline = _parse(state.renew_time) + state.lease_duration_seconds
        return deadline + _SKEW_SECONDS < time.time()

    def _manifest(self) -> dict:
        return {
            "apiVersion": _LEASE_API,
            "kind": "Lease",
            "metadata": {"name": self.name, "namespace": self.namespace,
                         "labels": dict(self.labels or {})},
            "spec": {
                "holderIdentity": self.holder,
                "leaseDurationSeconds": self.settings.duration_seconds,
                "acquireTime": _iso(),
                "renewTime": _iso(),
            },
        }

    def acquire(self) -> None:
        deadline = time.time() + self.settings.acquire_timeout_seconds
        while True:
            existing = self.gateway.get_lease(self.name, self.namespace)
            if existing is None:
                state = self.gateway.create_lease(self._manifest())
                self.resource_version = state.resource_version
                self.lost = False
                return
            if existing.holder_identity == self.holder:
                self.resource_version = existing.resource_version
                self.lost = False
                return
            if self._expired(existing):
                state = self.gateway.update_lease(
                    self.name, self.namespace, self._manifest(),
                    existing.resource_version)
                self.resource_version = state.resource_version
                self.lost = False
                return
            if time.time() >= deadline:
                raise BackendTimeoutError(
                    f"timed out acquiring the run Lease {self.name!r}")
            time.sleep(0.5)

    def renew(self) -> None:
        existing = self.gateway.get_lease(self.name, self.namespace)
        if existing is None or existing.holder_identity != self.holder:
            self.lost = True
            raise BackendExecutionError(
                f"lost the run Lease {self.name!r}")
        manifest = self._manifest()
        state = self.gateway.update_lease(
            self.name, self.namespace, manifest, existing.resource_version)
        self.resource_version = state.resource_version
        self.lost = False

    def release(self) -> None:
        existing = self.gateway.get_lease(self.name, self.namespace)
        if existing is None or existing.holder_identity != self.holder:
            return
        self.gateway.delete_lease(self.name, self.namespace,
                                  existing.resource_version)

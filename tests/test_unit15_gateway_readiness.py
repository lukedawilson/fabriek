"""Deployment readiness reaches the gateway with typed status facts."""

from __future__ import annotations

import types

from fabriek_kubernetes.cluster.gateway import (DeploymentStatus,
                                                RealClusterGateway)
from tests.support.unit15_fake_gateway import FakeClusterGateway


def test_fake_gateway_reports_a_ready_deployment():
    gateway = FakeClusterGateway()
    gateway.apply_deployment({"metadata": {"name": "fk-proxy-a"}})
    status = gateway.get_deployment_status("fabriek", "fk-proxy-a")
    assert status == DeploymentStatus(1, 1, 1, 1, 1)


def test_missing_deployment_status_is_none():
    assert FakeClusterGateway().get_deployment_status("fabriek", "gone") is None


def test_stale_status_overrides():
    gateway = FakeClusterGateway()
    gateway.apply_deployment({"metadata": {"name": "fk-proxy-a"}})
    gateway.set_deployment_status("fk-proxy-a", generation=2,
                                  observed_generation=2,
                                  ready_replicas=1, available_replicas=1,
                                  updated_replicas=0)
    status = gateway.get_deployment_status("fabriek", "fk-proxy-a")
    assert status.updated_replicas == 0


class _ApiError(Exception):
    def __init__(self, status: int) -> None:
        super().__init__(f"status {status}")
        self.status = status


def _deployment(generation=3, observed=3, ready=1, available=1, updated=1):
    return types.SimpleNamespace(
        metadata=types.SimpleNamespace(generation=generation),
        status=types.SimpleNamespace(
            observed_generation=observed, ready_replicas=ready,
            available_replicas=available, updated_replicas=updated))


def _gateway(apps):
    class _Empty:
        def __init__(self, *args, **kwargs):
            pass

    client = types.SimpleNamespace(
        CoreV1Api=_Empty, BatchV1Api=_Empty, NetworkingV1Api=_Empty,
        AppsV1Api=lambda *args, **kwargs: apps,
        CoordinationV1Api=_Empty, AuthorizationV1Api=_Empty,
        StorageV1Api=_Empty, VersionApi=_Empty)
    return RealClusterGateway(client)


def test_real_gateway_maps_deployment_status():
    class _Apps:
        def read_namespaced_deployment(self, name, namespace):
            return _deployment()

    status = _gateway(_Apps()).get_deployment_status("fabriek", "fk-proxy-a")
    assert status == DeploymentStatus(3, 3, 1, 1, 1)


def test_real_gateway_maps_404_to_none():
    class _Apps:
        def read_namespaced_deployment(self, name, namespace):
            raise _ApiError(404)

    assert _gateway(_Apps()).get_deployment_status("fabriek", "gone") is None

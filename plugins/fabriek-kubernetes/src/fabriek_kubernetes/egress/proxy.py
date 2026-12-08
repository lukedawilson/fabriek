"""Profile-scoped trusted egress proxy resources."""

from __future__ import annotations

import time
from dataclasses import dataclass

from fabriek.plugin import BackendCleanupError, BackendExecutionError

from ..cluster.gateway import ClusterGateway
from ..manifests import ManifestRenderer
from ..settings import KubernetesSettings
from .profiles import EgressProfile

_KINDS = ("Deployment", "Service", "ConfigMap", "NetworkPolicy")


@dataclass(frozen=True)
class EgressProxyHandle:
    deployment: str
    service: str
    config_map: str
    network_policy: str
    namespace: str
    profile_digest: str


class EgressProxyInstaller:
    def __init__(self, gateway: ClusterGateway, settings: KubernetesSettings,
                 renderer: ManifestRenderer | None = None) -> None:
        self._gateway = gateway
        self._settings = settings
        self._renderer = renderer or ManifestRenderer()

    def ensure(self, profile: EgressProfile) -> EgressProxyHandle:
        config_map = self._renderer.proxy_config_map(profile, self._settings)
        service = self._renderer.proxy_service(profile, self._settings)
        network_policy = self._renderer.proxy_network_policy(
            profile, self._settings)
        deployment = self._renderer.proxy_deployment(profile, self._settings)
        self._gateway.replace_config_map(config_map)
        self._gateway.replace_service(service)
        self._gateway.replace_network_policy(network_policy)
        self._gateway.replace_deployment(deployment)
        name = f"fk-proxy-{profile.label_value[:12]}"
        if not self._wait_ready(name):
            raise BackendExecutionError(
                f"egress proxy {name!r} did not become available within "
                f"{self._settings.timeouts.proxy_ready_seconds:.0f}s")
        return EgressProxyHandle(
            deployment=name, service=name, config_map=name,
            network_policy=name, namespace=self._settings.namespace,
            profile_digest=profile.digest)

    def _wait_ready(self, name: str) -> bool:
        timeout = self._settings.timeouts.proxy_ready_seconds
        deadline = time.monotonic() + timeout
        while True:
            if self._gateway.deployment_ready(name, self._settings.namespace):
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)

    def prune(self, active_profiles: set[str]) -> tuple[str, ...]:
        """Delete proxy stacks whose profile label is not referenced.

        ``active_profiles`` holds profile ``label_value`` strings, the same
        value rendered into every proxy label and selector. A resource counts
        as removed only after a get/list confirms the whole stack is absent.
        """
        selector = "fabriek.io/role=egress-proxy"
        resources = self._gateway.list_by_role(
            self._settings.namespace, selector, "egress-proxy")
        stale: dict[str, str] = {}
        for resource in resources:
            if resource.labels.get("fabriek.io/profile") in active_profiles:
                continue
            stale[resource.name] = resource.kind
        removed: list[str] = []
        failures: list[str] = []
        for name in stale:
            try:
                self._delete_stack(name)
            except Exception as exc:
                failures.append(f"{name}: {type(exc).__name__}: {exc}")
                continue
            if self._confirmed_absent(name):
                removed.append(name)
            else:
                failures.append(f"{name}: still present after deletion")
        if failures:
            raise BackendCleanupError(
                "could not prune egress proxy resources: "
                + "; ".join(sorted(failures)))
        return tuple(removed)

    def _delete_stack(self, name: str) -> None:
        namespace = self._settings.namespace
        self._gateway.delete_deployment(name, namespace)
        self._gateway.delete_service(name, namespace)
        self._gateway.delete_config_map(name, namespace)
        self._gateway.delete_network_policy(name, namespace)

    def _confirmed_absent(self, name: str) -> bool:
        deadline = time.monotonic() + self._settings.timeouts.cleanup_seconds
        for kind in _KINDS:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            if not self._gateway.wait_for_absent(
                    kind, name, self._settings.namespace, remaining):
                return False
        return True

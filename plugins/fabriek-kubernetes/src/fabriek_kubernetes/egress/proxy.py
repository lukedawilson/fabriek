"""Profile-scoped trusted egress proxy resources."""

from __future__ import annotations

import time
from dataclasses import dataclass

from fabriek.plugin import BackendCleanupError, BackendExecutionError

from .. import teardown
from ..cluster.gateway import ClusterGateway, ResourceState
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

        ``active_profiles`` holds profile ``label_value`` strings. Every
        resource for a name is grouped before filtering: if any sibling is
        active the whole name is skipped, and otherwise every sibling must
        carry the same non-empty profile label or the prune fails closed
        before deleting anything.
        """
        namespace = self._settings.namespace
        selector = "fabriek.io/role=egress-proxy"
        resources = self._gateway.list_by_role(namespace, selector,
                                               "egress-proxy")
        grouped: dict[str, list[ResourceState]] = {}
        for resource in resources:
            grouped.setdefault(resource.name, []).append(resource)
        stale: dict[str, str] = {}
        for name, items in grouped.items():
            labels = {item.labels.get("fabriek.io/profile")
                      for item in items}
            if any(label in active_profiles for label in labels if label):
                continue
            if len(labels) != 1 or None in labels or "" in labels:
                raise BackendCleanupError(
                    f"proxy stack {name!r} does not carry one consistent "
                    "non-empty fabriek.io/profile label; refusing to prune it")
            stale[name] = next(iter(labels))
        if not stale:
            return ()
        deadline = time.monotonic() + self._settings.timeouts.cleanup_seconds
        removed: list[str] = []
        failures: list[str] = []
        for name, label in stale.items():
            try:
                self._delete_stack(name, label, namespace, deadline)
            except Exception as exc:
                failures.append(f"{name}: {type(exc).__name__}: {exc}")
                continue
            if self._confirmed_absent(name, namespace, deadline):
                removed.append(name)
            else:
                failures.append(f"{name}: still present after deletion")
        if failures:
            raise BackendCleanupError(
                "could not prune egress proxy resources: "
                + "; ".join(sorted(failures)))
        return tuple(removed)

    def _delete_stack(self, name: str, label: str, namespace: str,
                      deadline: float) -> None:
        def _call(action, *args) -> None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise BackendCleanupError(
                    f"the cleanup deadline expired before deleting {name!r}")
            action(*args, timeout=min(remaining,
                                      self._settings.timeouts.api_seconds))

        _call(self._gateway.delete_deployment, name, namespace)
        selectors = [
            f"fabriek.io/role=egress-proxy,"
            f"fabriek.io/profile={label}",
        ]
        budget = deadline - time.monotonic()
        if budget <= 0:
            raise BackendCleanupError(
                f"the cleanup deadline expired before waiting for {name!r} "
                "proxy pods")
        remaining = teardown.wait_for_pods_absent(
            self._gateway, namespace, selectors, deadline,
            call_timeout=min(budget, self._settings.timeouts.api_seconds))
        if remaining:
            raise BackendCleanupError(
                f"proxy pods for {name!r} did not terminate before the "
                "cleanup deadline; preserving the Service, ConfigMap, and "
                "NetworkPolicy")
        _call(self._gateway.delete_service, name, namespace)
        _call(self._gateway.delete_config_map, name, namespace)
        _call(self._gateway.delete_network_policy, name, namespace)

    def _confirmed_absent(self, name: str, namespace: str,
                          deadline: float) -> bool:
        for kind in _KINDS:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            per_call = min(remaining, self._settings.timeouts.api_seconds)
            if not self._gateway.wait_for_absent(
                    kind, name, namespace, per_call):
                return False
        return True

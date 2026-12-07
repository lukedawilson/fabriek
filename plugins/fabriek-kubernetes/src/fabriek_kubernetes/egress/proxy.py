"""Profile-scoped trusted egress proxy resources."""

from __future__ import annotations

from dataclasses import dataclass

from ..cluster.gateway import ClusterGateway
from ..manifests import ManifestRenderer
from ..settings import KubernetesSettings
from .profiles import EgressProfile


@dataclass(frozen=True)
class EgressProxyHandle:
    deployment: str
    service: str
    config_map: str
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
        deployment = self._renderer.proxy_deployment(profile, self._settings)
        self._gateway.apply_config_map(config_map)
        self._gateway.apply_service(service)
        self._gateway.apply_deployment(deployment)
        name = f"fk-proxy-{profile.digest[:12]}"
        return EgressProxyHandle(
            deployment=name, service=name, config_map=name,
            namespace=self._settings.namespace,
            profile_digest=profile.digest)

    def prune(self, active_profiles: set[str]) -> tuple[str, ...]:
        """Delete proxy resources whose profile digest is not referenced."""
        selector = "fabriek.io/role=egress-proxy"
        removed: list[str] = []
        resources = self._gateway.list_by_role(
            self._settings.namespace, selector, "egress-proxy")
        for resource in resources:
            digest = resource.labels.get("fabriek.io/profile", "")
            if digest in active_profiles:
                continue
            name = resource.name
            for delete in (
                    self._gateway.delete_deployment,
                    self._gateway.delete_service,
                    self._gateway.delete_config_map):
                try:
                    delete(name, self._settings.namespace)
                except Exception:
                    continue
            removed.append(name)
        return tuple(removed)

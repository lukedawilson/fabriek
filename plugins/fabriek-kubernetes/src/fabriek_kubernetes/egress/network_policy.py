"""The one per-run NetworkPolicy: deny by default, DNS and proxy only."""

from __future__ import annotations

from ..cluster.gateway import ClusterGateway
from ..identity import ResourceIdentity
from ..manifests import ManifestRenderer
from ..settings import KubernetesSettings
from .profiles import EgressProfile


class NetworkPolicyFactory:
    def __init__(self, gateway: ClusterGateway,
                 settings: KubernetesSettings,
                 identity: ResourceIdentity,
                 renderer: ManifestRenderer | None = None) -> None:
        self._gateway = gateway
        self._settings = settings
        self._identity = identity
        self._renderer = renderer or ManifestRenderer()

    def apply(self, profile: EgressProfile | None) -> str:
        manifest = self._renderer.network_policy(
            self._identity, self._settings, profile)
        self._gateway.apply_network_policy(manifest)
        return self._identity.name("netpol")

    def delete(self) -> None:
        self._gateway.delete_network_policy(
            self._identity.name("netpol"), self._settings.namespace)

"""Pipeline extension that registers the Kubernetes backend provider."""

from __future__ import annotations

from .provider import KubernetesBackendProvider

SOURCE = "fabriek_kubernetes.extension:KubernetesExtension"


class KubernetesExtension:
    name = "kubernetes"

    def register(self, registry) -> None:
        provider = KubernetesBackendProvider()
        provider.check_version()
        registry.add_backend(provider, source=SOURCE)

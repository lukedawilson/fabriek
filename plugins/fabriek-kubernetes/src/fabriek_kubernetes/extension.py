"""Explicit pipeline extension that registers the Kubernetes provider.

The operator names this class in the pipeline ``extensions:`` list; there is no
Python entry-point discovery.
"""

from __future__ import annotations

from .provider import KubernetesBackendProvider

SOURCE = "fabriek_kubernetes.extension:KubernetesExtension"


class KubernetesExtension:
    name = "kubernetes"

    def register(self, registry) -> None:
        provider = KubernetesBackendProvider()
        provider.check_version()
        registry.add_backend(provider, source=SOURCE)

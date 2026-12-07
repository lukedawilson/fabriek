"""Private Kubernetes/AKS execution backend plugin for fabriek.

The package implements the public :mod:`fabriek.plugin` provider and session
contract and owns Kubernetes credentials, run-scoped resources, logs, egress,
and cleanup. It never imports a Fabriek internal package and never becomes a
second control plane.
"""

from .extension import KubernetesExtension
from .provider import KubernetesBackendProvider

__all__ = ["KubernetesExtension", "KubernetesBackendProvider"]

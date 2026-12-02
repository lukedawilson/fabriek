"""Cluster-mode control plane (unit 6).

Local mode is unchanged behind the :class:`fabriek.engine.isolation.Sandbox`
interface; this package adds the Kubernetes-backed execution path, the
submission API with its SQLite run store, workers, cluster secrets, GitHub and
Teams reporting, and the deploy manifests. The Kubernetes client is an
optional ``[cloud]`` dependency and is imported lazily so a local install can
import this package without it.
"""

from __future__ import annotations

__all__ = [
    "K8sBackend",
    "K8sBackendConfig",
    "RunStore",
]

from .k8s_backend import K8sBackend, K8sBackendConfig
from .run_store import RunStore

"""Cluster credential resolution and the client factory seam.

``ClusterCredentials`` is a redacted value. ``CredentialResolver`` validates
exactly one kubeconfig source and hands the value to a ``ClientFactory`` that
builds the gateway. Only the real gateway imports the Kubernetes client.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from fabriek.plugin import BackendAuthenticationError

from .settings import KubernetesSettings


@dataclass(frozen=True)
class ClusterCredentials:
    kubeconfig_path: str | None = None
    kubeconfig_content: str | None = None
    context: str | None = None
    namespace: str = ""

    def __repr__(self) -> str:
        source = "path" if self.kubeconfig_path else (
            "content" if self.kubeconfig_content else "none")
        return (
            f"ClusterCredentials(source={source!r}, context={self.context!r}, "
            f"namespace={self.namespace!r}, kubeconfig_path=<redacted>, "
            "kubeconfig_content=<redacted>)"
        )

    __str__ = __repr__


class ClientFactory(Protocol):
    def create(self, credentials: ClusterCredentials): ...


def _expand(path: str) -> str:
    return os.path.expanduser(path)


class CredentialResolver:
    """Validate credentials and build the gateway through the factory."""

    def __init__(self, client_factory: ClientFactory) -> None:
        self._client_factory = client_factory

    def resolve(self, settings: KubernetesSettings):
        credentials = self.credentials(settings)
        try:
            return self._client_factory.create(credentials)
        except BackendAuthenticationError:
            raise
        except Exception as exc:  # factory failures are auth failures
            raise BackendAuthenticationError(
                "could not build a Kubernetes client from the supplied "
                "kubeconfig") from exc

    def credentials(self, settings: KubernetesSettings) -> ClusterCredentials:
        if settings.kubeconfig_path and settings.kubeconfig_content:
            raise BackendAuthenticationError(
                "backend_config must supply exactly one kubeconfig source")
        if not settings.kubeconfig_path and not settings.kubeconfig_content:
            raise BackendAuthenticationError(
                "backend_config must supply 'kubeconfig' or "
                "'kubeconfig_content'")
        path = None
        content = None
        if settings.kubeconfig_path:
            path = _expand(settings.kubeconfig_path)
            if not os.path.isfile(path) or not os.access(path, os.R_OK):
                raise BackendAuthenticationError(
                    "backend_config key 'kubeconfig' is missing or unreadable: "
                    f"{settings.kubeconfig_path!r}")
        if settings.kubeconfig_content:
            content = settings.kubeconfig_content
            if "clusters:" not in content:
                raise BackendAuthenticationError(
                    "backend_config key 'kubeconfig_content' is not a "
                    "kubeconfig document")
        return ClusterCredentials(
            kubeconfig_path=path,
            kubeconfig_content=content,
            context=settings.context,
            namespace=settings.namespace,
        )

    def require_credentials(self, settings: KubernetesSettings) -> None:
        """Conformance hook: raise for missing credentials."""
        if not settings.has_kubeconfig:
            raise BackendAuthenticationError(
                "backend_config must supply 'kubeconfig' or "
                "'kubeconfig_content'")
        self.credentials(settings)

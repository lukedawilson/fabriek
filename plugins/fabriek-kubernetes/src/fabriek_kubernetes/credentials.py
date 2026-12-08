"""Kubeconfig resolution for the Kubernetes backend.

The plugin owns authentication: it reads exactly the kubeconfig source named
in ``backend_config`` and never merges ``os.environ``, reads ``KUBECONFIG``,
or accepts a Fabriek control-plane token. A redacted :class:`ClusterCredentials`
value crosses into the gateway factory; no other component sees credentials.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from fabriek.plugin import BackendAuthenticationError

from .settings import KubernetesSettings


@dataclass(frozen=True)
class ClusterCredentials:
    """A resolved kubeconfig source with a redacted representation."""

    kubeconfig_path: str | None = None
    kubeconfig_content: str | None = None
    context: str | None = None
    namespace: str | None = None

    def __repr__(self) -> str:
        path = "set" if self.kubeconfig_path else "none"
        content = "set" if self.kubeconfig_content else "none"
        return (
            "ClusterCredentials("
            f"kubeconfig_path={path!r}, kubeconfig_content={content!r}, "
            f"context={self.context!r}, namespace={self.namespace!r})"
        )

    __str__ = __repr__


class ClientFactory(Protocol):
    """Build a cluster gateway from resolved credentials."""

    def create(self, credentials: ClusterCredentials, *,
               request_timeout: float | None = None) -> object: ...


class CredentialResolver:
    def __init__(self, client_factory: ClientFactory | None = None) -> None:
        self._client_factory = client_factory

    def require_credentials(self, settings: KubernetesSettings | None) -> ClusterCredentials:
        """Return a resolved credential value or raise ``BackendAuthenticationError``.

        This is the conformance hook: a settings value with neither a
        kubeconfig path nor inline content fails before any cluster call.
        """
        if settings is None or not (
                settings.kubeconfig_path or settings.kubeconfig_content):
            raise BackendAuthenticationError(
                "a kubeconfig path or kubeconfig_content is required in "
                "backend_config")
        return self.resolve_credentials(settings)

    def resolve_credentials(self, settings: KubernetesSettings) -> ClusterCredentials:
        if bool(settings.kubeconfig_path) == bool(settings.kubeconfig_content):
            raise BackendAuthenticationError(
                "exactly one kubeconfig source is required")
        path = settings.kubeconfig_path
        resolved_path: str | None = None
        if path:
            expanded = Path(os.path.expanduser(path))
            if not expanded.is_file():
                raise BackendAuthenticationError(
                    f"kubeconfig {path!r} is missing or is not a file")
            try:
                expanded.read_text(encoding="utf-8")
            except OSError as exc:
                raise BackendAuthenticationError(
                    f"kubeconfig {path!r} is not readable: {exc.strerror}") from exc
            resolved_path = str(expanded)
        return ClusterCredentials(
            kubeconfig_path=resolved_path,
            kubeconfig_content=settings.kubeconfig_content,
            context=settings.context,
            namespace=settings.namespace,
        )

    def resolve(self, settings: KubernetesSettings) -> object:
        """Resolve credentials and build the cluster gateway."""
        credentials = self.require_credentials(settings)
        if self._client_factory is None:
            raise BackendAuthenticationError(
                "no Kubernetes client factory is configured; install the "
                "pinned kubernetes client or inject one")
        try:
            return self._client_factory.create(
                credentials,
                request_timeout=settings.timeouts.api_seconds)
        except BackendAuthenticationError:
            raise
        except Exception as exc:
            raise BackendAuthenticationError(
                f"could not build a Kubernetes client from the kubeconfig: "
                f"{type(exc).__name__}") from exc

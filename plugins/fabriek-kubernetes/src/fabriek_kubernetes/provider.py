"""The Kubernetes backend provider: a factory, never a service."""

from __future__ import annotations

import importlib.metadata
import re

from fabriek.plugin import (
    API_VERSION,
    BackendAuthenticationError,
    BackendCapabilities,
    BackendOpenRequest,
    BackendSession,
    BackendVersionError,
)

from .cluster.gateway import KubernetesClientFactory
from .credentials import ClientFactory, CredentialResolver
from .identity import ResourceIdentity
from .session import KubernetesBackendSession
from .settings import SettingsResolver
from .workspace.policy import WorkspacePolicyDecoder

SUPPORTED_FABRIEK = ">=2.0.0,<3"
_MINIMUM_VERSION = (2, 0, 0)
_MAXIMUM_MAJOR = 3

_VERSION_RE = re.compile(r"^(\d+)\.(\d+)(?:\.(\d+))?")


def _parse_version(value: str) -> tuple[int, int, int]:
    match = _VERSION_RE.match(value.strip())
    if not match:
        raise BackendVersionError(
            f"could not parse the installed fabriek version {value!r}")
    return (int(match.group(1)), int(match.group(2)),
            int(match.group(3) or 0))


class KubernetesBackendProvider:
    name = "kubernetes"
    api_version = API_VERSION
    capabilities = BackendCapabilities(
        cancellation=True,
        workspace_import=True,
        workspace_export=True,
        remote_durable_status=False,
    )
    requires_credentials = True
    supported_fabriek = SUPPORTED_FABRIEK

    def __init__(self, client_factory: ClientFactory | None = None) -> None:
        self._client_factory = client_factory or KubernetesClientFactory()
        self._settings = SettingsResolver()
        self._policy = WorkspacePolicyDecoder()

    def check_version(self) -> None:
        try:
            installed = importlib.metadata.version("fabriek")
        except importlib.metadata.PackageNotFoundError as exc:
            raise BackendVersionError(
                "the fabriek distribution is not installed; this plugin "
                f"supports {SUPPORTED_FABRIEK}") from exc
        version = _parse_version(installed)
        if version[0] >= _MAXIMUM_MAJOR or version < _MINIMUM_VERSION:
            raise BackendVersionError(
                f"fabriek-kubernetes supports fabriek {SUPPORTED_FABRIEK}, "
                f"but the installed version is {installed}")

    def open(self, request: BackendOpenRequest) -> BackendSession:
        self.check_version()
        settings = self._settings.resolve(request.config)
        resolver = CredentialResolver(self._client_factory)
        credentials = resolver.require_credentials(settings)
        gateway = resolver.resolve(settings)
        policy = self._policy.decode(request.metadata, request.workspace)
        identity = ResourceIdentity.create(request, settings)
        return KubernetesBackendSession(
            request, settings, gateway, identity, policy,
            credentials=credentials)

    def conformance_missing_credential(self) -> None:
        self.check_version()
        raise BackendAuthenticationError(
            "a kubeconfig path or kubeconfig_content is required in "
            "backend_config")

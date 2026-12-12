"""The Kubernetes backend provider.

A factory, not a service: it validates configuration and credentials, decodes
the workspace policy, builds the run identity, and returns one session. It
creates no cluster resources.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import uuid

from fabriek.plugin import (
    API_VERSION,
    BackendAuthenticationError,
    BackendCapabilities,
    BackendOpenRequest,
    BackendVersionError,
)

from .credentials import ClientFactory, CredentialResolver
from .execution.logs import LogStreamer
from .identity import ResourceIdentity
from .session import KubernetesBackendSession
from .settings import SettingsResolver
from .workspace.policy import WorkspacePolicyDecoder

SUPPORTED_FABRIEK = ">=2.0.0,<3"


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
        if client_factory is None:
            from .cluster.gateway import RealClientFactory
            client_factory = RealClientFactory()
        self._client_factory = client_factory

    def check_version(self) -> None:
        try:
            installed = importlib.metadata.version("fabriek")
        except importlib.metadata.PackageNotFoundError:
            return
        major = installed.split(".", 1)[0]
        if not major.isdigit() or not (2 <= int(major) < 3):
            raise BackendVersionError(
                f"fabriek-kubernetes requires Fabriek {SUPPORTED_FABRIEK}; "
                f"installed Fabriek is {installed}")

    def open(self, request: BackendOpenRequest):
        self.check_version()
        settings = SettingsResolver().resolve(request.config)
        resolver = CredentialResolver(self._client_factory)
        gateway_factory = resolver.gateway_factory(settings)
        gateway = gateway_factory.create()
        policy = WorkspacePolicyDecoder().decode(
            request.metadata, request.workspace)
        session_id = uuid.uuid4().hex[:16]
        identity = ResourceIdentity.create(
            request, settings, session_id=session_id)
        logs = LogStreamer()
        logs.redact(self._credential_material(settings))
        return KubernetesBackendSession(
            request, settings, gateway, identity, policy, logs,
            gateway_factory=gateway_factory)

    @staticmethod
    def _credential_material(settings) -> tuple[str, ...]:
        values = []
        if settings.kubeconfig_content:
            values.append(settings.kubeconfig_content)
        return tuple(values)

    def conformance_missing_credential(self) -> None:
        raise BackendAuthenticationError(
            "backend_config must supply 'kubeconfig' or 'kubeconfig_content'")

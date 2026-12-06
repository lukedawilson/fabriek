"""Bundled local backend provider and extension.

The provider is a normal public plugin: it declares the public API version and
capabilities and opens one run-scoped session. The extension registers it
through the same ``module:Class`` path an external plugin uses.
"""

from __future__ import annotations

from fabriek.plugin import (
    API_VERSION,
    BackendCapabilities,
    BackendOpenRequest,
    BackendSession,
)

from .session import LocalBackendSession


class LocalBackendProvider:
    """Named factory for one run-scoped host-process session."""

    name = "local"
    api_version = API_VERSION
    capabilities = BackendCapabilities()

    def open(self, request: BackendOpenRequest) -> BackendSession:
        return LocalBackendSession(request)


class LocalBackendExtension:
    """Pipeline extension that registers the bundled local backend."""

    name = "local"

    def register(self, registry) -> None:
        registry.add_backend(
            LocalBackendProvider(),
            source="fabriek.plugins.local:LocalBackendExtension")

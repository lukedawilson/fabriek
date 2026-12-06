"""Thin test wrapper over the bundled local backend plugin.

The execution implementation is shipped as ``fabriek.plugins.local``; these
aliases keep the unit-7 test seam (name ``host``) stable while proving the
same code path the public plugin uses.
"""

from __future__ import annotations

from fabriek.plugin import (
    API_VERSION,
    BackendCapabilities,
    BackendOpenRequest,
    BackendSession,
)
from fabriek.plugins.local import LocalBackendProvider, LocalBackendSession

__all__ = [
    "HostProcessBackendProvider",
    "HostProcessBackendSession",
]


class HostProcessBackendSession(LocalBackendSession):
    """Local backend session under the unit-7 ``host`` name."""

    backend_name = "host"


class HostProcessBackendProvider(LocalBackendProvider):
    """Named factory for the test-only ``host`` backend."""

    name = "host"
    api_version = API_VERSION
    capabilities = BackendCapabilities()

    def open(self, request: BackendOpenRequest) -> BackendSession:
        return HostProcessBackendSession(request)

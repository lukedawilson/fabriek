"""Provider factory for the built-in container backend.

The provider depends on ``fabriek.core`` only. The run-scoped sandbox factory
is injected by the engine composition root, so this adapter never imports the
engine (the dependency direction points adapter -> core).
"""

from __future__ import annotations

from typing import Callable

from fabriek.core.backend import (
    BackendCapabilities,
    BackendOpenRequest,
    BackendError,
    BackendSession,
)

from .session import DockerBackendSession, RequestAdapter

SandboxFactory = Callable[[BackendOpenRequest], object]


def _missing_factory(_request: BackendOpenRequest) -> object:
    raise BackendError(
        "container backend session requires a sandbox_factory injection; "
        "the engine composition root supplies one")


class DockerBackendProvider:
    """Named factory for one run-scoped container session."""

    name = "docker"
    capabilities = BackendCapabilities()

    def __init__(self, sandbox_factory: SandboxFactory | None = None,
                 request_adapter: RequestAdapter | None = None) -> None:
        self._factory = sandbox_factory or _missing_factory
        self._adapter = request_adapter

    def open(self, request: BackendOpenRequest) -> BackendSession:
        return DockerBackendSession(
            request, sandbox_factory=self._factory,
            request_adapter=self._adapter)

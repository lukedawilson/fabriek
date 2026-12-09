"""Provider factory for the built-in container backend.

The provider constructs the peer container backend directly. It depends on
``fabriek.core`` and its own package only; the engine composition root never
injects a factory or a payload adapter.
"""

from __future__ import annotations

from pathlib import Path

from fabriek.core.backend import (
    API_VERSION,
    BackendCapabilities,
    BackendOpenRequest,
    BackendError,
    BackendSession,
)

from .session import DockerBackendSession


def build_peer_backend(open_request: BackendOpenRequest) -> object:
    """Start the peer container sandbox for one run-scoped session."""
    from fabriek.core.config import load_config

    from .backend import startup_sandbox

    cfg_path = open_request.metadata.get("pipeline_path")
    if cfg_path is None:
        raise BackendError(
            "container provider requires metadata['pipeline_path'] to start")
    cfg = load_config(cfg_path)
    return startup_sandbox(
        cfg, workspace=Path(open_request.workspace),
        state_dir=open_request.state_dir, run_id=open_request.run_id)


class DockerBackendProvider:
    """Named factory for one run-scoped container session."""

    name = 'docker'
    api_version = API_VERSION
    capabilities = BackendCapabilities()

    def open(self, request: BackendOpenRequest) -> BackendSession:
        return DockerBackendSession(request, sandbox_factory=build_peer_backend)

"""Unit-7: real registry/factory composition and backend selection."""

from __future__ import annotations

import pytest

from fabriek.core.backend import (
    BackendCapabilities,
    BackendOpenRequest,
    BackendRegistry,
)
from fabriek.engine.compose import build_backend_registry, select_backend


class _HostProvider:
    name = "host"
    api_version = 1
    capabilities = BackendCapabilities(workspace_export=False)

    def open(self, request: BackendOpenRequest):
        return object()


def test_default_registry_registers_container_backend():
    registry = build_backend_registry()
    assert "docker" in registry.names()
    assert select_backend(registry, "docker").name == "docker"


def test_extra_provider_is_registered_through_the_same_path():
    registry = build_backend_registry([_HostProvider()])
    assert set(registry.names()) == {"docker", "host"}
    assert select_backend(registry, "host").capabilities.workspace_export is False


def test_unknown_backend_fails_loudly():
    registry = build_backend_registry()
    with pytest.raises(ValueError, match="unknown backend"):
        select_backend(registry, "nope")


def test_duplicate_backend_fails_loudly():
    registry = build_backend_registry([_HostProvider()])
    with pytest.raises(ValueError, match="duplicate backend name 'host'"):
        registry.register(_HostProvider())


def test_host_backend_is_not_selected_by_default():
    registry = build_backend_registry([_HostProvider()])
    with pytest.raises(ValueError):
        select_backend(registry, "default")


def test_registry_is_deterministic():
    assert build_backend_registry([_HostProvider()]).names() == (
        "docker", "host")


def test_production_registry_selects_the_peer_without_injection():
    import inspect

    from fabriek.backends.docker import DockerBackendProvider

    provider = select_backend(build_backend_registry(), "docker")
    assert isinstance(provider, DockerBackendProvider)
    params = inspect.signature(DockerBackendProvider).parameters
    assert "sandbox_factory" not in params
    assert "request_adapter" not in params

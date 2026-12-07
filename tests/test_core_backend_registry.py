"""Unit-7: deterministic backend registry with loud duplicate/unknown errors."""

from __future__ import annotations

import pytest

from fabriek.core.backend import (
    BackendCapabilities,
    BackendOpenRequest,
    BackendProvider,
    BackendRegistry,
)


class _Provider:
    api_version = 1
    capabilities = BackendCapabilities()

    def __init__(self, name: str) -> None:
        self.name = name
        self.opened: list[BackendOpenRequest] = []

    def open(self, request: BackendOpenRequest):
        self.opened.append(request)
        return object()


def _request() -> BackendOpenRequest:
    return BackendOpenRequest(run_id="r1", workspace="/w", state_dir="/s")


def test_register_get_and_names_are_deterministic():
    registry = BackendRegistry()
    registry.register(_Provider("host"))
    registry.register(_Provider("container"))
    assert registry.names() == ("container", "host")
    assert registry.get("host").name == "host"
    assert "host" in registry and len(registry) == 2


def test_duplicate_name_fails_loudly():
    registry = BackendRegistry()
    registry.register(_Provider("host"))
    with pytest.raises(ValueError, match="duplicate backend name 'host'"):
        registry.register(_Provider("host"))


def test_unknown_name_fails_loudly_listing_registered_names():
    registry = BackendRegistry()
    registry.register(_Provider("host"))
    with pytest.raises(ValueError) as exc:
        registry.get("nope")
    message = str(exc.value)
    assert "unknown backend 'nope'" in message
    assert "host" in message


def test_empty_name_is_rejected():
    registry = BackendRegistry()
    with pytest.raises(ValueError, match="non-empty"):
        registry.register(_Provider(""))


def test_open_delegates_to_selected_provider():
    registry = BackendRegistry()
    provider = _Provider("host")
    registry.register(provider)
    session = registry.open("host", _request())
    assert session is not None
    assert len(provider.opened) == 1
    assert isinstance(_Provider("x"), BackendProvider)


def test_add_backend_rejects_wrong_capabilities_type_without_partial_entry():
    class _BadProvider(_Provider):
        capabilities = {"workspace_export": True}

    registry = BackendRegistry()
    with pytest.raises(ValueError, match="BackendCapabilities"):
        registry.add_backend(_BadProvider("badcaps"))
    assert registry.names() == ()

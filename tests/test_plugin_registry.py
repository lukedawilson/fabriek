"""Unit-14: the public registry, descriptors, and version/duplicate guards."""

from __future__ import annotations

import dataclasses
import importlib
import sys

import pytest

from fabriek.core.backend import (
    BackendCapabilities,
    BackendVersionError,
    PluginRegistry,
)
from fabriek.core.backend.registry import BackendRegistry
from fabriek.engine.registry import Registry


class _Provider:
    def __init__(self, name: str = "clean", api_version: int = 1) -> None:
        self.name = name
        self.api_version = api_version
        self.capabilities = BackendCapabilities()

    def open(self, request):
        return object()


def test_add_backend_registers_an_immutable_descriptor():
    registry = BackendRegistry()
    registry.add_backend(_Provider(), source="unit-test")
    assert registry.names() == ("clean",)
    descriptor = registry.descriptor("clean")
    assert descriptor.name == "clean"
    assert descriptor.api_version == 1
    assert descriptor.capabilities.workspace_export is True
    assert descriptor.source == "unit-test"
    with pytest.raises(dataclasses.FrozenInstanceError):
        descriptor.name = "other"  # type: ignore[misc]
    assert isinstance(registry, PluginRegistry)


def test_incompatible_major_version_names_both_versions():
    registry = BackendRegistry()
    with pytest.raises(BackendVersionError) as exc:
        registry.add_backend(_Provider(api_version=2))
    message = str(exc.value)
    assert "2" in message and "1" in message
    assert registry.names() == ()


def test_duplicate_registration_leaves_no_partial_entry():
    registry = BackendRegistry()
    registry.add_backend(_Provider())
    with pytest.raises(ValueError, match="duplicate backend name 'clean'"):
        registry.add_backend(_Provider())
    assert registry.names() == ("clean",)
    assert len(registry.descriptors()) == 1


def test_unknown_name_fails_loudly_listing_registered_names():
    registry = BackendRegistry()
    registry.add_backend(_Provider())
    with pytest.raises(ValueError) as exc:
        registry.get("nope")
    assert "unknown backend 'nope'" in str(exc.value)
    assert "clean" in str(exc.value)


def _clean_module(tmp_path, name: str, body: str):
    path = tmp_path / f"{name}.py"
    path.write_text(body)
    sys.path.insert(0, str(tmp_path))
    sys.modules.pop(name, None)
    return importlib.import_module(name)


def test_extension_registry_add_backend_audits_and_versions(tmp_path):
    module = _clean_module(tmp_path, "clean_registry_backend", '''\
from fabriek.plugin import API_VERSION, BackendCapabilities


class Provider:
    name = "cleanreg"
    api_version = API_VERSION
    capabilities = BackendCapabilities()

    def open(self, request):
        return object()
''')
    try:
        registry = Registry()
        registry.add_backend(module.Provider(), source="clean-module")
        assert [p.name for p in registry.backend_providers] == ["cleanreg"]
        assert registry.backend_descriptors[0].source == "clean-module"
    finally:
        sys.path.remove(str(tmp_path))
        sys.modules.pop("clean_registry_backend", None)


def test_extension_registry_rejects_a_duplicate_name(tmp_path):
    module = _clean_module(tmp_path, "clean_dup_backend", '''\
from fabriek.plugin import API_VERSION, BackendCapabilities


class Provider:
    name = "dupreg"
    api_version = API_VERSION
    capabilities = BackendCapabilities()

    def open(self, request):
        return object()
''')
    try:
        registry = Registry()
        registry.add_backend(module.Provider())
        with pytest.raises(ValueError, match="duplicate backend name 'dupreg'"):
            registry.add_backend(module.Provider())
    finally:
        sys.path.remove(str(tmp_path))
        sys.modules.pop("clean_dup_backend", None)

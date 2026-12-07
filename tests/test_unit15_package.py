"""Unit-15: package shape, import boundary, and registration."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from fabriek.plugin import API_VERSION, BackendCapabilities, BackendConfigurationError

from fabriek_kubernetes.extension import KubernetesExtension
from fabriek_kubernetes.provider import KubernetesBackendProvider

PLUGIN_ROOT = Path(__file__).resolve().parents[1] / "plugins" / "fabriek-kubernetes" / "src"


def _modules():
    for path in sorted(PLUGIN_ROOT.rglob("*.py")):
        yield path, ast.parse(path.read_text("utf-8"), str(path))


def _imported_modules(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.module


def test_plugin_imports_only_the_public_contract_and_itself():
    offenders = []
    for path, tree in _modules():
        for module in _imported_modules(tree):
            if module == "fabriek" or module.startswith("fabriek."):
                if module != "fabriek.plugin" and not module.startswith("fabriek.plugin."):
                    offenders.append((path.name, module))
    assert offenders == []


def test_kubernetes_client_is_confined_to_the_gateway():
    offenders = []
    for path, tree in _modules():
        if path.name == "gateway.py" and path.parent.name == "cluster":
            continue
        for module in _imported_modules(tree):
            if module == "kubernetes" or module.startswith("kubernetes."):
                offenders.append((path.name, module))
    assert offenders == []


def test_provider_declares_the_public_contract():
    provider = KubernetesBackendProvider()
    assert provider.name == "kubernetes"
    assert provider.api_version == API_VERSION
    assert isinstance(provider.capabilities, BackendCapabilities)
    assert provider.capabilities.cancellation is True
    assert provider.capabilities.workspace_import is True
    assert provider.capabilities.workspace_export is True
    assert provider.capabilities.remote_durable_status is False
    assert provider.requires_credentials is True


class _Registry:
    def __init__(self) -> None:
        self.providers = []

    def add_backend(self, provider, *, source=None) -> None:
        if any(existing.name == provider.name for existing in self.providers):
            raise BackendConfigurationError(f"duplicate backend {provider.name}")
        self.providers.append(provider)
        self.source = source


def test_extension_registers_exactly_one_provider():
    registry = _Registry()
    KubernetesExtension().register(registry)
    assert [provider.name for provider in registry.providers] == ["kubernetes"]
    assert registry.source == "fabriek_kubernetes.extension:KubernetesExtension"


def test_duplicate_registration_fails_loudly():
    registry = _Registry()
    KubernetesExtension().register(registry)
    with pytest.raises(BackendConfigurationError):
        KubernetesExtension().register(registry)


def test_extension_loads_through_the_production_loader_and_composes(tmp_path):
    from fabriek.engine import compose
    from fabriek.engine.registry import Registry, load_extensions

    registry = Registry()
    load_extensions(
        ["fabriek_kubernetes.extension:KubernetesExtension"], registry,
        workspace=tmp_path)
    providers = list(registry.backend_providers)
    assert [provider.name for provider in providers] == ["kubernetes"]
    backends = compose.build_backend_registry(
        providers, descriptors=registry.backend_descriptors)
    selected = compose.select_backend(backends, "kubernetes")
    assert selected.name == "kubernetes"
    assert selected.api_version == API_VERSION

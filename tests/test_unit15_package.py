"""Package boundary, extension registration, and import direction."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from fabriek_kubernetes.extension import KubernetesExtension

_PLUGIN_SRC = (Path(__file__).resolve().parents[1]
               / "plugins" / "fabriek-kubernetes" / "src")
_FABRIEK_SRC = Path(__file__).resolve().parents[1] / "src"


class _Registry:
    def __init__(self) -> None:
        self.providers = []

    def add_backend(self, provider, *, source=None):
        if any(existing.name == provider.name for existing in self.providers):
            raise ValueError(f"backend {provider.name!r} already registered")
        self.providers.append(provider)


def test_extension_registers_one_provider():
    registry = _Registry()
    extension = KubernetesExtension()
    assert extension.name == "kubernetes"
    extension.register(registry)
    assert [p.name for p in registry.providers] == ["kubernetes"]
    with pytest.raises(ValueError):
        extension.register(registry)


def _fabriek_imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text())
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            if node.module == "fabriek" or node.module.startswith("fabriek."):
                found.append(node.module)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "fabriek" or alias.name.startswith("fabriek."):
                    found.append(alias.name)
    return found


def test_wheel_declares_the_operator_console_script():
    import tomllib

    path = (Path(__file__).resolve().parents[1] / "plugins"
            / "fabriek-kubernetes" / "pyproject.toml")
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    assert data["project"]["scripts"]["fabriek-kubernetes"] == (
        "fabriek_kubernetes.cli:main")


def test_plugin_imports_only_public_fabriek_surface():
    for path in _PLUGIN_SRC.rglob("*.py"):
        modules = _fabriek_imports(path)
        forbidden = [m for m in modules
                     if m != "fabriek.plugin"
                     and not m.startswith("fabriek.plugin.")]
        assert not forbidden, (path, forbidden)


def test_only_gateway_imports_kubernetes_client():
    for path in _PLUGIN_SRC.rglob("*.py"):
        source = path.read_text()
        if "import kubernetes" in source or "from kubernetes" in source:
            assert path.name == "gateway.py", path


def test_core_has_no_kubernetes_import():
    offenders = []
    for path in _FABRIEK_SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                if any(a.name == "kubernetes" or a.name.startswith("kubernetes.")
                       for a in node.names):
                    offenders.append(path)
            if isinstance(node, ast.ImportFrom) and node.module:
                if node.module == "kubernetes" or node.module.startswith(
                        "kubernetes."):
                    offenders.append(path)
    assert not offenders, offenders


def test_registration_through_real_backend_registry():
    from fabriek.core.backend.registry import BackendRegistry
    registry = BackendRegistry()
    KubernetesExtension().register(registry)
    assert "kubernetes" in registry.names()
    descriptor = registry.descriptor("kubernetes")
    assert descriptor.api_version == 1
    assert descriptor.name == "kubernetes"
    assert descriptor.source == "fabriek_kubernetes.extension:KubernetesExtension"

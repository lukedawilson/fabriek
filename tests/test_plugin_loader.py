"""Unit-14: explicit extension registration and the public import audit."""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

import pytest

from fabriek.core.backend import BackendVersionError
from fabriek.engine.plugin_audit import PluginImportError, audit_module
from fabriek.engine.registry import Registry, load_extensions
from fabriek.plugin import DocumentLoaderRegistry


def _module(tmp_path: Path, tag: str, body: str) -> str:
    name = f"plugin_fixture_{tag}_{uuid.uuid4().hex[:8]}"
    (tmp_path / f"{name}.py").write_text(body, encoding="utf-8")
    return name


def _clean(name: str, provider: str, version: str = "API_VERSION") -> str:
    return f'''\
from fabriek.plugin import API_VERSION, BackendCapabilities


class Provider:
    name = "{provider}"
    api_version = {version}
    capabilities = BackendCapabilities()

    def open(self, request):
        return object()


class Extension:
    name = "{provider}"

    def register(self, registry):
        registry.add_backend(Provider(), source="{name}:Extension")
'''


def _load(tmp_path: Path, refs: list[str], *, workspace=None) -> Registry:
    registry = Registry()
    default_workspace = tmp_path / "workspace"
    default_workspace.mkdir(exist_ok=True)
    load_extensions(refs, registry, extensions_dir=tmp_path,
                    workspace=workspace or default_workspace)
    return registry


def test_explicit_ref_registers_a_backend_provider(tmp_path):
    name = _module(tmp_path, "clean", _clean("x", "cleanback"))
    try:
        registry = _load(tmp_path, [f"{name}:Extension"])
        assert [p.name for p in registry.backend_providers] == ["cleanback"]
        assert registry.backend_descriptors[0].module_ref.endswith(name)
        assert registry.backend_descriptors[0].source.endswith(":Extension")
    finally:
        sys.modules.pop(name, None)


def test_incompatible_version_is_refused_at_load_time(tmp_path):
    name = _module(tmp_path, "v2", _clean("y", "v2back", version="99"))
    try:
        with pytest.raises(BackendVersionError) as exc:
            _load(tmp_path, [f"{name}:Extension"])
        assert "99" in str(exc.value) and "1" in str(exc.value)
    finally:
        sys.modules.pop(name, None)


def test_internal_import_is_rejected_before_registration(tmp_path):
    body = '''\
from fabriek.plugin import API_VERSION, BackendCapabilities
from fabriek.core.backend import BackendResult


class Provider:
    name = "internalback"
    api_version = API_VERSION
    capabilities = BackendCapabilities()

    def open(self, request):
        return object()


class Extension:
    name = "internalback"

    def register(self, registry):
        registry.add_backend(Provider())
'''
    name = _module(tmp_path, "internal", body)
    try:
        with pytest.raises(PluginImportError, match="fabriek.core"):
            _load(tmp_path, [f"{name}:Extension"])
    finally:
        sys.modules.pop(name, None)


def test_literal_dynamic_internal_import_is_rejected(tmp_path):
    body = '''\
import importlib

from fabriek.plugin import API_VERSION, BackendCapabilities


class Provider:
    name = "dynamicback"
    api_version = API_VERSION
    capabilities = BackendCapabilities()

    def open(self, request):
        importlib.import_module("fabriek.engine")
        return object()


class Extension:
    name = "dynamicback"

    def register(self, registry):
        registry.add_backend(Provider())
'''
    name = _module(tmp_path, "dynamic", body)
    try:
        with pytest.raises(PluginImportError, match="fabriek.engine"):
            _load(tmp_path, [f"{name}:Extension"])
    finally:
        sys.modules.pop(name, None)


def test_duplicate_registration_is_refused(tmp_path):
    first = _module(tmp_path, "dupone", _clean("a", "dupback"))
    second = _module(tmp_path, "duptwo", _clean("b", "dupback"))
    try:
        with pytest.raises(ValueError, match="duplicate backend name 'dupback'"):
            _load(tmp_path, [f"{first}:Extension", f"{second}:Extension"])
    finally:
        sys.modules.pop(first, None)
        sys.modules.pop(second, None)


def test_workspace_resident_extension_is_refused(tmp_path):
    name = _module(tmp_path, "workspace", _clean("c", "wsback"))
    try:
        with pytest.raises(ValueError, match="workspace-resident"):
            _load(tmp_path, [f"{name}:Extension"], workspace=tmp_path)
    finally:
        sys.modules.pop(name, None)


def test_bundled_local_plugin_registers_through_the_same_path(tmp_path):
    registry = _load(tmp_path,
                     ["fabriek.plugins.local:LocalBackendExtension"])
    assert "local" in [p.name for p in registry.backend_providers]


def test_audit_module_accepts_the_bundled_local_plugin():
    audit_module("fabriek.plugins.local.provider")
    audit_module("fabriek.plugins.local.session")

def test_offending_sibling_module_is_audited_before_import(tmp_path):
    """A provider in a clean extension.py must not hide an offending sibling
    module in the same package; the audit scans the package tree."""
    pkg = tmp_path / f"plugin_pkg_{uuid.uuid4().hex[:8]}"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "session.py").write_text(
        "from fabriek.core.backend import BackendResult\n", encoding="utf-8")
    sentinel = tmp_path / "extension_ran"
    (pkg / "extension.py").write_text(
        "from pathlib import Path\n"
        f"Path({str(sentinel)!r}).write_text('ran')\n"
        "from fabriek.plugin import API_VERSION, BackendCapabilities\n"
        "\n"
        "class Provider:\n"
        "    name = 'siblingback'\n"
        "    api_version = API_VERSION\n"
        "    capabilities = BackendCapabilities()\n"
        "    def open(self, request):\n"
        "        return object()\n"
        "\n"
        "class Extension:\n"
        "    name = 'siblingback'\n"
        "    def register(self, registry):\n"
        "        registry.add_backend(Provider())\n",
        encoding="utf-8")
    try:
        with pytest.raises(PluginImportError, match="fabriek.core"):
            _load(tmp_path, [f"{pkg.name}.extension:Extension"])
        assert not sentinel.exists(), "audit must run before importing"
    finally:
        sys.modules.pop(f"{pkg.name}.extension", None)
        sys.modules.pop(pkg.name, None)


def test_document_only_extension_internal_import_is_rejected(tmp_path):
    body = (
        "from fabriek.engine import registry\n"
        "\n"
        "class Extension:\n"
        "    name = 'docinternal'\n"
        "    def register(self, registry):\n"
        "        pass\n"
    )
    name = _module(tmp_path, "docinternal", body)
    try:
        with pytest.raises(PluginImportError, match="fabriek.engine"):
            _load(tmp_path, [f"{name}:Extension"])
    finally:
        sys.modules.pop(name, None)


def test_package_init_is_not_executed_before_the_audit_rejects_a_sibling(
        tmp_path):
    """A dotted ref must not import its package to resolve the origin.

    ``find_spec("pkg.extension")`` imports ``pkg/__init__.py``. The audit
    must reject the package first, so that side effect never happens.
    """
    pkg = tmp_path / f"plugin_pkg_{uuid.uuid4().hex[:8]}"
    pkg.mkdir()
    sentinel = tmp_path / "package_init_ran"
    (pkg / "__init__.py").write_text(
        "from pathlib import Path\n"
        f"Path({str(sentinel)!r}).write_text('ran')\n",
        encoding="utf-8")
    (pkg / "session.py").write_text(
        "from fabriek.core.backend import BackendResult\n", encoding="utf-8")
    (pkg / "extension.py").write_text(
        "from fabriek.plugin import API_VERSION, BackendCapabilities\n"
        "\n"
        "class Provider:\n"
        "    name = 'initguard'\n"
        "    api_version = API_VERSION\n"
        "    capabilities = BackendCapabilities()\n"
        "    def open(self, request):\n"
        "        return object()\n"
        "\n"
        "class Extension:\n"
        "    name = 'initguard'\n"
        "    def register(self, registry):\n"
        "        registry.add_backend(Provider())\n",
        encoding="utf-8")
    try:
        with pytest.raises(PluginImportError, match="fabriek.core"):
            _load(tmp_path, [f"{pkg.name}.extension:Extension"])
        assert not sentinel.exists(), (
            "package __init__ ran before the audit rejected the extension")
    finally:
        sys.modules.pop(f"{pkg.name}.extension", None)
        sys.modules.pop(pkg.name, None)


def test_aliased_internal_import_is_rejected(tmp_path):
    body = '''\
from fabriek import core
from fabriek.plugin import API_VERSION, BackendCapabilities


class Provider:
    name = "aliasback"
    api_version = API_VERSION
    capabilities = BackendCapabilities()

    def open(self, request):
        return object()


class Extension:
    name = "aliasback"

    def register(self, registry):
        registry.add_backend(Provider())
'''
    name = _module(tmp_path, "alias", body)
    try:
        with pytest.raises(PluginImportError, match="fabriek.core"):
            _load(tmp_path, [f"{name}:Extension"])
    finally:
        sys.modules.pop(name, None)



def test_document_only_extension_engine_fanout_import_is_rejected(tmp_path):
    body = (
        "from fabriek.engine.fanout import FanoutEntry, default_slug\n"
        "\n"
        "class Extension:\n"
        "    name = 'docfanoutinternal'\n"
        "    def register(self, registry):\n"
        "        pass\n"
    )
    name = _module(tmp_path, "docfanoutinternal", body)
    try:
        with pytest.raises(PluginImportError,
                           match="fabriek\\.engine\\.fanout") as excinfo:
            _load(tmp_path, [f"{name}:Extension"])
        assert "fabriek.plugin" in str(excinfo.value)
    finally:
        sys.modules.pop(name, None)


def test_document_only_extension_public_loader_import_is_accepted(tmp_path):
    body = (
        "from fabriek.plugin import (\n"
        "    DocumentLoader,\n"
        "    DocumentLoaderRegistry,\n"
        "    FanoutCapableLoader,\n"
        "    FanoutEntry,\n"
        "    PluginUsageError,\n"
        "    default_slug,\n"
        ")\n"
        "\n"
        "class Loader:\n"
        "    name = 'publicdocs'\n"
        "    defaultable = False\n"
        "    def add_cli_args(self, parser, *, multi=False):\n"
        "        parser.add_argument('--publicdocs', default=None)\n"
        "    def resolve(self, args):\n"
        "        return {'doc': 'body'}, 'subject'\n"
        "    def fanout_entries(self, args):\n"
        "        return [FanoutEntry(slug=default_slug('one'), label='one',\n"
        "                            invocation=())]\n"
        "\n"
        "class Extension:\n"
        "    name = 'publicdocs'\n"
        "    def register(self, registry):\n"
        "        registry.add_document_loader(Loader())\n"
    )
    name = _module(tmp_path, "publicdocs", body)
    try:
        registry = _load(tmp_path, [f"{name}:Extension"])
        assert [loader.name for loader in registry.document_loaders] == [
            "publicdocs"]
        assert isinstance(registry, DocumentLoaderRegistry)
    finally:
        sys.modules.pop(name, None)


def test_document_only_extension_public_loaders_submodule_import_is_accepted(
        tmp_path):
    body = (
        "from fabriek.plugin.loaders import (\n"
        "    DocumentLoader,\n"
        "    DocumentLoaderRegistry,\n"
        "    FanoutCapableLoader,\n"
        "    FanoutEntry,\n"
        "    PluginUsageError,\n"
        "    default_slug,\n"
        ")\n"
        "\n"
        "class Extension:\n"
        "    name = 'publicloaders'\n"
        "    def register(self, registry):\n"
        "        pass\n"
    )
    name = _module(tmp_path, "publicloaders", body)
    try:
        _load(tmp_path, [f"{name}:Extension"])
    finally:
        sys.modules.pop(name, None)

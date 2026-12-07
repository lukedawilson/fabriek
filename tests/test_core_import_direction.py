"""Unit-7: dependency-direction guards (AST + runtime)."""

from __future__ import annotations

import ast
import importlib.util
import subprocess
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parent.parent / "src" / "fabriek" / "core"
ADAPTERS = Path(__file__).resolve().parent.parent / "src" / "fabriek" / "backends"

FORBIDDEN_INTERNAL = (
    "fabriek.engine",
    "fabriek.viz",
    "fabriek.reporting",
    "fabriek.backends",
    "fabriek_kubernetes",
)

# Unit 14: core may depend on the self-contained public plugin contract.
ALLOWED_PUBLIC = ("fabriek.plugin",)

EXEMPT_EXTERNAL = {
    "config.py",  # established PyYAML/Pydantic dependency
}

NEW_PACKAGES = {"backend", "run", "orchestration", "fanout", "view"}


def _modules():
    for path in sorted(CORE.rglob("*.py")):
        yield path, ast.parse(path.read_text(encoding="utf-8"), str(path))


def _imports(module: str, package: str, tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                try:
                    base = importlib.util.resolve_name(
                        "." * node.level + (node.module or ""), package)
                except (ImportError, ValueError):
                    continue
            else:
                base = node.module or ""
            if base:
                yield base
            for alias in node.names:
                if alias.name != "*" and base:
                    yield f"{base}.{alias.name}"


def _module_imports(path: Path, tree: ast.AST):
    module = "fabriek." + ".".join(
        path.relative_to(CORE.parent).with_suffix("").parts)
    # An initializer's relative imports resolve against its package, so the
    # package is always the module's parent. The module name of __init__.py
    # keeps a trailing ".__init__" that must not become the package: from
    # core/__init__.py, "..backends" means fabriek.backends.
    package = module.rpartition(".")[0]
    return _imports(module, package, tree)


def test_core_never_imports_an_adapter_engine_viz_or_reporting():
    offenders = []
    for path, tree in _modules():
        for module in _module_imports(path, tree):
            if module.startswith(FORBIDDEN_INTERNAL):
                offenders.append((path.name, module))
            elif module.startswith("fabriek.") and not module.startswith(
                    "fabriek.core") and not any(
                        module == allowed or module.startswith(allowed + ".")
                        for allowed in ALLOWED_PUBLIC):
                offenders.append((path.name, module))
    assert offenders == [], offenders


def test_new_core_modules_import_only_stdlib_or_core():
    offenders = []
    for path, tree in _modules():
        package = path.parent.name
        if package not in NEW_PACKAGES and path.name not in NEW_PACKAGES:
            continue
        for module in _module_imports(path, tree):
            top = module.split(".")[0]
            if top in ("", "fabriek"):
                continue
            if top not in sys.stdlib_module_names:
                offenders.append((path.name, module))
    assert offenders == [], offenders


def test_core_has_no_dynamic_adapter_imports():
    offenders = []
    for path, tree in _modules():
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "attr", getattr(node.func, "id", ""))
            if name not in ("import_module", "__import__"):
                continue
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    if arg.value.startswith(FORBIDDEN_INTERNAL):
                        offenders.append((path.name, arg.value))
    assert offenders == [], offenders


def test_guard_resolves_relative_and_aliased_imports():
    import ast

    tree = ast.parse(
        "from ..engine import stages\n"
        "from fabriek import engine\n")
    modules = set(_imports("fabriek.core.probe", "fabriek.core", tree))
    assert "fabriek.engine" in modules
    assert "fabriek.engine.stages" in modules


def test_guard_resolves_imports_inside_a_package_initializer():
    """``..`` from ``core/__init__.py`` means the fabriek package, not
    ``fabriek.core.__init__``: an initializer is its own package."""
    init = CORE / "__init__.py"
    tree = ast.parse("from ..backends import docker\n")
    modules = set(_module_imports(init, tree))
    assert "fabriek.backends" in modules
    assert "fabriek.backends.docker" in modules


def _run(code: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-c", code],
                          capture_output=True, text=True, timeout=120)


def test_runtime_import_of_core_reaches_no_adapter_package():
    code = (
        "import sys\n"
        "import fabriek.core\n"
        "import fabriek.core.backend, fabriek.core.run\n"
        "import fabriek.core.orchestration, fabriek.core.fanout\n"
        "import fabriek.core.view\n"
        "prefixes = ('fabriek.engine', 'fabriek.viz', "
        "'fabriek.reporting', 'fabriek.backends')\n"
        "bad = sorted(m for m in sys.modules if m.startswith(prefixes))\n"
        "assert not bad, bad\n"
    )
    result = _run(code)
    assert result.returncode == 0, result.stderr


def _adapter_modules():
    for path in sorted(ADAPTERS.rglob("*.py")):
        yield path, ast.parse(path.read_text(encoding="utf-8"), str(path))


def test_backend_adapter_never_imports_engine_viz_or_reporting_statically():
    offenders = []
    for path, tree in _adapter_modules():
        for module in _module_imports(path, tree):
            if module.startswith(("fabriek.engine", "fabriek.viz",
                                  "fabriek.reporting")):
                offenders.append((path.name, module))
    assert offenders == [], offenders


def test_backend_adapter_imports_without_engine():
    code = (
        "import sys\n"
        "import fabriek.backends." + "docker" + "\n"
        "bad = sorted(m for m in sys.modules if m.startswith('fabriek.engine'))\n"
        "assert not bad, bad\n"
    )
    result = _run(code)
    assert result.returncode == 0, result.stderr


def test_core_never_imports_kubernetes():
    """Unit-15 S9: no Kubernetes client may enter the core adapters."""
    offenders = []
    for path, tree in _modules():
        for module in _module_imports(path, tree):
            if module == "kubernetes" or module.startswith("kubernetes."):
                offenders.append((path.name, module))
    assert offenders == []

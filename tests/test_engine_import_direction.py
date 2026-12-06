"""Unit-7: engine dependency direction.

The approved matrix in
``aidlc-docs/inception/application-design/component-dependency.md`` allows
``fabriek.engine`` to import the Docker adapter only from the composition
module and the CLI wiring. Every other engine module, including stage nodes,
agents, graph, and compatibility modules, must resolve shared execution types
and helpers without importing a backend package.
"""

from __future__ import annotations

import ast
import importlib.util
import subprocess
import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent / "src" / "fabriek" / "engine"
BACKEND_PREFIXES = ("fabriek.backends",)
ALLOWED = {"compose.py", "cli.py"}


def _engine_modules():
    for path in sorted(ENGINE.rglob("*.py")):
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
        path.relative_to(ENGINE.parent).with_suffix("").parts)
    # An initializer's relative imports resolve against its package, so the
    # package is always the module's parent. The module name of __init__.py
    # keeps a trailing ".__init__" that must not become the package: from
    # engine/__init__.py, "..backends" means fabriek.backends.
    package = module.rpartition(".")[0]
    return _imports(module, package, tree)


def test_guard_resolves_relative_and_aliased_backend_imports():
    import ast

    tree = ast.parse(
        "from ..backends.docker import backend\n"
        "from fabriek import backends\n")
    modules = set(_imports("fabriek.engine.stages", "fabriek.engine", tree))
    assert "fabriek.backends" in modules
    assert "fabriek.backends.docker" in modules


def test_guard_resolves_imports_inside_a_package_initializer():
    """``..`` from ``engine/__init__.py`` means the fabriek package, not
    ``fabriek.engine.__init__``: an initializer is its own package."""
    init = ENGINE / "__init__.py"
    tree = ast.parse("from ..backends import docker\n")
    modules = set(_module_imports(init, tree))
    assert "fabriek.backends" in modules
    assert "fabriek.backends.docker" in modules


def _run(code: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-c", code],
                          capture_output=True, text=True, timeout=180)


def test_neutral_engine_modules_import_without_the_backend_package():
    """Agents and stages are backend-neutral: importing either must not load
    the Docker adapter (or any other backend) through the composition helper.
    """
    for module in ("fabriek.engine.agents", "fabriek.engine.stages"):
        code = (
            "import sys\n"
            f"import {module}\n"
            "bad = sorted(m for m in sys.modules "
            "if m == 'fabriek.backends' or m.startswith('fabriek.backends.'))\n"
            "assert not bad, bad\n"
        )
        result = _run(code)
        assert result.returncode == 0, (module, result.stderr)


def test_engine_non_composition_modules_never_import_a_backend_package():
    offenders = []
    for path, tree in _engine_modules():
        if path.name in ALLOWED:
            continue
        for module in _module_imports(path, tree):
            if module.startswith(BACKEND_PREFIXES):
                offenders.append((str(path.relative_to(ENGINE.parent.parent)),
                                  module))
    assert offenders == [], offenders

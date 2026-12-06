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
    package = (module if path.name == "__init__.py"
               else module.rpartition(".")[0])
    return _imports(module, package, tree)


def test_guard_resolves_relative_and_aliased_backend_imports():
    import ast

    tree = ast.parse(
        "from ..backends.docker import backend\n"
        "from fabriek import backends\n")
    modules = set(_imports("fabriek.engine.stages", "fabriek.engine", tree))
    assert "fabriek.backends" in modules
    assert "fabriek.backends.docker" in modules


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

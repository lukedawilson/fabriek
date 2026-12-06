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
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent / "src" / "fabriek" / "engine"
BACKEND_PREFIXES = ("fabriek.backends",)
ALLOWED = {"compose.py", "cli.py"}


def _engine_modules():
    for path in sorted(ENGINE.rglob("*.py")):
        yield path, ast.parse(path.read_text(encoding="utf-8"), str(path))


def _absolute_imports(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                continue
            yield node.module or ""


def test_engine_non_composition_modules_never_import_a_backend_package():
    offenders = []
    for path, tree in _engine_modules():
        if path.name in ALLOWED:
            continue
        for module in _absolute_imports(tree):
            if module.startswith(BACKEND_PREFIXES):
                offenders.append((str(path.relative_to(ENGINE.parent.parent)),
                                  module))
    assert offenders == [], offenders

"""Static import audit for plugin modules.

A plugin imports ``fabriek.plugin`` only. This module parses the plugin's
source tree and rejects imports of Fabriek internals, including literal
``importlib.import_module`` and ``__import__`` targets. It is a best-effort
accidental-coupling guard, not a security boundary: a plugin is trusted
in-process code with the operator's privileges.
"""

from __future__ import annotations

import ast
import importlib.util
from pathlib import Path

FORBIDDEN_PREFIXES = (
    "fabriek.core",
    "fabriek.engine",
    "fabriek.backends",
    "fabriek.viz",
    "fabriek.reporting",
)


class PluginImportError(ValueError):
    """A plugin module imported a Fabriek internal module."""

    code = "plugin-import-rejected"


def _is_forbidden(name: str) -> bool:
    return any(name == prefix or name.startswith(prefix + ".")
               for prefix in FORBIDDEN_PREFIXES)


def _module_files(module_name: str) -> list[Path]:
    try:
        spec = importlib.util.find_spec(module_name)
    except (ImportError, ValueError, AttributeError):
        return []
    if spec is None:
        return []
    if spec.submodule_search_locations:
        root = Path(next(iter(spec.submodule_search_locations)))
        return sorted(path for path in root.rglob("*.py") if path.is_file())
    origin = getattr(spec, "origin", None)
    if origin and origin.endswith(".py"):
        return [Path(origin)]
    return []


def _literal_dynamic_target(node: ast.AST) -> str | None:
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    is_import_module = (isinstance(func, ast.Attribute)
                        and func.attr == "import_module")
    is_dunder = isinstance(func, ast.Name) and func.id == "__import__"
    if not (is_import_module or is_dunder) or not node.args:
        return None
    first = node.args[0]
    if isinstance(first, ast.Constant) and isinstance(first.value, str):
        return first.value
    return None


def _offending_imports(path: Path) -> list[tuple[str, int]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[tuple[str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _is_forbidden(alias.name):
                    found.append((alias.name, node.lineno))
        elif isinstance(node, ast.ImportFrom):
            # Relative imports stay inside the plugin's own package.
            if node.level != 0 or not node.module:
                continue
            if _is_forbidden(node.module):
                found.append((node.module, node.lineno))
                continue
            # ``from fabriek import core`` imports the ``fabriek.core``
            # submodule through an alias; checking only ``node.module`` would
            # let that spelling through the audit.
            if node.module == "fabriek":
                for alias in node.names:
                    candidate = f"fabriek.{alias.name}"
                    if _is_forbidden(candidate):
                        found.append((candidate, node.lineno))
        else:
            target = _literal_dynamic_target(node)
            if target is not None and _is_forbidden(target):
                found.append((target, getattr(node, "lineno", 0)))
    return found


def audit_module(module_name: str) -> tuple[tuple[str, str, int], ...]:
    """Audit ``module_name``'s source tree.

    Returns the offending ``(module, import, line)`` tuples, or an empty tuple
    when the tree is clean. Raises :class:`PluginImportError` naming the first
    offending import so a failed load is loud and actionable.
    """
    offenders = []
    for path in _module_files(module_name):
        for import_name, lineno in _offending_imports(path):
            offenders.append((module_name, import_name, lineno))
    if offenders:
        module, import_name, lineno = offenders[0]
        raise PluginImportError(
            f"plugin module {module!r} imports Fabriek internal module "
            f"{import_name!r} (line {lineno}); plugins may import only "
            "'fabriek.plugin' (including its submodules) and their own "
            "package")
    return tuple(offenders)


def audit_provider(provider: object, *, source: str | None = None) -> None:
    """Audit the module that defines ``provider``.

    The built-in container adapter predates the public plugin API and is a
    trusted built-in, so it is exempt. Every other provider module is
    audited.
    """
    module_name = type(provider).__module__
    if module_name == "fabriek.backends" or module_name.startswith(
            "fabriek.backends."):
        return
    audit_module(module_name)

def audit_ref(module_name: str) -> None:
    """Audit an extension ref's whole top-level package before import.

    A plugin ref like ``my_aks_plugin.extension:Extension`` resolves to the
    ``my_aks_plugin`` package; the audit scans every module in that package so
    an offending sibling module is caught even when the provider itself is
    clean. Engine-bundled ``fabriek.*`` modules are trusted built-ins and are
    exempt. The scan uses ``importlib.util.find_spec`` on the top-level package
    and never executes the package body, so a rejected plugin is never
    imported.
    """
    top = module_name.split(".", 1)[0]
    if not top or top == "fabriek":
        return
    audit_module(top)

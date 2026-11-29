"""Module-split dependency-contract guard tests.

The core/engine/viz split is load-bearing (kept when the unit-4 Claude
adapter was ripped out): ``core`` must import neither ``engine`` nor ``viz``
nor any heavy SDK dep, and ``viz`` must stay stdlib-only plus dependency-light
``core``. These guards pin that contract at import time and from a fresh
interpreter.
"""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

import fabriek

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC = REPO_ROOT / "src"

FORBIDDEN = ("fabriek.engine", "fabriek.viz",
             "openhands", "langgraph", "langchain", "docker")

# `viz` may import `core` (dependency-light pydantic/PyYAML) but never the
# heavy engine/SDK deps.
VIZ_FORBIDDEN = ("fabriek.engine", "openhands", "langgraph",
                 "langchain", "docker")


def _forbidden_imports(py_dir: Path, forbidden: tuple[str, ...]) -> list[str]:
    offenders: list[str] = []
    for py in py_dir.rglob("*.py"):
        tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            for name in names:
                if name.startswith(forbidden):
                    offenders.append(f"{py.name}: forbidden import {name!r}")
    return offenders


def test_core_import_graph_guard():
    core_dir = Path(fabriek.core.__file__).parent
    assert _forbidden_imports(core_dir, FORBIDDEN) == []


def test_viz_import_graph_guard():
    import fabriek.viz
    viz_dir = Path(fabriek.viz.__file__).parent
    assert _forbidden_imports(viz_dir, VIZ_FORBIDDEN) == []


def test_core_fresh_import_loads_no_heavy_deps():
    code = (
        "import sys, json\n"
        "import fabriek.core\n"
        "heavy = sorted(m for m in sys.modules if any(\n"
        "    m == p or m.startswith(p + '.') for p in "
        "['openhands', 'langgraph', 'langchain', 'docker', "
        "'fabriek.engine', 'fabriek.viz']))\n"
        "print(json.dumps(heavy))\n"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
    out = subprocess.run([sys.executable, "-c", code],
                         capture_output=True, text=True, env=env,
                         cwd=REPO_ROOT)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "[]", out.stdout


def test_core_profiles_fresh_import_loads_no_heavy_deps():
    code = (
        "import sys, json\n"
        "import fabriek.core.profiles\n"
        "heavy = sorted(m for m in sys.modules if any(\n"
        "    m == p or m.startswith(p + '.') for p in "
        "['openhands', 'langgraph', 'langchain', 'docker', "
        "'fabriek.engine', 'fabriek.viz']))\n"
        "print(json.dumps(heavy))\n"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
    out = subprocess.run([sys.executable, "-c", code],
                         capture_output=True, text=True, env=env,
                         cwd=REPO_ROOT)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "[]", out.stdout


def test_viz_fresh_import_loads_no_heavy_deps():
    code = (
        "import sys, json\n"
        "import fabriek.viz\n"
        "heavy = sorted(m for m in sys.modules if any(\n"
        "    m == p or m.startswith(p + '.') for p in "
        "['openhands', 'langgraph', 'langchain', 'docker', "
        "'fabriek.engine']))\n"
        "print(json.dumps(heavy))\n"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
    out = subprocess.run([sys.executable, "-c", code],
                         capture_output=True, text=True, env=env,
                         cwd=REPO_ROOT)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "[]", out.stdout

"""The deprecated agentic-dev-loop stub points installers at fabriek.

The stub lives under tools/deprecate-old and is published by
.github/workflows/deprecate-old.yml as the final 1.0.0 release of the old
PyPI project. Importing it must raise loudly with the rename pointer.
"""

import importlib
import sys
import tomllib
from pathlib import Path

import pytest

STUB_DIR = Path(__file__).resolve().parent.parent / "tools" / "deprecate-old"


def test_stub_pyproject_identity():
    data = tomllib.loads((STUB_DIR / "pyproject.toml").read_text(encoding="utf-8"))
    project = data["project"]
    assert project["name"] == "agentic-dev-loop"
    assert project["version"] == "1.0.0"
    assert "fabriek" in project["description"]


def test_stub_import_raises_pointer():
    sys.path.insert(0, str(STUB_DIR))
    try:
        with pytest.raises(RuntimeError, match="renamed to fabriek"):
            importlib.import_module("agentic_dev_loop")
    finally:
        sys.path.remove(str(STUB_DIR))
        sys.modules.pop("agentic_dev_loop", None)


def test_stub_readme_points_at_replacement():
    readme = (STUB_DIR / "README.md").read_text(encoding="utf-8")
    assert "fabriek" in readme
    assert "pipx uninstall agentic-dev-loop" in readme

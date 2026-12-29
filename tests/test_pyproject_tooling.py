"""Guards project metadata and pytest tooling in pyproject.toml.

A spinning test must fail with a traceback, never hang a pytest run.
"""

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = ROOT / "pyproject.toml"


def _data() -> dict:
    return tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))


def test_project_urls_point_to_marketing_and_docs_sites() -> None:
    urls = _data()["project"]["urls"]
    assert urls["Homepage"] == "https://fabriek.io/"
    assert urls["Documentation"] == "https://docs.fabriek.io/"


def test_dev_extra_includes_pytest_timeout() -> None:
    dev = _data()["project"]["optional-dependencies"]["dev"]
    assert any(str(dep).startswith("pytest-timeout") for dep in dev), (
        "pytest-timeout must be in the dev extra so a spinning test fails "
        "with a traceback instead of hanging every pytest run"
    )


def test_pytest_timeout_is_configured() -> None:
    ini = _data()["tool"]["pytest"]["ini_options"]
    assert ini.get("timeout") == 120, (
        "the pytest ini must set a 120-second per-test timeout so a "
        "spinning test fails with a traceback instead of hanging"
    )

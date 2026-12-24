"""Guards the orjson-to-meteorjson replacement.

orjson has unpatched advisories on every published release.  lmnr (a
transitive dependency of openhands-sdk) still requires it, so the fork
meteorjson and its orjson import-compat extra replace it: uv excludes the
orjson distribution, and pip-based sandbox installs uninstall it after
install (the import hook makes existing `import orjson` calls resolve to
meteorjson).
"""

from pathlib import Path
import tomllib

import yaml

ROOT = Path(__file__).resolve().parent.parent


def test_pyproject_requires_meteorjson_compat_and_excludes_orjson():
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    deps = data["project"]["dependencies"]
    assert any(dep.startswith("meteorjson[orjson]") for dep in deps), deps
    assert data["tool"]["uv"]["exclude-dependencies"] == ["orjson"]


def test_uv_lock_has_meteorjson_without_orjson():
    lock = (ROOT / "uv.lock").read_text(encoding="utf-8")
    assert 'name = "meteorjson"' in lock
    assert 'name = "meteorjson-orjson"' in lock
    assert 'name = "orjson"' not in lock


def test_dogfood_pipeline_uninstalls_orjson_after_install():
    pipeline = yaml.safe_load(
        (ROOT / "fabriek" / "pipeline.yaml").read_text(encoding="utf-8"))
    steps = {step["name"]: step for step in pipeline["steps"]}
    deps = steps["deps"]["command"]
    restore = steps["restore"]["command"]
    for command in (deps, restore):
        install = command.index("pip install -e")
        uninstall = command.index("pip uninstall -y orjson")
        audit = command.index("pip_audit")
        assert install < uninstall < audit, command

"""055 Task 4: engine-resident per-toolchain recipes."""

from __future__ import annotations

from pathlib import Path

import pytest

from fabriek.engine.onboarding.recipes import (
    RecipeError,
    bundled_recipe_names,
    load_recipe,
    undeclared_tokens,
)


def test_bundled_recipe_names():
    assert bundled_recipe_names() == ["dotnet-node", "python", "rust"]


def test_both_recipes_load_and_have_steps():
    for name in bundled_recipe_names():
        doc = load_recipe(name)
        assert doc["name"] == name
        assert isinstance(doc["steps"], list) and doc["steps"]
        assert isinstance(doc["placeholders"], dict)
        assert doc["steps"][-1]["kind"] == "action"


def test_every_token_is_declared():
    for name in bundled_recipe_names():
        assert undeclared_tokens(load_recipe(name)) == set()


def test_python_recipe_gate_set_and_commands():
    doc = load_recipe("python")
    steps = {s["name"]: s for s in doc["steps"]}
    assert list(steps) == ["brief", "dev", "restore", "test", "review", "qa",
                           "commit"]
    setup = steps["dev"]["setup"]
    assert "python -m venv __VENV__" in setup
    assert '__VENV__/bin/pip install -e "__DEV_EXTRAS__"' in setup
    assert "baseline=__VENV__/.pip-audit-baseline.json" in setup
    assert "pip_audit --skip-editable --format json" in setup
    restore = steps["restore"]["command"]
    assert "__VENV__/bin/python -m pip install --upgrade pip" in restore
    assert '__VENV__/bin/python -m pip install -e "__DEV_EXTRAS__"' in restore
    assert "fabriek/pip_audit_diff.py" in restore
    assert "pip_audit_diff.py __VENV__/.pip-audit-baseline.json" in restore
    assert steps["test"]["command"] == (
        '__VENV__/bin/python -m pytest __TEST_PATH__ -q -m "__TEST_FILTER__"')
    assert steps["restore"]["network"] is True
    assert steps["restore"]["egress"] == {"presets": ["package-registries"]}
    assert steps["review"]["mounts"] == [{"path": ".", "mode": "ro"}]
    assert steps["qa"]["max_iterations"] == 150
    assert steps["qa"]["finalize_nudge_turns"] == 10
    assert "env" in steps["qa"]["verdicts"]
    assert "on_env" not in steps["qa"]
    for name in ("brief", "dev", "review"):
        assert steps[name]["forbidden_commands"] == ['pip install', 'uv add', 'pip-compile']
    assert "forbidden_commands" not in steps["qa"]


def test_dotnet_node_recipe_gate_set_and_commands():
    doc = load_recipe("dotnet-node")
    steps = {s["name"]: s for s in doc["steps"]}
    assert list(steps) == ["brief", "dev", "restore", "test", "editor-tests",
                           "conformance", "review", "qa", "commit"]
    assert doc["placeholders"]["__SOLUTION__"] == "DETECTED"
    assert doc["placeholders"]["__FRONTEND_DIR__"] == "DETECTED"
    assert doc["placeholders"]["__QA_FRONTEND_DIR__"] == "__FRONTEND_DIR__"
    assert steps["dev"]["setup"] == (
        'if [ -d __FRONTEND_DIR__ ]; then cd __FRONTEND_DIR__ && npm ci '
        '&& cd ..; fi && dotnet restore __SOLUTION__')
    assert steps["test"]["command"] == (
        'dotnet test __SOLUTION__ --filter "__FILTER__"')
    assert steps["editor-tests"]["command"] == (
        'cd __FRONTEND_DIR__ && npm ci && npm test')
    assert steps["editor-tests"]["optional"] == {
        "detect": "__FRONTEND_DIR__/package.json"}
    assert steps["conformance"]["optional"] == {
        "detect": "tools/run-conformance.sh"}
    assert steps["qa"]["setup"] == (
        'if [ -d __QA_FRONTEND_DIR__ ]; then cd __QA_FRONTEND_DIR__ '
        '&& npm ci; fi')
    assert steps["qa"]["egress"] == {"class": "browser"}
    assert steps["qa"]["env"] == {"PLAYWRIGHT_BROWSERS_PATH": "qa/.browsers"}
    for name in ("dev", "restore", "test"):
        assert steps[name]["env"] == {
            "NUGET_PACKAGES": "{export}/.nuget-packages",
            "DOTNET_ROLL_FORWARD": "Major",
        }
    assert steps["qa"]["mounts"] == [{"path": ".", "mode": "rw"}]
    assert len(doc["dev_impossible_set"]) == 4
    for name in ("brief", "dev", "review"):
        assert steps[name]["forbidden_commands"] == ['npm install', 'npm ci', 'dotnet add package', 'dotnet restore', 'dotnet add', 'npx playwright', 'playwright']
    assert "forbidden_commands" not in steps["qa"]


def test_rust_recipe_gate_set_and_commands():
    doc = load_recipe("rust")
    steps = {s["name"]: s for s in doc["steps"]}
    assert list(steps) == ["brief", "dev", "restore", "test", "review", "qa",
                           "commit"]
    assert doc["placeholders"]["__CARGO_DIR__"] == "DETECTED"
    assert steps["dev"]["setup"] == 'cd __CARGO_DIR__ && cargo fetch'
    assert steps["restore"]["command"] == 'cd __CARGO_DIR__ && cargo fetch'
    assert steps["restore"]["network"] is True
    assert steps["restore"]["egress"] == {"presets": ["package-registries"]}
    assert steps["test"]["command"] == (
        'cd __CARGO_DIR__ && cargo test --locked --offline')
    assert "network" not in steps["test"]
    for name in ("dev", "restore", "test"):
        assert steps[name]["env"]["CARGO_HOME"] == "{export}/.cargo-cache"
    assert steps["review"]["mounts"] == [{"path": ".", "mode": "ro"}]
    assert steps["qa"]["max_iterations"] == 150
    assert steps["qa"]["finalize_nudge_turns"] == 10
    assert "env" in steps["qa"]["verdicts"]
    assert "on_env" not in steps["qa"]
    for name in ("brief", "dev", "review"):
        assert steps[name]["forbidden_commands"] == [
            'cargo add', 'cargo install', 'cargo update', 'rustup']
    assert "forbidden_commands" not in steps["qa"]


def test_package_registries_preset_covers_cargo_sparse_index():
    from fabriek.core.execution.presets import EGRESS_PRESETS
    assert "index.crates.io" in EGRESS_PRESETS["package-registries"]
    assert "static.crates.io" in EGRESS_PRESETS["package-registries"]


def test_package_registries_preset_covers_nuget_blob_cdn():
    from fabriek.core.execution.presets import EGRESS_PRESETS
    assert ("nugetregistryv2prod.blob.core.windows.net"
            in EGRESS_PRESETS["package-registries"])


def test_unknown_recipe_raises():
    with pytest.raises(RecipeError):
        load_recipe("nope")


def test_undeclared_tokens_finds_nested_tokens():
    doc = {
        "placeholders": {"__A__": "x"},
        "steps": [{"command": "__A__ and __B__", "env": {"K": ["__C__"]}}],
    }
    assert undeclared_tokens(doc) == {"__B__", "__C__"}


def test_load_recipe_by_path(tmp_path: Path):
    recipe = tmp_path / "go.yaml"
    recipe.write_text(
        "name: go\n"
        "placeholders:\n"
        "  __GOMOD__: .\n"
        "steps:\n"
        "  - name: test\n"
        "    kind: command\n"
        "    command: go test ./...\n"
        "  - name: commit\n"
        "    kind: action\n"
        "    action: commit\n"
        "    params: {message: done}\n",
        encoding="utf-8")
    doc = load_recipe(str(recipe))
    assert doc["name"] == "go"
    assert doc["steps"][0]["command"] == "go test ./..."
    assert doc["steps"][-1]["kind"] == "action"


def test_load_recipe_path_must_declare_steps(tmp_path: Path):
    recipe = tmp_path / "bad.yaml"
    recipe.write_text("name: bad\nplaceholders: {}\n", encoding="utf-8")
    with pytest.raises(RecipeError) as exc:
        load_recipe(str(recipe))
    assert "steps list" in str(exc.value)


def test_load_recipe_missing_path_lists_bundled_names():
    with pytest.raises(RecipeError) as exc:
        load_recipe("no/such/recipe.yaml")
    assert "no/such/recipe.yaml" in str(exc.value)
    assert "bundled recipes" in str(exc.value)


def test_package_registries_preset_covers_github_packages():
    from fabriek.core.execution.presets import EGRESS_PRESETS
    targets = EGRESS_PRESETS["package-registries"]
    assert "nuget.pkg.github.com" in targets
    assert "pkg-containers.githubusercontent.com" in targets

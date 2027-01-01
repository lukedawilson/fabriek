"""055 Task 6: init renders and writes a consumer pipeline."""

from __future__ import annotations

from pathlib import Path

import yaml

from fabriek.core.config import load_config
from fabriek.engine.onboarding.init import detect, run_init
from fabriek.engine.onboarding.templates import load_template
from fabriek.engine.stages import validate_brief_inputs

PRODUCT_LEAKAGE_MARKERS = (
    "unit of work in the fabriek library",
    "LangGraph + OpenHands SDK",
    "docs/pipeline.md",
    "FakeAgents",
    "tests/conftest.py",
    "pytest",
    "tests/",
    "src/",
    "dev->test->review->qa",
    "`test` gate",
    ".venv-sandbox",
    "Python packages",
    "pip install",
    "uv add",
    "pip-compile",
    "baseline captured",
    "floor-pin",
    "CVE-free",
    "module docstrings",
    "type hints",
    "fabriek fabriek/pipeline.yaml",
    "OPENAI_API_KEY",
    "shipped CLI",
    "real loader",
    "argparse",
    "installed-package",
    "_snapshot",
    "sync_excludes",
    "operation registry",
    "run directory",
)


def _python_repo(root: Path) -> Path:
    (root / "pyproject.toml").write_text(
        "[project]\nname = 'fixture'\nversion = '0.1.0'\n", encoding="utf-8")
    (root / "README.md").write_text("# Fixture\n", encoding="utf-8")
    (root / "AGENTS.md").write_text("# Rules\n", encoding="utf-8")
    return root


def _dotnet_repo(root: Path, conformance: bool = True) -> Path:
    (root / "src").mkdir()
    (root / "src" / "App.sln").write_text("\n", encoding="utf-8")
    (root / "frontend").mkdir()
    (root / "frontend" / "package.json").write_text(
        '{"name": "frontend"}\n', encoding="utf-8")
    if conformance:
        (root / "tools").mkdir()
        (root / "tools" / "run-conformance.sh").write_text(
            "#!/bin/sh\nexit 0\n", encoding="utf-8")
    return root


def _rust_repo(root: Path, workspace: bool = False) -> Path:
    (root / "Cargo.toml").write_text(
        "[package]\nname = 'fixture'\nversion = '0.1.0'\nedition = '2021'\n",
        encoding="utf-8")
    if workspace:
        (root / "crates" / "member").mkdir(parents=True)
        (root / "crates" / "member" / "Cargo.toml").write_text(
            "[package]\nname = 'member'\nversion = '0.1.0'\n",
            encoding="utf-8")
    (root / "README.md").write_text("# Fixture\n", encoding="utf-8")
    (root / "AGENTS.md").write_text("# Rules\n", encoding="utf-8")
    return root


def test_detect_python_repo(tmp_path: Path):
    _python_repo(tmp_path)
    result = detect(tmp_path)
    assert result.solutions == []
    assert result.frontend_dirs == []
    assert result.readme == "README.md"
    assert result.agents_md is True
    assert result.conformance is False


def test_detect_dotnet_repo_ignores_node_modules(tmp_path: Path):
    _dotnet_repo(tmp_path)
    nested = tmp_path / "frontend" / "node_modules" / "pkg"
    nested.mkdir(parents=True)
    (nested / "package.json").write_text("{}", encoding="utf-8")
    result = detect(tmp_path)
    assert result.solutions == ["src/App.sln"]
    assert result.frontend_dirs == ["frontend"]
    assert result.conformance is True


def test_python_init_renders_loadable_pipeline(tmp_path: Path):
    _python_repo(tmp_path)
    assert run_init(["--profile", "python", "--yes", "--dir", str(tmp_path)]) == 0
    path = tmp_path / "fabriek" / "pipeline.yaml"
    cfg = load_config(path)
    steps = {s.name: s for s in cfg.steps}
    assert "python -m venv .venv-sandbox" in steps["prepare"].command
    assert '.venv-sandbox/bin/pip install -e ".[dev]"' in steps["prepare"].command
    assert "baseline=.venv-sandbox/.pip-audit-baseline.json" in steps["prepare"].command
    assert steps["prepare"].kind == "command"
    assert steps["prepare"].network is True
    assert steps["prepare"].timeout == 3600
    assert steps["prepare"].rerun_on_resume is True
    assert steps["test"].command == (
        '.venv-sandbox/bin/python -m pytest tests/ -q -m "not docker"')
    assert all(step.name != "setup" for step in cfg.steps)
    assert cfg.profile == "python"
    assert cfg.max_attempts == 20
    assert not (tmp_path / "fabriek" / ".engine-version").exists()
    assert not (tmp_path / "trigger-fabriek.sh").exists()
    assert (tmp_path / "fabriek" / "sdk_agents" / "dev.agent.md").is_file()
    script = tmp_path / "fabriek" / "pip_audit_diff.py"
    assert script.is_file()
    assert script.read_text(encoding="utf-8") == load_template("pip_audit_diff.py")


def test_dotnet_init_renders_prep_steps_and_facts(tmp_path: Path):
    _dotnet_repo(tmp_path)
    assert run_init(["--profile", "dotnet-node", "--yes",
                     "--dir", str(tmp_path)]) == 0
    path = tmp_path / "fabriek" / "pipeline.yaml"
    raw = yaml.safe_load(path.read_text())
    names = [s["name"] for s in raw["steps"]]
    assert names == ["brief", "prepare", "dev", "restore", "test",
                     "editor-tests", "conformance", "review", "qa-prepare",
                     "qa", "commit"]
    steps = {s["name"]: s for s in raw["steps"]}
    assert steps["prepare"]["command"] == (
        'if [ -d frontend ]; then cd frontend && npm ci && cd ..; '
        'fi && dotnet restore src/App.sln')
    assert steps["prepare"]["network"] is True
    assert steps["prepare"]["timeout"] == 3600
    assert steps["qa-prepare"]["command"] == (
        'if [ -d frontend ]; then cd frontend && npm ci; fi')
    assert steps["qa-prepare"]["network"] is True
    assert all("setup" not in step for step in raw["steps"])
    assert steps["test"]["command"] == (
        'dotnet test src/App.sln --filter "Category!=Database"')
    assert steps["editor-tests"]["command"] == (
        'cd frontend && npm ci && npm test')
    assert raw["caches"] == ["qa/.browsers"]
    cfg = load_config(path)
    assert cfg.isolation.seccomp_profile == "bundled:chromium-userns"
    assert (tmp_path / "NuGet.Config").is_file()
    gitignore = (tmp_path / ".gitignore").read_text()
    for entry in ("bin/", "obj/", ".nuget-packages/", "qa/.browsers/"):
        assert entry in gitignore.splitlines()


def test_detect_rust_repo(tmp_path: Path):
    _rust_repo(tmp_path)
    (tmp_path / "Cargo.lock").write_text("\n", encoding="utf-8")
    result = detect(tmp_path)
    assert result.solutions == []
    assert result.frontend_dirs == []
    assert result.cargo_manifests == ["."]
    assert "Cargo.lock" in result.lockfiles
    assert result.readme == "README.md"


def test_detect_rust_workspace_prefers_roots(tmp_path: Path):
    _rust_repo(tmp_path, workspace=True)
    result = detect(tmp_path)
    assert result.cargo_manifests == ["."]


def test_rust_init_renders_loadable_pipeline(tmp_path: Path):
    _rust_repo(tmp_path)
    (tmp_path / "Cargo.lock").write_text("\n", encoding="utf-8")
    assert run_init(["--profile", "rust", "--yes",
                     "--dir", str(tmp_path)]) == 0
    path = tmp_path / "fabriek" / "pipeline.yaml"
    raw = yaml.safe_load(path.read_text())
    names = [s["name"] for s in raw["steps"]]
    assert names == ["brief", "prepare", "dev", "restore", "test", "review",
                     "qa", "commit"]
    steps = {s["name"]: s for s in raw["steps"]}
    assert steps["prepare"]["command"] == 'cd . && cargo fetch'
    assert steps["prepare"]["network"] is True
    assert all("setup" not in step for step in raw["steps"])
    assert steps["test"]["command"] == 'cd . && cargo test --locked --offline'
    for name in ("dev", "restore", "test"):
        assert steps[name]["env"]["CARGO_HOME"] == "{export}/.cargo-cache"
    assert raw["deps_policy"] == "locked"
    assert "Cargo.lock" in raw["lockfiles"]
    gitignore = (tmp_path / ".gitignore").read_text()
    for entry in ("target/", ".cargo-cache/"):
        assert entry in gitignore.splitlines()
    cfg = load_config(path)
    assert cfg.profile == "rust"
    assert cfg.isolation.image.startswith(
        "ghcr.io/lukedawilson/fabriek/dev-rust@sha256:")
    assert cfg.caches == [".cargo-cache"]


def test_optional_gate_absent_reconnects_chain(tmp_path: Path):
    _dotnet_repo(tmp_path, conformance=False)
    assert run_init(["--profile", "dotnet-node", "--yes",
                     "--dir", str(tmp_path)]) == 0
    raw = yaml.safe_load(
        (tmp_path / "fabriek" / "pipeline.yaml").read_text())
    steps = {s["name"]: s for s in raw["steps"]}
    assert "conformance" not in steps
    assert steps["editor-tests"]["on_pass"] == "review"


def test_frontend_dir_without_package_json_drops_editor_tests(tmp_path):
    _dotnet_repo(tmp_path)
    (tmp_path / "frontend" / "package.json").unlink()
    assert run_init(["--profile", "dotnet-node", "--yes",
                     "--dir", str(tmp_path),
                     "--frontend-dir", "frontend"]) == 0
    raw = yaml.safe_load(
        (tmp_path / "fabriek" / "pipeline.yaml").read_text())
    steps = {s["name"]: s for s in raw["steps"]}
    assert "editor-tests" not in steps
    assert steps["test"]["on_pass"] == "conformance"


def test_dev_and_qa_prepare_guard_absent_frontend(tmp_path):
    _dotnet_repo(tmp_path)
    assert run_init(["--profile", "dotnet-node", "--yes",
                     "--dir", str(tmp_path)]) == 0
    raw = yaml.safe_load(
        (tmp_path / "fabriek" / "pipeline.yaml").read_text())
    steps = {s["name"]: s for s in raw["steps"]}
    assert steps["prepare"]["command"] == (
        'if [ -d frontend ]; then cd frontend && npm ci && cd ..; '
        'fi && dotnet restore src/App.sln')
    assert steps["qa-prepare"]["command"] == (
        'if [ -d frontend ]; then cd frontend && npm ci; fi')


def test_unknown_profile_exits_one(tmp_path: Path):
    assert run_init(["--profile", "nope", "--yes", "--dir", str(tmp_path)]) == 1


def test_existing_pipeline_refuses(tmp_path: Path):
    (tmp_path / "fabriek").mkdir()
    (tmp_path / "fabriek" / "pipeline.yaml").write_text(
        "name: old\n", encoding="utf-8")
    assert run_init(["--profile", "python", "--yes", "--dir", str(tmp_path)]) == 1


def test_fresh_repo_without_agents_md_renders_valid_brief_inputs(tmp_path: Path):
    (tmp_path / "pyproject.toml").write_text(
        "[project]\nname = 'fixture'\nversion = '0.1.0'\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "uv.lock").write_text("\n", encoding="utf-8")
    assert run_init(["--profile", "python", "--yes",
                     "--dir", str(tmp_path)]) == 0
    path = tmp_path / "fabriek" / "pipeline.yaml"
    cfg = load_config(path)
    brief = next(step for step in cfg.steps if step.name == "brief")
    assert brief.brief_inputs is not None
    assert "AGENTS.md" not in brief.brief_inputs.include
    for step in cfg.steps:
        validate_brief_inputs(tmp_path, step)


def _custom_go_profile(root: Path) -> Path:
    profile = root / "my-go.yaml"
    profile.write_text(
        "name: my-go\n"
        "engine_min: 0.9.2\n"
        "description: Go project\n"
        "isolation:\n"
        "  image: ghcr.io/acme/go-dev:1.24\n"
        "  cpus: 2\n",
        encoding="utf-8")
    return profile


def _custom_go_recipe(root: Path) -> Path:
    recipe = root / "go-recipe.yaml"
    recipe.write_text(
        "name: go\n"
        "placeholders:\n"
        "  __GOMOD__: .\n"
        "steps:\n"
        "  - name: prepare\n"
        "    kind: command\n"
        "    command: cd __GOMOD__ && go mod download\n"
        "    timeout: 3600\n"
        "    network: true\n"
        "    egress: {targets: [proxy.golang.org, sum.golang.org, storage.googleapis.com]}\n"
        "    mounts: [{path: \".\", mode: rw}]\n"
        "    rerun_on_resume: true\n"
        "    on_pass: dev\n"
        "  - name: dev\n"
        "    kind: agent\n"
        "    agent: dev\n"
        "    produces: implementation-summary.md\n"
        "    mounts: [{path: \".\", mode: rw}]\n"
        "    on_pass: test\n"
        "  - name: test\n"
        "    kind: command\n"
        "    command: cd __GOMOD__ && go test ./...\n"
        "    timeout: 600\n"
        "    mounts: [{path: \".\", mode: rw}]\n"
        "    on_pass: commit\n"
        "    on_fail: {goto: prepare, retry: true}\n"
        "  - name: commit\n"
        "    kind: action\n"
        "    action: commit\n"
        "    params: {message: \"feat: construct {subject} (agent dev loop)\"}\n",
        encoding="utf-8")
    return recipe


def test_init_custom_profile_and_recipe_paths(tmp_path: Path, monkeypatch):
    (tmp_path / "README.md").write_text("# Fixture\n", encoding="utf-8")
    (tmp_path / "AGENTS.md").write_text("# Rules\n", encoding="utf-8")
    profile = _custom_go_profile(tmp_path)
    recipe = _custom_go_recipe(tmp_path)
    assert run_init(["--profile", str(profile), "--recipe", str(recipe),
                     "--yes", "--dir", str(tmp_path)]) == 0
    path = tmp_path / "fabriek" / "pipeline.yaml"
    raw = yaml.safe_load(path.read_text())
    assert raw["profile"] == "../my-go.yaml"
    names = [s["name"] for s in raw["steps"]]
    assert names == ["prepare", "dev", "test", "commit"]
    prepare = raw["steps"][0]
    assert prepare["command"] == "cd . && go mod download"
    assert prepare["timeout"] == 3600
    assert prepare["network"] is True
    assert prepare["egress"] == {
        "targets": ["proxy.golang.org", "sum.golang.org",
                    "storage.googleapis.com"]}
    assert prepare["mounts"] == [{"path": ".", "mode": "rw"}]
    assert prepare["rerun_on_resume"] is True
    assert prepare["on_pass"] == "dev"
    assert raw["steps"][2]["command"] == "cd . && go test ./..."
    assert raw["steps"][2]["on_fail"] == {"goto": "prepare", "retry": True}
    assert all("setup" not in step for step in raw["steps"])
    cfg = load_config(path)
    assert cfg.isolation.image == "ghcr.io/acme/go-dev:1.24"
    # the path-based profile resolves from any working directory
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    again = load_config(path)
    assert again.isolation.image == "ghcr.io/acme/go-dev:1.24"


def _template_body_without_injected_sections(text: str) -> str:
    """Return the prompt text outside recipe-rendered environment sections."""
    before, sep, rest = text.partition("## SANDBOX NOTES")
    assert sep
    _, sep, rest = rest.partition("## IMPOSSIBLE SET")
    assert sep
    _, sep, rules = rest.partition("## RULES")
    assert sep
    return before + rules


def _assert_neutral_generated_prompts(root: Path) -> None:
    agents = root / "fabriek" / "sdk_agents"
    texts = {}
    for name in ("dev.agent.md", "qa.agent.md", "review.agent.md"):
        text = (agents / name).read_text(encoding="utf-8")
        texts[name] = text
        checked = (
            _template_body_without_injected_sections(text)
            if name == "dev.agent.md" else text
        )
        for marker in PRODUCT_LEAKAGE_MARKERS:
            assert marker not in checked, f"{name}: {marker}"
        assert "{{" not in text, name
    dev = texts["dev.agent.md"]
    assert "SANDBOX NOTES" in dev.upper()
    assert "IMPOSSIBLE SET" in dev.upper()
    assert "your workspace mount for this step is rw" in dev


def test_init_prompts_are_consumer_neutral_for_every_recipe(tmp_path: Path):
    python_root = tmp_path / "python"
    python_root.mkdir()
    _python_repo(python_root)

    dotnet_root = tmp_path / "dotnet"
    dotnet_root.mkdir()
    _dotnet_repo(dotnet_root)

    rust_root = tmp_path / "rust"
    rust_root.mkdir()
    _rust_repo(rust_root)
    (rust_root / "Cargo.lock").write_text("\n", encoding="utf-8")

    custom_root = tmp_path / "custom"
    custom_root.mkdir()
    (custom_root / "README.md").write_text("# Fixture\n", encoding="utf-8")
    (custom_root / "AGENTS.md").write_text("# Rules\n", encoding="utf-8")
    profile = _custom_go_profile(custom_root)
    recipe = _custom_go_recipe(custom_root)

    cases = (
        (python_root, ["--profile", "python"]),
        (dotnet_root, ["--profile", "dotnet-node"]),
        (rust_root, ["--profile", "rust"]),
        (custom_root, ["--profile", str(profile), "--recipe", str(recipe)]),
    )
    for root, args in cases:
        assert run_init([*args, "--yes", "--dir", str(root)]) == 0
        load_config(root / "fabriek" / "pipeline.yaml")
        _assert_neutral_generated_prompts(root)


def test_init_flags_supply_detected_tokens_without_prompt(tmp_path: Path):
    assert run_init(["--profile", "dotnet-node", "--yes",
                     "--solution", "src/Custom.sln",
                     "--frontend-dir", "web",
                     "--dir", str(tmp_path)]) == 0
    raw = yaml.safe_load(
        (tmp_path / "fabriek" / "pipeline.yaml").read_text())
    steps = {s["name"]: s for s in raw["steps"]}
    assert steps["prepare"]["command"] == (
        "if [ -d web ]; then cd web && npm ci && cd ..; fi && "
        "dotnet restore src/Custom.sln")
    assert steps["test"]["command"] == (
        'dotnet test src/Custom.sln --filter "Category!=Database"')


def test_init_explicit_flag_wins_over_detection(tmp_path: Path):
    _dotnet_repo(tmp_path)
    assert run_init(["--profile", "dotnet-node", "--yes",
                     "--solution", "other/Other.sln",
                     "--frontend-dir", "web",
                     "--dir", str(tmp_path)]) == 0
    raw = yaml.safe_load(
        (tmp_path / "fabriek" / "pipeline.yaml").read_text())
    steps = {s["name"]: s for s in raw["steps"]}
    assert steps["prepare"]["command"] == (
        "if [ -d web ]; then cd web && npm ci && cd ..; fi && "
        "dotnet restore other/Other.sln")


def test_yes_with_no_detected_solution_names_the_flag(tmp_path: Path, capsys):
    assert run_init(["--profile", "dotnet-node", "--yes",
                     "--dir", str(tmp_path)]) == 1
    assert "--solution" in capsys.readouterr().err


def test_yes_with_no_detected_frontend_names_the_flag(tmp_path: Path, capsys):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "App.sln").write_text("\n", encoding="utf-8")
    assert run_init(["--profile", "dotnet-node", "--yes",
                     "--dir", str(tmp_path)]) == 1
    assert "--frontend-dir" in capsys.readouterr().err


def test_yes_with_multiple_solutions_names_the_flag(tmp_path: Path, capsys):
    for name in ("a", "b"):
        (tmp_path / name).mkdir()
        (tmp_path / name / f"{name.upper()}.sln").write_text("\n")
    (tmp_path / "frontend").mkdir()
    (tmp_path / "frontend" / "package.json").write_text("{}")
    assert run_init(["--profile", "dotnet-node", "--yes",
                     "--dir", str(tmp_path)]) == 1
    assert "--solution" in capsys.readouterr().err

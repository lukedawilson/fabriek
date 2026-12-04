"""The qa-e2e demo has a cross-repo mode and an in-repo mode.

The full run needs the Docker sandbox, so the automated tests exercise the
workspace builder through the script's dry-run path. Cross-repo still makes
two committed git repositories, two mechanical pipelines, two plan sources,
and a manifest, then asks the real fanout parser to plan them. In-repo makes
one committed git repository with two plan sources, no manifest, and asks the
bare two-plan invocation to plan its two entries.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from fabriek.core.config import load_config

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "qa-e2e.sh"


def _run(
    tmp_path: Path,
    *args: str,
    env_extra: dict[str, str] | None = None,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHON"] = sys.executable
    env["QA_E2E_WORKDIR"] = str(tmp_path / "workspace")
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        ["bash", str(SCRIPT), "--dry-run", *args],
        cwd=cwd or REPO_ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=120,
        check=False,
    )


def _write_python_wrapper(path):
    """Expose an interpreter with this test's dependencies at ``path``.

    A generated bash shim cannot run when pytest's tmp directory is mounted
    noexec, and a bare symlink to the interpreter loses the venv because
    Python resolves the symlink target's prefix. When the test interpreter
    is a venv, mirror the venv layout with symlinks instead: the interpreter
    in ``bin``, a copy of ``pyvenv.cfg``, and a ``lib`` symlink to the real
    site-packages. Files under the tmp path are only symlinks and a config
    copy, so nothing there needs the execute bit.
    """
    venv_cfg = Path(sys.prefix) / "pyvenv.cfg"
    if venv_cfg.is_file():
        root = path.parent.parent
        path.parent.mkdir(parents=True, exist_ok=True)
        root.mkdir(parents=True, exist_ok=True)
        (root / "pyvenv.cfg").write_bytes(venv_cfg.read_bytes())
        lib = root / "lib"
        if not lib.exists():
            lib.symlink_to(Path(sys.prefix) / "lib")
        if path.is_symlink() or path.exists():
            path.unlink()
        path.symlink_to(Path(sys.executable))
        return
    search_path = os.pathsep.join(entry for entry in sys.path if entry)
    path.write_text(
        "#!/usr/bin/env bash\n"
        f'export PYTHONPATH="{search_path}${{PYTHONPATH:+:$PYTHONPATH}}"\n'
        f'exec "{sys.executable}" "$@"\n',
        encoding="utf-8",
    )
    path.chmod(0o755)


def test_dry_run_builds_two_sibling_repos_and_a_manifest(tmp_path):
    result = _run(tmp_path)

    assert result.returncode == 0, result.stderr
    workspace = tmp_path / "workspace"
    manifest = workspace / "fanout.yaml"
    assert manifest.is_file()

    for name in ("alpha", "beta"):
        repo = workspace / "repos" / name
        assert repo.is_dir()
        config = load_config(repo / "fabriek" / "pipeline.yaml")
        assert [step.name for step in config.steps] == ["write", "verify"]
        assert name in (config.steps[0].command or "")
        assert (repo / "planning-docs" / "demo.md").is_file()

        tracked = subprocess.run(
            ["git", "-C", str(repo), "ls-files"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.splitlines()
        assert "fabriek/pipeline.yaml" in tracked
        assert "planning-docs/demo.md" in tracked

    assert "alpha" in result.stdout
    assert "beta" in result.stdout
    assert str(workspace) in result.stdout


def test_in_repo_dry_run_builds_one_repo_with_two_plans(tmp_path):
    result = _run(tmp_path, "--in-repo")

    assert result.returncode == 0, result.stderr
    workspace = tmp_path / "workspace"
    repo = workspace / "repo"
    assert repo.is_dir()
    assert not (workspace / "repos").exists()
    assert not (workspace / "fanout.yaml").exists()
    assert len(list(workspace.rglob(".git"))) == 1

    config = load_config(repo / "fabriek" / "pipeline.yaml")
    assert [step.name for step in config.steps] == ["write", "verify"]
    assert "in-repo" in (config.steps[0].command or "")

    tracked = subprocess.run(
        ["git", "-C", str(repo), "ls-files"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    assert "fabriek/pipeline.yaml" in tracked
    for plan in ("planning-docs/demo.md", "planning-docs/demo-two.md"):
        assert (repo / plan).is_file()
        assert plan in tracked

    assert str(repo) in result.stdout
    assert "In-repo fanout" in result.stdout
    assert "Manifest:" not in result.stdout
    assert "fanout plan: 2 entries" in result.stdout
    assert "label:    plan demo.md" in result.stdout
    assert "label:    plan demo-two.md" in result.stdout


def test_dry_run_keeps_the_workspace_for_inspection(tmp_path):
    result = _run(tmp_path, "--keep")

    assert result.returncode == 0, result.stderr
    assert (tmp_path / "workspace" / "repos" / "alpha").is_dir()
    assert "Workspace kept" in result.stdout


def test_relative_python_override_is_absolute_before_the_workspace_cd(
        tmp_path):
    bin_dir = tmp_path / "venv" / "bin"
    bin_dir.mkdir(parents=True)
    wrapper = bin_dir / "python"
    _write_python_wrapper(wrapper)

    result = _run(tmp_path, env_extra={"PYTHON": "./venv/bin/python"},
                  cwd=tmp_path)

    assert result.returncode == 0, result.stderr
    assert (tmp_path / "workspace" / "fanout.yaml").is_file()


def test_bare_python_command_name_is_resolved_through_path(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    wrapper = bin_dir / "python3"
    _write_python_wrapper(wrapper)
    path = f"{bin_dir}:{os.environ.get('PATH', '')}"

    result = _run(tmp_path, env_extra={"PYTHON": "python3", "PATH": path})

    assert result.returncode == 0, result.stderr
    assert (tmp_path / "workspace" / "fanout.yaml").is_file()


def test_default_demo_runs_for_three_minutes(tmp_path):
    result = _run(tmp_path)

    assert result.returncode == 0, result.stderr
    for name in ("alpha", "beta"):
        config = load_config(
            tmp_path / "workspace" / "repos" / name / "fabriek" / "pipeline.yaml")
        commands = [step.command or "" for step in config.steps]
        assert all("time.sleep(90)" in command for command in commands)


def test_demo_duration_override_is_split_across_both_steps(tmp_path):
    result = _run(tmp_path, env_extra={"QA_E2E_SECONDS": "600"})

    assert result.returncode == 0, result.stderr
    config = load_config(
        tmp_path / "workspace" / "repos" / "alpha" / "fabriek" / "pipeline.yaml")
    assert all("time.sleep(300)" in (step.command or "")
               for step in config.steps)


def test_demo_duration_rejects_a_non_positive_value(tmp_path):
    result = _run(tmp_path, env_extra={"QA_E2E_SECONDS": "0"})

    assert result.returncode == 2
    assert "QA_E2E_SECONDS" in result.stderr


def _run_relative(tmp_path: Path, relative: str, *,
                  env_extra: dict[str, str] | None = None,
                  use_env: bool = False) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHON"] = sys.executable
    env.pop("QA_E2E_WORKDIR", None)
    if use_env:
        env["QA_E2E_WORKDIR"] = relative
    if env_extra:
        env.update(env_extra)
    args = ["bash", str(SCRIPT), "--dry-run"]
    if not use_env:
        args.extend(["--workdir", relative])
    return subprocess.run(
        args, cwd=REPO_ROOT, env=env, text=True, capture_output=True,
        timeout=120, check=False)


def test_relative_workdir_is_resolved_to_absolute(tmp_path):
    target = tmp_path / "relative-workspace"
    relative = os.path.relpath(target, REPO_ROOT)
    result = _run_relative(tmp_path, relative)
    assert result.returncode == 0, result.stderr
    manifest = target / "fanout.yaml"
    assert manifest.is_file()
    assert str(target) in result.stdout
    assert str(target) != relative


def test_relative_qa_e2e_workdir_is_resolved_to_absolute(tmp_path):
    target = tmp_path / "env-workspace"
    relative = os.path.relpath(target, REPO_ROOT)
    result = _run_relative(tmp_path, relative, use_env=True)
    assert result.returncode == 0, result.stderr
    assert (target / "fanout.yaml").is_file()
    assert str(target) in result.stdout

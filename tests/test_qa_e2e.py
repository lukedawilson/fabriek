"""The qa-e2e demo builds two real sibling repos and a real manifest.

The full run needs the Docker sandbox, so the automated test exercises the
workspace builder through the script's dry-run path. That path still makes
two committed git repositories, two mechanical pipelines, two plan sources,
and a manifest, then asks the real cross-repo fanout parser to plan them.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from fabriek.core.config import load_config

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "qa-e2e.sh"


def _run(tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHON"] = sys.executable
    env["QA_E2E_WORKDIR"] = str(tmp_path / "workspace")
    return subprocess.run(
        ["bash", str(SCRIPT), "--dry-run", *args],
        cwd=REPO_ROOT,
        env=env,
        text=True,
        capture_output=True,
        timeout=120,
        check=False,
    )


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


def test_dry_run_keeps_the_workspace_for_inspection(tmp_path):
    result = _run(tmp_path, "--keep")

    assert result.returncode == 0, result.stderr
    assert (tmp_path / "workspace" / "repos" / "alpha").is_dir()
    assert "Workspace kept" in result.stdout

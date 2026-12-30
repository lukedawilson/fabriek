"""First-loop docs: commit the pipeline and plan before the validated run."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def test_readme_first_loop_requires_git_and_commits_before_run():
    readme = _read("README.md")
    assert "| Git repository |" in readme
    assert "pipx install fabriek" in readme
    assert "pipx install fabriek --pre" not in readme
    assert "lockfiles: [uv.lock]" in readme
    assert "mounts: [{ path: ., mode: rw }]" in readme

    add_index = readme.index(
        "git add .gitignore fabriek fabriek.env.example plans")
    commit_index = readme.index('git commit -m "Add fabriek pipeline"')
    dry_run_index = readme.index(
        "fabriek fabriek/pipeline.yaml --plan plans/my-change.md --dry-run")
    run_index = readme.index(
        "fabriek fabriek/pipeline.yaml --plan plans/my-change.md",
        dry_run_index + 1,
    )
    assert add_index < commit_index < dry_run_index < run_index
    assert "premise file" in readme.lower()
    assert "dotnet-node" in readme
    assert "NuGet.Config" in readme
    assert readme.index("NuGet.Config") < commit_index


def test_authoring_commits_before_dry_run_and_passes_the_plan():
    authoring = _read("docs/authoring.md")
    commit_index = authoring.index('git commit -m "Add fabriek pipeline"')
    dry_run_index = authoring.index(
        "fabriek fabriek/pipeline.yaml --plan plans/my-change.md --dry-run")
    run_index = authoring.index(
        "fabriek fabriek/pipeline.yaml --plan plans/my-change.md",
        dry_run_index + 1,
    )
    assert commit_index < dry_run_index < run_index

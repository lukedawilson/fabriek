"""Control-plane git operations use real git in a temp dir (no mocks)."""

from __future__ import annotations

import subprocess

from fabriek.cluster.git_ops import (clone_workspace, commit_all,
                                     ensure_branch, push_branch)


def _git(*argv, cwd=None):
    result = subprocess.run(["git", *argv], cwd=cwd, capture_output=True,
                            text=True, check=False)
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_clone_branch_commit_and_push(tmp_path, monkeypatch):
    for name in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(name, "fabriek test")
    for email in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(email, "test@example.test")

    origin = tmp_path / "origin.git"
    _git("init", "--bare", "--initial-branch=main", str(origin))
    seed = tmp_path / "seed"
    _git("clone", str(origin), str(seed))
    (seed / "README.md").write_text("hello\n")
    _git("add", "-A", cwd=seed)
    _git("commit", "-m", "seed", cwd=seed)
    _git("push", "origin", "main", cwd=seed)

    run = {"run_id": "r1", "repo_url": str(origin), "git_ref": "main"}
    workspace = clone_workspace(run, tmp_path / "root")
    ensure_branch(workspace, "loop/fanout/x")
    (workspace / "feature.txt").write_text("feature\n")
    sha = commit_all(workspace, "feat: construct x")
    assert sha and len(sha.strip()) == 40
    push_branch(workspace, "loop/fanout/x")

    branches = _git("--git-dir", str(origin), "for-each-ref",
                    "--format=%(refname:short)")
    assert "loop/fanout/x" in branches.split()


def test_commit_all_reports_a_clean_tree(tmp_path, monkeypatch):
    for name in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(name, "fabriek test")
    for email in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(email, "test@example.test")
    repo = tmp_path / "repo"
    repo.mkdir()
    _git("init", "--initial-branch=main", cwd=repo)
    (repo / "a.txt").write_text("a\n")
    assert commit_all(repo, "first")
    assert commit_all(repo, "again") is None

"""Control-plane git operations (unit 6): identity, checkout, token safety."""

from __future__ import annotations

import subprocess

import pytest

from fabriek.cluster.git_ops import (GitError, authenticated_url,
                                      clone_workspace, commit_all,
                                      ensure_branch, push_branch, redact)


def _git(*argv, cwd=None):
    result = subprocess.run(["git", *argv], cwd=cwd, capture_output=True,
                            text=True, check=False)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def _seed(tmp_path):
    _git("init", "--bare", "--initial-branch=main",
         str(tmp_path / "origin.git"))
    origin = tmp_path / "origin.git"
    seed = tmp_path / "seed"
    _git("clone", str(origin), str(seed))
    _git("config", "user.name", "seed", cwd=seed)
    _git("config", "user.email", "seed@example.test", cwd=seed)
    (seed / "README.md").write_text("hello\n")
    _git("add", "-A", cwd=seed)
    _git("commit", "-m", "seed", cwd=seed)
    _git("push", "origin", "main", cwd=seed)
    return origin, seed


def _author(monkeypatch):
    monkeypatch.setenv("FABRIEK_GIT_AUTHOR_NAME", "fabriek test")
    monkeypatch.setenv("FABRIEK_GIT_AUTHOR_EMAIL", "test@example.test")


def test_clone_checks_out_the_submitted_commit(tmp_path, monkeypatch):
    _author(monkeypatch)
    origin, seed = _seed(tmp_path)
    sha = _git("rev-parse", "HEAD", cwd=seed)
    run = {"run_id": "r1", "repo_url": str(origin), "git_ref": "HEAD",
           "overrides": {"git_sha": sha}}
    workspace = clone_workspace(run, tmp_path / "root")
    assert _git("rev-parse", "HEAD", cwd=workspace) == sha


def test_clone_accepts_a_branch_ref_too(tmp_path, monkeypatch):
    _author(monkeypatch)
    origin, _seed_dir = _seed(tmp_path)
    run = {"run_id": "r1", "repo_url": str(origin), "git_ref": "main"}
    workspace = clone_workspace(run, tmp_path / "root")
    assert (workspace / "README.md").read_text() == "hello\n"


def test_commit_uses_the_configured_author(tmp_path, monkeypatch):
    _author(monkeypatch)
    origin, _seed_dir = _seed(tmp_path)
    run = {"run_id": "r1", "repo_url": str(origin), "git_ref": "main"}
    workspace = clone_workspace(run, tmp_path / "root")
    (workspace / "README.md").write_text("changed\n")
    sha = commit_all(workspace, "change")
    assert sha == _git("rev-parse", "HEAD", cwd=workspace)
    author = _git("show", "-s", "--format=%an <%ae>", "HEAD", cwd=workspace)
    assert author == "fabriek test <test@example.test>"


def test_commit_requires_an_identity(tmp_path, monkeypatch):
    monkeypatch.delenv("FABRIEK_GIT_AUTHOR_NAME", raising=False)
    monkeypatch.delenv("FABRIEK_GIT_AUTHOR_EMAIL", raising=False)
    origin, _seed_dir = _seed(tmp_path)
    run = {"run_id": "r1", "repo_url": str(origin), "git_ref": "main"}
    workspace = clone_workspace(run, tmp_path / "root")
    (workspace / "README.md").write_text("changed\n")
    with pytest.raises(GitError, match="author identity"):
        commit_all(workspace, "change")


def test_commit_all_reports_a_clean_tree(tmp_path, monkeypatch):
    _author(monkeypatch)
    origin, _seed_dir = _seed(tmp_path)
    run = {"run_id": "r1", "repo_url": str(origin), "git_ref": "main"}
    workspace = clone_workspace(run, tmp_path / "root")
    assert commit_all(workspace, "no change") is None


def test_existing_remote_branch_is_reused(tmp_path, monkeypatch):
    _author(monkeypatch)
    origin, seed = _seed(tmp_path)
    _git("checkout", "-b", "loop/fanout/x", cwd=seed)
    (seed / "branch.txt").write_text("branch\n")
    _git("add", "-A", cwd=seed)
    _git("commit", "-m", "branch", cwd=seed)
    _git("push", "origin", "loop/fanout/x", cwd=seed)
    run = {"run_id": "r1", "repo_url": str(origin), "git_ref": "main"}
    workspace = clone_workspace(run, tmp_path / "root")
    ensure_branch(workspace, "loop/fanout/x")
    assert (workspace / "branch.txt").read_text() == "branch\n"


def test_push_lands_on_the_bare_repo(tmp_path, monkeypatch):
    _author(monkeypatch)
    origin, _seed_dir = _seed(tmp_path)
    run = {"run_id": "r1", "repo_url": str(origin), "git_ref": "main"}
    workspace = clone_workspace(run, tmp_path / "root")
    ensure_branch(workspace, "loop/fanout/y")
    (workspace / "new.txt").write_text("new\n")
    sha = commit_all(workspace, "new")
    push_branch(workspace, "loop/fanout/y", repo_url=str(origin))
    remote_sha = _git("rev-parse", "loop/fanout/y", cwd=origin)
    assert remote_sha == sha


def test_ssh_remote_is_rejected():
    with pytest.raises(GitError, match="SSH git remote"):
        authenticated_url("git@example.test:org/repo.git", "token")


def test_credentials_are_redacted_from_errors():
    text = "fatal: https://x-access-token:secret@example.test/org/repo.git"
    assert "secret" not in redact(text)
    assert "[REDACTED]" in redact(text)

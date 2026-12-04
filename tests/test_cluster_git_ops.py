"""Control-plane git operations (unit 6): identity, checkout, token safety."""

from __future__ import annotations

import subprocess

import pytest

from fabriek.cluster.git_ops import (GitError, authenticated_url,
                                      clone_workspace, commit_all,
                                      ensure_branch, push_branch, redact,
                                      scoped_origin)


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


def test_clone_checkout_uses_end_of_options(tmp_path, monkeypatch):
    from fabriek.cluster import git_ops

    calls: list[list[str]] = []
    monkeypatch.setattr(
        git_ops, "_run",
        lambda argv, **_kwargs: calls.append(list(argv)) or "")
    sha = "a" * 40
    run = {"run_id": "r1", "repo_url": "https://example.test/repo.git",
           "git_ref": "main", "overrides": {"git_sha": sha}}
    git_ops.clone_workspace(run, tmp_path / "root")
    checkout = next(argv for argv in calls
                    if argv[:2] == ["git", "checkout"])
    assert checkout[:4] == [
        "git", "checkout", "--detach", "--end-of-options"]
    assert checkout[-1] == sha


def test_clone_rejects_a_dash_leading_ref_before_git(tmp_path, monkeypatch):
    from fabriek.cluster import git_ops

    def must_not_run(*_args, **_kwargs):
        raise AssertionError("git invoked before ref validation")

    monkeypatch.setattr(git_ops, "_run", must_not_run)
    run = {"run_id": "r1", "repo_url": "https://example.test/repo.git",
           "git_ref": "-oops"}
    with pytest.raises(ValueError, match="git ref"):
        git_ops.clone_workspace(run, tmp_path / "root")


def test_clone_rejects_a_bad_override_sha_before_git(tmp_path, monkeypatch):
    from fabriek.cluster import git_ops

    def must_not_run(*_args, **_kwargs):
        raise AssertionError("git invoked before sha validation")

    monkeypatch.setattr(git_ops, "_run", must_not_run)
    run = {"run_id": "r1", "repo_url": "https://example.test/repo.git",
           "git_ref": "main", "overrides": {"git_sha": "not-a-sha"}}
    with pytest.raises(ValueError, match="git sha"):
        git_ops.clone_workspace(run, tmp_path / "root")


def test_ensure_branch_keeps_a_submitted_start_point_positional(
        tmp_path, monkeypatch):
    from fabriek.cluster import git_ops

    calls: list[list[str]] = []

    def fake_run(argv, **_kwargs):
        calls.append(list(argv))
        if argv[:2] == ["git", "show-ref"]:
            raise git_ops.GitError("absent")
        return ""

    monkeypatch.setattr(git_ops, "_run", fake_run)
    monkeypatch.setattr(
        git_ops.subprocess, "run",
        lambda *args, **kwargs: type("R", (), {"returncode": 1})())
    git_ops.ensure_branch(tmp_path, "loop/fanout/x", base_sha="main")
    checkout = next(argv for argv in calls
                    if argv[:2] == ["git", "checkout"])
    assert checkout == [
        "git", "checkout", "-B", "loop/fanout/x", "--end-of-options", "main"]


def test_ensure_branch_starts_at_the_submitted_commit(tmp_path, monkeypatch):
    _author(monkeypatch)
    origin, seed = _seed(tmp_path)
    base = _git("rev-parse", "HEAD", cwd=seed)
    run = {"run_id": "r1", "repo_url": str(origin), "git_ref": "main"}
    workspace = clone_workspace(run, tmp_path / "root")
    ensure_branch(workspace, "loop/fanout/z", base_sha=base,
                  repo_url=str(origin))
    assert _git("rev-parse", "--abbrev-ref", "HEAD", cwd=workspace) \
        == "loop/fanout/z"
    assert _git("rev-parse", "HEAD", cwd=workspace) == base


def test_scoped_origin_attaches_then_restores_on_success(tmp_path):
    origin, _seed_dir = _seed(tmp_path)
    workspace = tmp_path / "repo"
    _git("clone", str(origin), str(workspace))
    clean = "https://example.test/org/repo.git"
    _git("remote", "set-url", "origin", clean, cwd=workspace)
    with scoped_origin(workspace, clean, "tenant-token"):
        assert "tenant-token" in _git("remote", "get-url", "origin",
                                      cwd=workspace)
    assert _git("remote", "get-url", "origin", cwd=workspace) == clean


def test_scoped_origin_restores_clean_origin_when_the_operation_raises(
        tmp_path):
    origin, _seed_dir = _seed(tmp_path)
    workspace = tmp_path / "repo"
    _git("clone", str(origin), str(workspace))
    clean = "https://example.test/org/repo.git"
    _git("remote", "set-url", "origin", clean, cwd=workspace)
    with pytest.raises(GitError, match="boom"):
        with scoped_origin(workspace, clean, "tenant-token"):
            assert "tenant-token" in _git("remote", "get-url", "origin",
                                          cwd=workspace)
            raise GitError("boom")
    assert _git("remote", "get-url", "origin", cwd=workspace) == clean


def test_failed_branch_fetch_leaves_no_credential(tmp_path, monkeypatch):
    _author(monkeypatch)
    origin, _seed_dir = _seed(tmp_path)
    run = {"run_id": "r1", "repo_url": str(origin), "git_ref": "main"}
    workspace = clone_workspace(run, tmp_path / "root")
    clean = "https://example.test/org/repo.git"
    _git("remote", "set-url", "origin", clean, cwd=workspace)

    def boom(argv, **_kwargs):
        raise GitError("fetch failed")

    monkeypatch.setattr("fabriek.cluster.git_ops._run", boom)
    with pytest.raises(GitError):
        ensure_branch(workspace, "loop/fanout/q", repo_url=clean,
                      token="tenant-secret-token")
    monkeypatch.undo()
    assert _git("remote", "get-url", "origin", cwd=workspace) == clean

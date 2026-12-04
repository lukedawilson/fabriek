"""Git operations the cluster worker performs control-plane side.

Clone the consumer repo at the submitted commit into the run worktree, land
the step results on the run's ``loop/fanout/<slug>`` branch, and commit/push
it with the tenant-scoped credential. Every failure is loud: the run fails,
the already-pushed branch and commit are left intact (business rules,
PR/report section). Credentials never appear in an error message, an SSH
remote is refused rather than silently pushed unauthenticated, and the token
is restored off the remote after the push.
"""

from __future__ import annotations

import os
import re
import subprocess
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Mapping

from .run_store import validate_git_ref, validate_git_sha


class GitError(RuntimeError):
    """A control-plane git operation failed."""


_CREDENTIAL_URL = re.compile(r"(https?://)([^/@\s]+)@")


def redact(text: str) -> str:
    """Strip embedded credentials from any text that may be logged."""
    return _CREDENTIAL_URL.sub(r"\1[REDACTED]@", text or "")


def _run(argv: list[str], *, cwd: Path | None = None,
         env: dict[str, str] | None = None) -> str:
    result = subprocess.run(argv, cwd=cwd, env=env, capture_output=True,
                            text=True, check=False)
    if result.returncode != 0:
        detail = redact(result.stderr.strip() or result.stdout.strip())
        raise GitError(
            f"{redact(' '.join(argv))} failed ({result.returncode}): {detail}")
    return result.stdout


def cluster_workspaces_root() -> Path:
    """The control-plane root holding every run's clone, audit, and logs."""
    return Path(os.environ.get("FABRIEK_CLUSTER_WORKSPACES",
                               "~/.fabriek/cluster")).expanduser()


def run_workspace_dir(run_id: str) -> Path:
    return cluster_workspaces_root() / str(run_id)


def run_audit_path(run_id: str) -> Path:
    return run_workspace_dir(run_id) / "audit.jsonl"


def contained_run_path(run_id: str, candidate: str | Path) -> Path:
    """Resolve ``candidate`` and require it inside the run's workspace.

    ``overrides["audit_path"]`` is submitter-controlled and ``log_ref`` is
    worker-written; neither is trusted as a filesystem path. Following
    symlinks means an escape through a link is refused too.
    """
    root = run_workspace_dir(run_id).resolve()
    path = Path(candidate).resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise ValueError(
            f"path {path} is outside the run workspace {root} for run "
            f"{run_id}") from exc
    return path


def commit_identity(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """The configured git author/committer identity.

    The submitter supplies it (CLI flags or ``FABRIEK_GIT_AUTHOR_*``); a
    missing value fails loudly rather than producing a commit with an
    identity the operator never chose.
    """
    source = os.environ if environ is None else environ
    name = source.get("FABRIEK_GIT_AUTHOR_NAME")
    email = source.get("FABRIEK_GIT_AUTHOR_EMAIL")
    if not name or not email:
        raise GitError(
            "git author identity is not configured: set "
            "FABRIEK_GIT_AUTHOR_NAME and FABRIEK_GIT_AUTHOR_EMAIL (or pass "
            "--git-author-name/--git-author-email when submitting)")
    return {
        "GIT_AUTHOR_NAME": name,
        "GIT_AUTHOR_EMAIL": email,
        "GIT_COMMITTER_NAME": name,
        "GIT_COMMITTER_EMAIL": email,
    }


def _commit_env(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ)
    env.update(commit_identity(environ))
    return env


@contextmanager
def scoped_origin(workspace: Path, repo_url: str | None,
                  token: str | None) -> Iterator[str]:
    """Attach the credential-bearing origin URL only for one operation.

    The clean URL is restored in ``finally`` on every path (success, git
    failure, and an exception raised by the caller), so a retained run
    directory never keeps a token in ``.git/config``.
    """
    workspace = Path(workspace)
    clean = (str(repo_url) if repo_url
             else _run(["git", "remote", "get-url", "origin"],
                       cwd=workspace).strip())
    attached = bool(token) and authenticated_url(clean, token) != clean
    if attached:
        _run(["git", "remote", "set-url", "origin",
              authenticated_url(clean, token)], cwd=workspace)
    try:
        yield clean
    finally:
        if attached:
            _run(["git", "remote", "set-url", "origin", clean], cwd=workspace)


def clone_workspace(run: dict[str, Any], root: Path,
                    *, token: str | None = None) -> Path:
    """Clone the consumer repo at the submitted commit into a per-run worktree.

    ``HEAD`` never reaches this function: the submitter resolves the base ref
    to a commit sha. The clone authenticates over HTTPS with the tenant token
    (an SSH remote is refused), then the clean URL is restored.
    """
    repo_url = run.get("repo_url")
    overrides = run.get("overrides") or {}
    git_sha = overrides.get("git_sha") or run.get("git_sha")
    git_ref = run.get("git_ref") or "main"
    if not repo_url:
        raise GitError("the run carries no repo_url to clone")
    git_ref = validate_git_ref(str(git_ref))
    if git_sha:
        git_sha = validate_git_sha(str(git_sha))
    dest = Path(root) / str(run["run_id"]) / "repo"
    if (dest / ".git").is_dir():
        with scoped_origin(dest, str(repo_url), token):
            _run(["git", "fetch", "--all", "--prune"], cwd=dest)
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        clone_url = authenticated_url(str(repo_url), token)
        try:
            _run(["git", "clone", "--", clone_url, str(dest)])
        finally:
            # A failed clone can still leave .git/config carrying the
            # credential; scrub it before the directory is retained.
            if (dest / ".git").is_dir() and clone_url != repo_url:
                try:
                    _run(["git", "remote", "set-url", "origin",
                          str(repo_url)], cwd=dest)
                except GitError:
                    pass
    target = git_sha or (None if git_ref in ("HEAD", None) else git_ref)
    if target:
        _run(["git", "checkout", "--detach", "--end-of-options",
              str(target)], cwd=dest)
    return dest


def ensure_branch(workspace: Path, branch: str,
                  base_sha: str | None = None, *,
                  repo_url: str | None = None,
                  token: str | None = None) -> None:
    """Start the run branch from ``origin/<branch>`` when it exists.

    Otherwise create it at the base commit. This runs BEFORE the PVC workspace
    is imported so the import lands on the right base, not on the clone's
    default branch. The fetch authenticates through a scoped origin so a
    private repository resolves without leaving the credential behind.
    """
    workspace = Path(workspace)
    with scoped_origin(workspace, repo_url, token):
        _run(["git", "fetch", "--all", "--prune"], cwd=workspace)
    exists = subprocess.run(
        ["git", "show-ref", "--verify", "--quiet",
         f"refs/remotes/origin/{branch}"],
        cwd=workspace, capture_output=True, text=True, check=False)
    if exists.returncode == 0:
        _run(["git", "checkout", "-B", branch, "--end-of-options",
              f"origin/{branch}"], cwd=workspace)
    elif base_sha:
        _run(["git", "checkout", "-B", branch, "--end-of-options",
              base_sha], cwd=workspace)
    else:
        _run(["git", "checkout", "-B", branch], cwd=workspace)


def commit_all(workspace: Path, message: str,
               environ: Mapping[str, str] | None = None) -> str | None:
    """Commit every change on the branch; returns the sha, or None if clean."""
    workspace = Path(workspace)
    _run(["git", "add", "-A"], cwd=workspace)
    status = _run(["git", "status", "--porcelain"], cwd=workspace)
    if not status.strip():
        return None
    _run(["git", "commit", "-m", message], cwd=workspace,
         env=_commit_env(environ))
    return _run(["git", "rev-parse", "HEAD"], cwd=workspace).strip()


def push_branch(workspace: Path, branch: str, *,
                token: str | None = None, repo_url: str | None = None) -> None:
    """Push the branch, authenticating over HTTPS and restoring the clean URL."""
    workspace = Path(workspace)
    with scoped_origin(workspace, repo_url, token):
        _run(["git", "push", "--set-upstream", "origin", branch],
             cwd=workspace)


def set_remote_url(workspace: Path, url: str) -> None:
    """Point origin at ``url`` (used to attach the tenant credential)."""
    _run(["git", "remote", "set-url", "origin", url], cwd=Path(workspace))


def authenticated_url(repo_url: str, token: str | None) -> str:
    """Embed the tenant token in an https URL (never logged).

    An SSH remote cannot carry the HTTPS token, so it is refused loudly: a
    push that silently runs unauthenticated is worse than a failed run.
    """
    if repo_url.startswith("git@") or repo_url.startswith("ssh://"):
        raise GitError(
            f"SSH git remote {repo_url!r} is not supported in cluster mode: "
            "use an https remote so the tenant token can authenticate")
    if not token:
        return repo_url
    if repo_url.startswith("https://"):
        return repo_url.replace(
            "https://", f"https://x-access-token:{token}@", 1)
    raise GitError(
        f"cannot authenticate git remote {repo_url!r}: expected an https URL")

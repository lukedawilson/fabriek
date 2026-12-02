"""Git operations the cluster worker performs control-plane side.

Clone the consumer repo into the run worktree, land the step results on the
run's ``loop/fanout/<slug>`` branch, and commit/push it with the tenant-scoped
credential. Every failure is loud: the run fails, the already-pushed branch and
commit are left intact (business rules, PR/report section).
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any


class GitError(RuntimeError):
    """A control-plane git operation failed."""


def _run(argv: list[str], *, cwd: Path | None = None,
         env: dict[str, str] | None = None) -> str:
    result = subprocess.run(argv, cwd=cwd, env=env, capture_output=True,
                            text=True, check=False)
    if result.returncode != 0:
        raise GitError(
            f"{' '.join(argv)} failed ({result.returncode}): "
            f"{result.stderr.strip() or result.stdout.strip()}")
    return result.stdout


def cluster_workspaces_root() -> Path:
    """The control-plane root holding every run's clone, audit, and logs."""
    return Path(os.environ.get("FABRIEK_CLUSTER_WORKSPACES",
                               "~/.fabriek/cluster")).expanduser()


def run_workspace_dir(run_id: str) -> Path:
    return cluster_workspaces_root() / str(run_id)


def run_audit_path(run_id: str) -> Path:
    return run_workspace_dir(run_id) / "audit.jsonl"


def clone_workspace(run: dict[str, Any], root: Path) -> Path:
    """Clone the consumer repo at the run's ref into a per-run worktree."""
    repo_url = run.get("repo_url")
    git_ref = run.get("git_ref") or "main"
    if not repo_url:
        raise GitError("the run carries no repo_url to clone")
    dest = Path(root) / str(run["run_id"]) / "repo"
    if (dest / ".git").is_dir():
        _run(["git", "fetch", "--all", "--prune"], cwd=dest)
        _run(["git", "checkout", git_ref], cwd=dest)
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    _run(["git", "clone", "--branch", git_ref, repo_url, str(dest)])
    return dest


def ensure_branch(workspace: Path, branch: str) -> None:
    """Create or reset the run's branch in the worktree (sync-back)."""
    _run(["git", "checkout", "-B", branch], cwd=Path(workspace))


def commit_all(workspace: Path, message: str) -> str | None:
    """Commit every change on the branch; returns the sha, or None if clean."""
    workspace = Path(workspace)
    _run(["git", "add", "-A"], cwd=workspace)
    status = _run(["git", "status", "--porcelain"], cwd=workspace)
    if not status.strip():
        return None
    _run(["git", "commit", "-m", message], cwd=workspace)
    return _run(["git", "rev-parse", "HEAD"], cwd=workspace).strip()


def push_branch(workspace: Path, branch: str) -> None:
    """Push the branch to origin; the tenant credential rides the remote URL."""
    _run(["git", "push", "--set-upstream", "origin", branch],
         cwd=Path(workspace))


def set_remote_url(workspace: Path, url: str) -> None:
    """Point origin at ``url`` (used to attach the tenant credential)."""
    _run(["git", "remote", "set-url", "origin", url], cwd=Path(workspace))


def authenticated_url(repo_url: str, token: str | None) -> str:
    """Embed the tenant token in an https URL (never logged)."""
    if not token:
        return repo_url
    if repo_url.startswith("https://"):
        return repo_url.replace("https://", f"https://x-access-token:{token}@", 1)
    return repo_url

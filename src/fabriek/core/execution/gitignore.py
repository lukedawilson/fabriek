"""Shared gitignore resolver (H12).

One ``git check-ignore`` implementation for the container backend and the
workspace-policy builder. A repository is detected by ``.git`` in the
workspace or an ancestor; no git stderr parsing and no ``git rev-parse``
probe.

``strict=True`` (the container default) raises for a non-empty non-repository.
``strict=False`` (the policy builder) returns an empty set for a
non-repository, including a non-empty one, without invoking git. When ``.git``
exists, a missing git executable or a failing ``git check-ignore`` raises in
both modes.
"""

from __future__ import annotations

import os
from pathlib import Path

from .boundary import SandboxError
from .command import CommandRunner, _default_runner


def _repo_root(repo: Path) -> bool:
    """A repository is signalled by ``.git`` at or above the workspace."""
    current = repo.resolve()
    while True:
        if (current / ".git").exists():
            return True
        if current.parent == current:
            return False
        current = current.parent


def resolve_ignored_paths(repo: str | Path,
                          runner: CommandRunner | None = None,
                          walk_root: str | Path | None = None,
                          *, strict: bool = True) -> frozenset[str]:
    """Resolve the repo's ignored-path set host-side via
    ``git check-ignore --stdin -z`` - covers ``.gitignore``,
    ``.git/info/exclude``, and global excludes, with default index-aware
    semantics (a tracked file is never ignored even if a pattern matches).
    One git subprocess, all candidate paths batched over stdin. ``walk_root``
    is the tree whose paths are checked (the export at sync-back time, so
    gitignored dirs created mid-run are caught); ``repo`` is always the git
    repository the ignore rules come from."""
    repo = Path(repo)
    walk = Path(walk_root) if walk_root is not None else repo
    runner = runner or _default_runner
    candidates: list[str] = []
    for dirpath, dirnames, filenames in os.walk(walk):
        dirnames[:] = [x for x in dirnames if x != ".git"]
        rel_dir = Path(dirpath).relative_to(walk)
        prefix = rel_dir.as_posix()
        if prefix == ".":
            prefix = ""
        for x in dirnames:
            candidates.append(f"{prefix}/{x}" if prefix else x)
        for x in filenames:
            candidates.append(f"{prefix}/{x}" if prefix else x)
    if not candidates:
        return frozenset()
    if not _repo_root(repo):
        if strict:
            raise SandboxError(
                "git check-ignore failed - the workspace must be a git "
                "repository with git on PATH (no .git found at or above "
                f"{repo})")
        return frozenset()
    payload = "\0".join(candidates) + "\0"
    res = runner.run(
        ["git", "-C", str(repo), "check-ignore", "--stdin", "-z"],
        input=payload, timeout=60)
    if res.exit_code not in (0, 1):
        raise SandboxError(
            "git check-ignore failed - the workspace must be a git repository "
            "with git on PATH (git said: "
            f"{res.stderr.strip() or res.stdout.strip()})")
    ignored: set[str] = set()
    for token in res.stdout.split("\0"):
        token = token.replace("\\", "/").rstrip("/")
        if token:
            ignored.add(token)
    return frozenset(ignored)

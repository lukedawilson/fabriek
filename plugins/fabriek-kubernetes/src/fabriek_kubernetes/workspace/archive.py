"""Filtered workspace archive planning and streaming.

The seed archive excludes ``.git``, gitignored paths, declared caches, the
state directory, and the policy's sync-excludes. Member validation rejects
absolute paths, ``..`` components, and paths that resolve outside the
workspace.
"""

from __future__ import annotations

import io
import os
import re
import subprocess
import tarfile
from collections.abc import Iterable
from dataclasses import dataclass, field

from fabriek.plugin import BackendConfigurationError

from .policy import WorkspacePolicy


@dataclass(frozen=True)
class ArchivePlan:
    source: str
    root: str
    entries: tuple[str, ...]
    total_bytes: int
    excludes: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class ArchiveStream:
    plan: ArchivePlan
    stream: object
    content_length: int | None = None


def validate_member(name: str, root: str) -> str:
    normalized = name.replace("\\", "/")
    if normalized.startswith("/") or (len(normalized) > 1 and
                                       normalized[1] == ":"):
        raise BackendConfigurationError(
            f"archive member is absolute: {name!r}")
    parts = normalized.split("/")
    if any(part == ".." for part in parts):
        raise BackendConfigurationError(
            f"archive member contains '..': {name!r}")
    resolved = os.path.abspath(os.path.join(root, normalized))
    root_abs = os.path.abspath(root)
    if os.path.commonpath([root_abs, resolved]) != root_abs:
        raise BackendConfigurationError(
            f"archive member escapes the workspace: {name!r}")
    return normalized


class WorkspaceArchive:
    def plan_local(self, workspace: str, policy: WorkspacePolicy) -> ArchivePlan:
        root = os.path.abspath(workspace)
        entries: list[str] = []
        total = 0
        state_dir = os.path.abspath(policy.state_dir) \
            if policy.state_dir else ""
        for dirpath, dirnames, filenames in os.walk(root, onerror=self._walk_error):
            dirnames[:] = sorted(
                name for name in dirnames
                if not self._skip_dir(dirpath, name, root, policy, state_dir))
            for filename in sorted(filenames):
                full = os.path.join(dirpath, filename)
                rel = os.path.relpath(full, root).replace(os.sep, "/")
                if not os.path.isfile(full):
                    continue
                if policy.is_excluded(rel):
                    continue
                validate_member(rel, root)
                entries.append(rel)
                try:
                    total += os.path.getsize(full)
                except OSError:
                    pass
        return ArchivePlan(source="local", root=root, entries=tuple(entries),
                           total_bytes=total,
                           excludes=tuple(policy.exclude_paths))

    def plan_commit(self, workspace: str,
                    policy: WorkspacePolicy) -> ArchivePlan | None:
        """Return the exact-commit plan only for an eligible public repo.

        The optimization is available only when the workspace is a clean
        git worktree on a full commit whose origin is a public GitHub HTTPS
        remote. Any other workspace uses the local filtered archive.
        """
        root = os.path.abspath(workspace)
        if not os.path.isdir(os.path.join(root, ".git")):
            return None
        try:
            head = self._git(root, ["rev-parse", "HEAD"]).strip()
            if not re.fullmatch(r"[0-9a-f]{40}", head):
                return None
            if self._git(root, ["status", "--porcelain"]).strip():
                return None
            remote = self._git(root, ["remote", "get-url", "origin"]).strip()
        except (OSError, subprocess.SubprocessError, ValueError):
            return None
        if not remote.startswith("https://github.com/"):
            return None
        local = self.plan_local(root, policy)
        return ArchivePlan(source="commit", root=root,
                           entries=local.entries, total_bytes=local.total_bytes,
                           excludes=local.excludes)

    def estimate_bytes(self, plan: ArchivePlan) -> int:
        return plan.total_bytes

    def open_seed_stream(self, plan: ArchivePlan) -> ArchiveStream:
        buffer = io.BytesIO()
        root = plan.root
        with tarfile.open(fileobj=buffer, mode="w") as tar:
            for rel in plan.entries:
                full = os.path.join(root, *rel.split("/"))
                tar.add(full, arcname=rel, recursive=False)
        data = buffer.getvalue()
        return ArchiveStream(plan=plan, stream=io.BytesIO(data),
                             content_length=len(data))

    def build_tar(self, workspace: str, files: Iterable[str],
                  policy: WorkspacePolicy) -> bytes:
        buffer = io.BytesIO()
        root = os.path.abspath(workspace)
        with tarfile.open(fileobj=buffer, mode="w") as tar:
            for rel in files:
                normalized = validate_member(rel, root)
                if policy.is_excluded(normalized):
                    continue
                full = os.path.join(root, *normalized.split("/"))
                if os.path.isfile(full):
                    tar.add(full, arcname=normalized, recursive=False)
        return buffer.getvalue()

    @staticmethod
    def _git(root: str, args: list[str]) -> str:
        result = subprocess.run(
            ["git", "-C", root, *args], capture_output=True, text=True,
            timeout=10, check=False)
        if result.returncode != 0:
            raise ValueError(f"git {' '.join(args)} failed")
        return result.stdout

    @staticmethod
    def _skip_dir(dirpath: str, name: str, root: str,
                  policy: WorkspacePolicy, state_dir: str) -> bool:
        full = os.path.abspath(os.path.join(dirpath, name))
        if name == ".git":
            return True
        if state_dir and full == state_dir:
            return True
        rel = os.path.relpath(full, root).replace(os.sep, "/")
        return policy.is_excluded(rel)

    @staticmethod
    def _walk_error(error: OSError) -> None:
        raise BackendConfigurationError(
            f"could not read the workspace: {error}") from error

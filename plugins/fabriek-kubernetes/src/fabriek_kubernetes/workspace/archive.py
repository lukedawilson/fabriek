"""Filtered workspace seed archive.

The archive is built from the local workspace and filtered by the
core-supplied policy. The plugin never runs ``git check-ignore`` and never
creates a full second copy of the workspace on disk.
"""

from __future__ import annotations

import io
import subprocess
import tarfile
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from fabriek.plugin import BackendConfigurationError

from .policy import WorkspacePolicy


@dataclass(frozen=True)
class ArchivePlan:
    source: str
    root: str
    entries: tuple[str, ...]
    total_bytes: int
    excludes: tuple[str, ...]
    content: bytes | None = None


@dataclass(frozen=True)
class ArchiveStream:
    plan: ArchivePlan
    stream: BinaryIO
    content_length: int | None = None


def _iter_files(workspace: Path, policy: WorkspacePolicy):
    for path in sorted(workspace.rglob("*")):
        if path.is_dir():
            continue
        rel = path.relative_to(workspace).as_posix()
        if policy.is_excluded(rel):
            continue
        yield path, rel


class WorkspaceArchive:
    def plan_local(self, workspace: str, policy: WorkspacePolicy) -> ArchivePlan:
        root = Path(workspace)
        if not root.is_dir():
            raise BackendConfigurationError(
                f"workspace {workspace!r} is not a directory")
        entries: list[str] = []
        total = 0
        for path, rel in _iter_files(root, policy):
            self.validate_member(rel, str(root))
            entries.append(rel)
            try:
                total += path.stat().st_size
            except OSError:
                continue
        return ArchivePlan(
            source="local", root=str(root), entries=tuple(entries),
            total_bytes=total,
            excludes=tuple(policy.exclude_paths) + tuple(policy.cache_paths))

    def plan_commit(self, workspace: str,
                    policy: WorkspacePolicy) -> ArchivePlan | None:
        """Return a commit archive plan only when every guard holds.

        The exact-commit archive is built from the local git object store with
        ``git archive`` (an exact-commit tree, not a second working copy). When
        any guard fails, or the archive yields no admissible entry, the local
        filtered archive remains the source of truth and ``None`` is returned.
        """
        root = Path(workspace)
        try:
            if subprocess.run(
                    ["git", "-C", str(root), "status", "--porcelain"],
                    capture_output=True, text=True, timeout=30,
                    check=False).stdout.strip():
                return None
            head = subprocess.run(
                ["git", "-C", str(root), "rev-parse", "HEAD"],
                capture_output=True, text=True, timeout=30, check=False)
            commit = head.stdout.strip()
            if head.returncode != 0 or len(commit) != 40:
                return None
            remote = subprocess.run(
                ["git", "-C", str(root), "remote", "get-url", "origin"],
                capture_output=True, text=True, timeout=30, check=False).stdout.strip()
            if not (remote.startswith("https://github.com/")
                    and remote.endswith(".git")):
                return None
            raw = subprocess.run(
                ["git", "-C", str(root), "archive", "--format=tar", commit],
                capture_output=True, timeout=60, check=False)
            if raw.returncode != 0 or not raw.stdout:
                return None
        except (OSError, subprocess.SubprocessError):
            return None
        content, entries, total = self._filter_tar(raw.stdout, policy)
        if not entries:
            return None
        return ArchivePlan(
            source="commit", root=str(root), entries=entries,
            total_bytes=total,
            excludes=tuple(policy.exclude_paths) + tuple(policy.cache_paths),
            content=content)

    def _filter_tar(self, raw: bytes,
                    policy: WorkspacePolicy) -> tuple[bytes, tuple[str, ...], int]:
        """Drop excluded and unsafe members from a tar stream."""
        entries: list[str] = []
        total = 0
        out = io.BytesIO()
        try:
            with tarfile.open(fileobj=io.BytesIO(raw), mode="r") as src, \
                    tarfile.open(fileobj=out, mode="w") as dst:
                for member in src.getmembers():
                    if not member.isfile():
                        continue
                    name = member.name[2:] if member.name.startswith("./") else member.name
                    if not name or name == ".":
                        continue
                    if policy.is_excluded(name):
                        continue
                    handle = src.extractfile(member)
                    if handle is None:
                        continue
                    data = handle.read()
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    info.mtime = 0
                    info.uid = 0
                    info.gid = 0
                    info.uname = ""
                    info.gname = ""
                    dst.addfile(info, io.BytesIO(data))
                    entries.append(name)
                    total += len(data)
        except tarfile.TarError as exc:
            raise BackendConfigurationError(
                "the exact-commit archive is not a valid tar stream") from exc
        return out.getvalue(), tuple(entries), total

    def estimate_bytes(self, plan: ArchivePlan) -> int:
        return plan.total_bytes

    def open_seed_stream(self, plan: ArchivePlan) -> ArchiveStream:
        if plan.content is not None:
            buffer = io.BytesIO(plan.content)
            buffer.seek(0)
            return ArchiveStream(plan=plan, stream=buffer,
                                 content_length=len(plan.content))
        root = Path(plan.root)
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w") as tar:
            for rel in plan.entries:
                rel = self.validate_member(rel, plan.root)
                path = (root / rel).resolve()
                if not path.is_file():
                    continue
                info = tar.gettarinfo(str(path), arcname=rel)
                info.mtime = 0
                info.uid = 0
                info.gid = 0
                info.uname = ""
                info.gname = ""
                with path.open("rb") as handle:
                    tar.addfile(info, handle)
        buffer.seek(0)
        return ArchiveStream(plan=plan, stream=buffer,
                             content_length=buffer.getbuffer().nbytes)

    def validate_member(self, name: str, root: str) -> str:
        if not name or name.startswith("/"):
            raise BackendConfigurationError(
                f"archive member {name!r} is absolute or empty")
        normalized = name.replace("\\", "/").strip("/")
        parts = [part for part in normalized.split("/") if part not in ("", ".")]
        if not parts or any(part == ".." for part in parts):
            raise BackendConfigurationError(
                f"archive member {name!r} contains a traversal component")
        rel = "/".join(parts)
        root_path = Path(root).resolve()
        candidate = (root_path / rel).resolve()
        try:
            candidate.relative_to(root_path)
        except ValueError as exc:
            raise BackendConfigurationError(
                f"archive member {name!r} escapes the workspace") from exc
        return rel

"""Filtered workspace seed archive.

The archive is built from the local workspace and filtered by the
core-supplied policy. The plugin never runs ``git check-ignore`` and never
creates a full second copy of the workspace on disk: seed and commit archives
are streamed through an owned temporary file.
"""

from __future__ import annotations

import hashlib
import os
import stat
import subprocess
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from fabriek.plugin import BackendConfigurationError

from .policy import WorkspacePolicy

MODE_ALLOWLIST = frozenset({0o600, 0o644, 0o700, 0o755})
_MODE_MAP = {0o664: 0o644, 0o775: 0o755}
_SPECIAL_BITS = 0o7000


@dataclass(frozen=True)
class BaselineEntry:
    path: str
    mode: int
    digest: str


@dataclass(frozen=True)
class ArchivePlan:
    source: str
    root: str
    entries: tuple[str, ...]
    total_bytes: int
    excludes: tuple[str, ...]
    content_path: str | None = None
    baseline: tuple[BaselineEntry, ...] = ()


class ArchiveStream:
    """An owned on-disk tar stream; ``close`` closes and unlinks it."""

    def __init__(self, plan: ArchivePlan, stream: BinaryIO, path: str,
                 content_length: int) -> None:
        self.plan = plan
        self.stream = stream
        self.path = path
        self.content_length = content_length
        self._closed = False

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.stream.close()
        finally:
            try:
                os.unlink(self.path)
            except OSError:
                pass

    def __enter__(self) -> "ArchiveStream":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()


def normalise_mode(mode: int) -> int:
    """Strip special bits and map common umask modes onto the allowlist."""
    bits = mode & 0o777
    if bits in MODE_ALLOWLIST:
        return bits
    mapped = _MODE_MAP.get(bits)
    if mapped is not None:
        return mapped
    raise BackendConfigurationError(
        f"file mode {bits:04o} is not in the allowlist "
        "(0600, 0644, 0700, 0755) and has no safe mapping")


def _safe_symlink_target(root: Path, rel: str, target: str,
                         policy: WorkspacePolicy) -> str:
    if not target or target.startswith("/"):
        raise BackendConfigurationError(
            f"symlink {rel!r} has an absolute target; absolute symlinks are "
            "not portable into the remote workspace")
    resolved = (root / rel).parent / target
    try:
        resolved = resolved.resolve()
        resolved.relative_to(root)
    except (ValueError, OSError) as exc:
        raise BackendConfigurationError(
            f"symlink {rel!r} points outside the workspace") from exc
    relative = resolved.relative_to(root).as_posix()
    if relative and policy.is_excluded(relative):
        raise BackendConfigurationError(
            f"symlink {rel!r} points into an excluded path")
    return target


def _inside_workspace(root: Path, absolute: str) -> bool:
    try:
        Path(absolute).resolve().relative_to(root)
    except (ValueError, OSError):
        return False
    return True


def _iter_entries(workspace: Path, policy: WorkspacePolicy):
    for dirpath, dirnames, filenames in os.walk(workspace, followlinks=False):
        current = Path(dirpath)
        rel_dir = current.relative_to(workspace).as_posix()
        keep_dirs: list[str] = []
        for name in dirnames:
            path = current / name
            rel = name if rel_dir == "." else f"{rel_dir}/{name}"
            if policy.is_excluded(rel):
                continue
            if path.is_symlink():
                yield path, rel, "symlink"
            else:
                keep_dirs.append(name)
        dirnames[:] = keep_dirs
        for name in filenames:
            path = current / name
            rel = name if rel_dir == "." else f"{rel_dir}/{name}"
            if policy.is_excluded(rel):
                continue
            if path.is_symlink():
                yield path, rel, "symlink"
            elif stat.S_ISREG(path.lstat().st_mode):
                yield path, rel, "file"
            else:
                raise BackendConfigurationError(
                    f"workspace entry {rel!r} is not a regular file or "
                    "symlink")


def _digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


class WorkspaceArchive:
    def plan_local(self, workspace: str, policy: WorkspacePolicy) -> ArchivePlan:
        root = Path(workspace)
        if not root.is_dir():
            raise BackendConfigurationError(
                f"workspace {workspace!r} is not a directory")
        entries: list[str] = []
        baseline: list[BaselineEntry] = []
        total = 0
        for path, rel, kind in _iter_entries(root, policy):
            self.validate_member(rel, str(root))
            entries.append(rel)
            stat = path.lstat()
            if kind == "symlink":
                target = os.readlink(path)
                _safe_symlink_target(root, rel, target, policy)
                baseline.append(BaselineEntry(
                    path=rel, mode=0o777, digest=f"symlink:{target}"))
                continue
            mode = normalise_mode(stat.st_mode)
            total += stat.st_size
            baseline.append(BaselineEntry(
                path=rel, mode=mode, digest=_digest(path)))
        return ArchivePlan(
            source="local", root=str(root), entries=tuple(entries),
            total_bytes=total,
            excludes=tuple(policy.exclude_paths) + tuple(policy.cache_paths),
            baseline=tuple(baseline))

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
            raw_handle = tempfile.NamedTemporaryFile(
                prefix="fabriek-git-archive-", suffix=".tar", delete=False)
            raw_path = raw_handle.name
            try:
                archived = subprocess.run(
                    ["git", "-C", str(root), "archive", "--format=tar",
                     commit],
                    stdout=raw_handle, stderr=subprocess.PIPE, timeout=60,
                    check=False)
            finally:
                raw_handle.close()
            if archived.returncode != 0 or os.path.getsize(raw_path) == 0:
                os.unlink(raw_path)
                return None
        except (OSError, subprocess.SubprocessError):
            return None
        try:
            out_path, entries, total = self._filter_tar(raw_path, policy)
        finally:
            try:
                os.unlink(raw_path)
            except OSError:
                pass
        try:
            local_entries = {rel for _path, rel, _kind in _iter_entries(
                Path(workspace), policy)}
        except BackendConfigurationError:
            os.unlink(out_path)
            return None
        if set(entries) != local_entries:
            os.unlink(out_path)
            return None
        if not entries:
            os.unlink(out_path)
            return None
        return ArchivePlan(
            source="commit", root=str(root), entries=entries,
            total_bytes=total,
            excludes=tuple(policy.exclude_paths) + tuple(policy.cache_paths),
            content_path=out_path)

    def _filter_tar(self, raw_path: str,
                    policy: WorkspacePolicy) -> tuple[str, tuple[str, ...], int]:
        """Drop excluded and unsafe members from a tar stream onto disk."""
        entries: list[str] = []
        total = 0
        out_handle = tempfile.NamedTemporaryFile(
            prefix="fabriek-commit-", suffix=".tar", delete=False)
        out_path = out_handle.name
        try:
            with open(raw_path, "rb") as raw_handle, \
                    tarfile.open(fileobj=raw_handle, mode="r") as src, \
                    tarfile.open(fileobj=out_handle, mode="w") as dst:
                for member in src.getmembers():
                    name = (member.name[2:] if member.name.startswith("./")
                            else member.name)
                    if not name or name in (".", ""):
                        continue
                    if policy.is_excluded(name):
                        continue
                    if member.issym():
                        info = tarfile.TarInfo(name)
                        info.type = tarfile.SYMTYPE
                        info.linkname = member.linkname
                        info.mode = 0o777
                        info.mtime = 0
                        dst.addfile(info)
                        entries.append(name)
                        continue
                    if not member.isfile():
                        continue
                    handle = src.extractfile(member)
                    if handle is None:
                        continue
                    info = tarfile.TarInfo(name)
                    info.size = member.size
                    info.mode = normalise_mode(member.mode)
                    info.mtime = 0
                    info.uid = 0
                    info.gid = 0
                    info.uname = ""
                    info.gname = ""
                    dst.addfile(info, handle)
                    entries.append(name)
                    total += member.size
            out_handle.close()
        except tarfile.TarError as exc:
            out_handle.close()
            os.unlink(out_path)
            raise BackendConfigurationError(
                "the exact-commit archive is not a valid tar stream") from exc
        except Exception:
            out_handle.close()
            os.unlink(out_path)
            raise
        return out_path, tuple(entries), total

    def estimate_bytes(self, plan: ArchivePlan) -> int:
        return plan.total_bytes

    def open_seed_stream(self, plan: ArchivePlan) -> ArchiveStream:
        handle, path = tempfile.mkstemp(prefix="fabriek-seed-", suffix=".tar")
        stream = os.fdopen(handle, "w+b")
        try:
            if plan.content_path is not None:
                with open(plan.content_path, "rb") as source:
                    while True:
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        stream.write(chunk)
                os.unlink(plan.content_path)
                stream.flush()
                size = stream.tell()
                stream.seek(0)
                return ArchiveStream(plan, stream, path, size)
            root = Path(plan.root)
            with tarfile.open(fileobj=stream, mode="w") as tar:
                for rel in plan.entries:
                    rel = self.validate_member(rel, plan.root)
                    path_obj = root / rel
                    if path_obj.is_symlink():
                        info = tarfile.TarInfo(rel)
                        info.type = tarfile.SYMTYPE
                        info.linkname = os.readlink(path_obj)
                        info.mode = 0o777
                        info.mtime = 0
                        tar.addfile(info)
                        continue
                    if not path_obj.is_file():
                        continue
                    stat = path_obj.lstat()
                    info = tarfile.TarInfo(rel)
                    info.size = stat.st_size
                    info.mode = normalise_mode(stat.st_mode)
                    info.mtime = 0
                    info.uid = 0
                    info.gid = 0
                    info.uname = ""
                    info.gname = ""
                    with path_obj.open("rb") as source:
                        tar.addfile(info, source)
            size = stream.tell()
            stream.seek(0)
        except Exception:
            stream.close()
            try:
                os.unlink(path)
            except OSError:
                pass
            raise
        return ArchiveStream(plan, stream, path, size)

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


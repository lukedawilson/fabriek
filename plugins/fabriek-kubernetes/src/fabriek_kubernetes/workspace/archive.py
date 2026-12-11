"""Filtered workspace archive planning and one in-memory seed snapshot.

The seed archive excludes ``.git`` at any depth, the plugin staging prefix at
the workspace root, gitignored paths, declared caches, the state directory,
and the policy's sync-excludes. Members are regular files and symlinks; a
symlinked directory is captured as a link and never followed. Member
canonicalization rejects absolute paths, drive prefixes, ``..`` components,
and NUL bytes, and strips a ``./`` seed root, interior ``.`` segments, repeated
slashes, and a trailing slash.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import stat
import subprocess
import tarfile
from dataclasses import dataclass, field

from fabriek.plugin import BackendConfigurationError

from .policy import WorkspacePolicy, state_dir_prefix

STAGING_PREFIX = ".fabriek-staging-"
_READ_CHUNK = 65536


@dataclass(frozen=True)
class ArchivePlan:
    source: str
    root: str
    entries: tuple[str, ...]
    total_bytes: int
    excludes: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class SeedEntry:
    path: str
    kind: str
    mode: int
    size: int
    sha256: str
    link_target: str


@dataclass(frozen=True)
class SeedArchive:
    stream: io.BytesIO
    entries: tuple[SeedEntry, ...]
    sha256: str
    size_bytes: int


def canonical_member(name: str) -> str:
    """Return the canonical relative member path or raise.

    Backslashes become slashes, repeated leading ``./`` is stripped, empty and
    interior ``.`` segments are dropped, repeated slashes collapse, and a
    trailing slash is removed. The raw tar root (``""``, ``"."``, ``"./"``) is
    returned as ``""``. Absolute paths, drive prefixes, ``..`` segments, and
    NUL bytes raise.
    """
    if "\x00" in name:
        raise BackendConfigurationError(
            f"archive member contains a NUL byte: {name!r}")
    normalized = name.replace("\\", "/")
    if normalized.startswith("/"):
        raise BackendConfigurationError(
            f"archive member is absolute: {name!r}")
    parts = normalized.split("/")
    if len(parts[0]) > 1 and parts[0][1] == ":":
        raise BackendConfigurationError(
            f"archive member has a drive prefix: {name!r}")
    out: list[str] = []
    for part in parts:
        if part in ("", "."):
            continue
        if part == "..":
            raise BackendConfigurationError(
                f"archive member contains '..': {name!r}")
        out.append(part)
    return "/".join(out)


def validate_member(name: str, root: str) -> str:
    normalized = canonical_member(name)
    if not normalized:
        return normalized
    resolved = os.path.abspath(os.path.join(root, normalized))
    root_abs = os.path.abspath(root)
    if os.path.commonpath([root_abs, resolved]) != root_abs:
        raise BackendConfigurationError(
            f"archive member escapes the workspace: {name!r}")
    return normalized


class WorkspaceArchive:
    def plan_local(self, workspace: str, policy: WorkspacePolicy) -> ArchivePlan:
        root = os.path.abspath(workspace)
        state_prefix = state_dir_prefix(root, policy.state_dir)
        entries: list[str] = []
        total = 0
        for dirpath, dirnames, filenames in os.walk(
                root, onerror=self._walk_error, followlinks=False):
            kept: list[str] = []
            for name in sorted(dirnames):
                full = os.path.join(dirpath, name)
                rel = os.path.relpath(full, root).replace(os.sep, "/")
                if self._skip_entry(rel, policy, state_prefix):
                    continue
                if os.path.islink(full):
                    validate_member(rel, root)
                    entries.append(rel)
                    continue
                kept.append(name)
            dirnames[:] = kept
            for filename in sorted(filenames):
                full = os.path.join(dirpath, filename)
                rel = os.path.relpath(full, root).replace(os.sep, "/")
                if self._skip_entry(rel, policy, state_prefix):
                    continue
                try:
                    info = os.lstat(full)
                except OSError:
                    continue
                if stat.S_ISLNK(info.st_mode):
                    validate_member(rel, root)
                    entries.append(rel)
                elif stat.S_ISREG(info.st_mode):
                    validate_member(rel, root)
                    entries.append(rel)
                    total += info.st_size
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

    def build_seed(self, plan: ArchivePlan) -> SeedArchive:
        """Read every planned entry once into one deterministic tar snapshot."""
        root = plan.root
        buffer = io.BytesIO()
        entries: list[SeedEntry] = []
        with tarfile.open(fileobj=buffer, mode="w",
                          format=tarfile.GNU_FORMAT) as tar:
            for rel in sorted(plan.entries):
                full = os.path.join(root, *rel.split("/"))
                try:
                    info = os.lstat(full)
                except OSError as exc:
                    raise BackendConfigurationError(
                        f"the workspace entry {rel!r} vanished while the "
                        f"seed snapshot was taken: {exc}") from exc
                if stat.S_ISLNK(info.st_mode):
                    target = self._read_link(full, rel)
                    member = self._member(rel, info)
                    member.type = tarfile.SYMTYPE
                    member.linkname = target
                    tar.addfile(member)
                    entries.append(SeedEntry(
                        path=rel, kind="symlink",
                        mode=stat.S_IMODE(info.st_mode), size=0, sha256="",
                        link_target=target))
                elif stat.S_ISREG(info.st_mode):
                    data = self._read_regular(full, rel)
                    digest = hashlib.sha256(data).hexdigest()
                    member = self._member(rel, info)
                    member.type = tarfile.REGTYPE
                    member.size = len(data)
                    tar.addfile(member, io.BytesIO(data))
                    entries.append(SeedEntry(
                        path=rel, kind="file",
                        mode=stat.S_IMODE(info.st_mode), size=len(data),
                        sha256=digest, link_target=""))
                else:
                    raise BackendConfigurationError(
                        f"the workspace entry {rel!r} changed type while the "
                        "seed snapshot was taken")
        data = buffer.getvalue()
        return SeedArchive(stream=io.BytesIO(data), entries=tuple(entries),
                           sha256=hashlib.sha256(data).hexdigest(),
                           size_bytes=len(data))

    @staticmethod
    def _member(rel: str, info: os.stat_result) -> tarfile.TarInfo:
        member = tarfile.TarInfo(rel)
        member.mode = stat.S_IMODE(info.st_mode)
        member.mtime = info.st_mtime
        member.uid = info.st_uid
        member.gid = info.st_gid
        return member

    @staticmethod
    def _read_link(full: str, rel: str) -> str:
        try:
            return os.readlink(full)
        except OSError as exc:
            raise BackendConfigurationError(
                f"the workspace symlink {rel!r} could not be read: {exc}"
            ) from exc

    @staticmethod
    def _read_regular(full: str, rel: str) -> bytes:
        try:
            descriptor = os.open(full, os.O_RDONLY | os.O_NOFOLLOW)
        except OSError as exc:
            raise BackendConfigurationError(
                f"the workspace file {rel!r} could not be opened for the "
                f"seed snapshot: {exc}") from exc
        try:
            chunks: list[bytes] = []
            while True:
                chunk = os.read(descriptor, _READ_CHUNK)
                if not chunk:
                    break
                chunks.append(chunk)
            return b"".join(chunks)
        except OSError as exc:
            raise BackendConfigurationError(
                f"the workspace file {rel!r} could not be read for the seed "
                f"snapshot: {exc}") from exc
        finally:
            os.close(descriptor)

    @staticmethod
    def _skip_entry(rel: str, policy: WorkspacePolicy,
                    state_prefix: str | None) -> bool:
        parts = rel.split("/")
        if any(part == ".git" for part in parts):
            return True
        if parts and parts[0].startswith(STAGING_PREFIX):
            return True
        if state_prefix and (rel == state_prefix
                             or rel.startswith(state_prefix + "/")):
            return True
        return policy.is_excluded(rel)

    @staticmethod
    def _git(root: str, args: list[str]) -> str:
        result = subprocess.run(
            ["git", "-C", root, *args], capture_output=True, text=True,
            timeout=10, check=False)
        if result.returncode != 0:
            raise ValueError(f"git {' '.join(args)} failed")
        return result.stdout

    @staticmethod
    def _walk_error(error: OSError) -> None:
        raise BackendConfigurationError(
            f"could not read the workspace: {error}") from error

"""Validate and apply an export inventory through a no-follow write path.

The archive is staged under the workspace root, preflighted for every target
through directory descriptors, and only then written with an atomic
same-filesystem rename. ``.git`` at any depth, the plugin staging prefix, and
the state directory are never written. Directories, symlinks, FIFOs, devices,
and other non-file members are recorded as present but never materialized.
A seeded local file or symlink is deleted only when the remote inventory no
longer has it and the local object is unchanged since seeding; every edit,
new file, directory, special file, excluded path, and ``.git`` component is
preserved and reported.
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import stat
import tarfile
import uuid
from dataclasses import dataclass

from fabriek.plugin import BackendConfigurationError, BackendExecutionError

from ..errors import LeaseLostError
from . import safefs
from .archive import STAGING_PREFIX, canonical_member
from .baseline import Baseline
from .deletion import (SKIP_REASON, MirrorReport, PathNote, delete_absent)
from .policy import WorkspacePolicy, state_dir_prefix
from .transfer import ExportArchive

_LOG = logging.getLogger(__name__)
_READ_CHUNK = 65536
_MISSING = object()


@dataclass(frozen=True)
class ExportPlan:
    workspace: str
    write_paths: tuple[str, ...]
    exclude_paths: tuple[str, ...]
    staging_dir: str
    state_prefix: str | None = None
    state_dir: str = ""


@dataclass(frozen=True)
class _Staged:
    rel: str
    mode: int
    size: int
    sha256: str


class _Closer:
    def __init__(self) -> None:
        self._fds: list[int] = []

    def track(self, descriptor: int) -> int:
        self._fds.append(descriptor)
        return descriptor

    def release(self, descriptor: int | None) -> None:
        if descriptor is None:
            return
        try:
            self._fds.remove(descriptor)
        except ValueError:
            pass
        try:
            os.close(descriptor)
        except OSError:
            pass

    def close_all(self) -> None:
        while self._fds:
            self.release(self._fds[-1])


class ExportMirror:
    def plan(self, workspace: str, policy: WorkspacePolicy,
             staging_dir: str | None = None,
             state_dir: str | None = None) -> ExportPlan:
        root = os.path.realpath(workspace)
        if staging_dir is None:
            staging = os.path.join(
                root, f"{STAGING_PREFIX}{uuid.uuid4().hex}")
            os.mkdir(staging, 0o700)
        else:
            staging = self._validate_staging(root, staging_dir)
        return ExportPlan(workspace=root, write_paths=policy.write_paths,
                          exclude_paths=policy.exclude_paths,
                          staging_dir=staging,
                          state_prefix=state_dir_prefix(
                              root, policy.state_dir),
                          state_dir=state_dir if state_dir is not None
                          else policy.state_dir)

    def apply(self, archive: ExportArchive, plan: ExportPlan,
              policy: WorkspacePolicy, baseline: Baseline,
              fence) -> MirrorReport:
        if archive.valid is not True:
            raise BackendExecutionError(
                "refusing to apply an export archive that failed validation")
        closer = _Closer()
        try:
            root_fd = closer.track(safefs.open_root(plan.workspace))
            staging_fd = closer.track(safefs.open_root(plan.staging_dir))
            if (os.fstat(staging_fd).st_dev
                    != os.fstat(root_fd).st_dev):
                raise BackendConfigurationError(
                    "the export staging directory is on a different "
                    "filesystem than the workspace")
            state_prefix = plan.state_prefix
            if state_prefix is None:
                state_prefix = state_dir_prefix(plan.workspace,
                                                policy.state_dir)
            staged = self._stage(archive, staging_fd, plan, policy,
                                 state_prefix, closer)
            self._preflight(staged, root_fd, closer)
            fence()
            written = self._write(staged, root_fd, staging_fd, closer)
            present = frozenset(member.path for member in archive.members)
            notes: list[PathNote] = []
            try:
                deleted = delete_absent(
                    workspace_real=plan.workspace,
                    state_dir=plan.state_dir, policy=policy,
                    baseline=baseline, present=present, fence=fence,
                    notes=notes)
            except LeaseLostError as exc:
                partial = getattr(exc, "partial", None)
                if partial is None:
                    exc.partial = _report(written, 0, notes, complete=False)
                else:
                    combined = list(partial.preserved) + list(partial.skipped)
                    exc.partial = _report(written, partial.deleted, combined,
                                          complete=False)
                raise
            return _report(written, deleted, notes, complete=True)
        finally:
            closer.close_all()
            self.cleanup_staging(plan)

    def cleanup_staging(self, plan: ExportPlan) -> None:
        try:
            shutil.rmtree(plan.staging_dir)
        except FileNotFoundError:
            pass
        except OSError as exc:  # pragma: no cover - cleanup is best effort
            _LOG.warning("could not remove export staging directory %s: %s",
                         plan.staging_dir, exc)

    def _validate_staging(self, root: str, staging_dir: str) -> str:
        candidate = os.path.abspath(staging_dir)
        if os.path.islink(candidate):
            raise BackendConfigurationError(
                "the export staging directory must not be a symlink")
        real = os.path.realpath(candidate)
        if real == root or os.path.commonpath([root, real]) != root:
            raise BackendConfigurationError(
                "the export staging directory must be inside the workspace "
                "root")
        if os.path.exists(real):
            if not os.path.isdir(real):
                raise BackendConfigurationError(
                    "the export staging path is not a directory")
            if os.listdir(real):
                raise BackendConfigurationError(
                    "the supplied export staging directory is not empty")
        else:
            os.mkdir(real, 0o700)
            os.chmod(real, 0o700)
        return real

    def _stage(self, archive: ExportArchive, staging_fd: int,
               plan: ExportPlan, policy: WorkspacePolicy,
               state_prefix: str | None, closer: _Closer) -> list[_Staged]:
        targets: dict[str, object] = {}
        for member in archive.members:
            rel = self._canonical(member.path)
            if not rel:
                continue
            if self._skip_write(rel, policy, state_prefix):
                continue
            if member.kind != "file":
                continue
            targets[rel] = member
        staged: list[_Staged] = []
        staged_names: set[str] = set()
        try:
            archive.stream.seek(0)
        except (AttributeError, OSError):
            pass
        try:
            with tarfile.open(fileobj=archive.stream, mode="r:*") as tar:
                for member in tar.getmembers():
                    if not member.isfile():
                        continue
                    rel = self._canonical(member.name)
                    if rel not in targets:
                        continue
                    if rel in staged_names:
                        raise BackendExecutionError(
                            "the export archive repeats the path "
                            f"{rel!r}")
                    if (not _contained(plan.workspace, rel)
                            or not _contained(plan.staging_dir, rel)):
                        raise BackendExecutionError(
                            f"the export member {rel!r} escapes the workspace")
                    source = tar.extractfile(member)
                    if source is None:
                        raise BackendExecutionError(
                            f"the export member {rel!r} has no readable data")
                    data = source.read()
                    safe_mode = targets[rel].mode & 0o777
                    self._stage_file(staging_fd, rel, data, safe_mode,
                                     closer)
                    staged_names.add(rel)
                    staged.append(_Staged(
                        rel=rel, mode=safe_mode, size=len(data),
                        sha256=hashlib.sha256(data).hexdigest()))
        except (tarfile.TarError, OSError) as exc:
            raise BackendExecutionError(
                f"could not stage the export archive: {exc}") from exc
        missing = set(targets) - staged_names
        if missing:
            raise BackendExecutionError(
                "the export archive is missing staged data for: "
                + ", ".join(sorted(missing)))
        return staged

    def _stage_file(self, staging_fd: int, rel: str, data: bytes,
                    safe_mode: int, closer: _Closer) -> None:
        parts = rel.split("/")
        parent = _open_chain(staging_fd, parts[:-1], create=True,
                             closer=closer)
        base = parent if parent is not None else staging_fd
        try:
            descriptor = safefs.create_file_at(base, parts[-1])
        except FileExistsError as exc:
            raise BackendExecutionError(
                f"the export archive repeats the path {rel!r}") from exc
        except OSError as exc:
            raise BackendExecutionError(
                f"could not stage the export member {rel!r}: {exc}") from exc
        try:
            view = memoryview(data)
            while view:
                written = os.write(descriptor, view)
                view = view[written:]
            os.fchmod(descriptor, safe_mode)
        except OSError as exc:
            raise BackendExecutionError(
                f"could not write the staged export member {rel!r}: {exc}"
            ) from exc
        finally:
            os.close(descriptor)
            if parent is not None:
                closer.release(parent)

    def _preflight(self, staged: list[_Staged], root_fd: int,
                   closer: _Closer) -> None:
        for item in staged:
            parts = item.rel.split("/")
            try:
                parent = _open_chain(root_fd, parts[:-1], create=False,
                                     closer=closer)
            except OSError as exc:
                raise BackendExecutionError(
                    f"the export target {item.rel!r} has a non-directory or "
                    f"symlinked ancestor: {exc}") from exc
            if parent is _MISSING:
                continue
            base = parent if parent is not None else root_fd
            try:
                info = safefs.stat_at(base, parts[-1])
            except FileNotFoundError:
                continue
            except OSError as exc:
                raise BackendExecutionError(
                    f"could not inspect the export target {item.rel!r}: {exc}"
                ) from exc
            finally:
                if parent is not None:
                    closer.release(parent)
            if stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode):
                continue
            raise BackendExecutionError(
                f"the export target {item.rel!r} is not a replaceable file")

    def _write(self, staged: list[_Staged], root_fd: int,
               staging_fd: int, closer: _Closer) -> int:
        written = 0
        for item in sorted(staged, key=lambda entry: entry.rel):
            parts = item.rel.split("/")
            leaf = parts[-1]
            try:
                parent = _open_chain(root_fd, parts[:-1], create=True,
                                     closer=closer)
            except OSError as exc:
                raise BackendExecutionError(
                    f"could not open the export target directory for "
                    f"{item.rel!r}: {exc}") from exc
            base = parent if parent is not None else root_fd
            try:
                if self._same(staging_fd, item, base, leaf):
                    continue
                try:
                    info = safefs.stat_at(base, leaf)
                except FileNotFoundError:
                    info = None
                except OSError as exc:
                    raise BackendExecutionError(
                        f"could not inspect the export target {item.rel!r}: "
                        f"{exc}") from exc
                if info is not None and not (
                        stat.S_ISREG(info.st_mode)
                        or stat.S_ISLNK(info.st_mode)):
                    raise BackendExecutionError(
                        f"the export target {item.rel!r} is not a "
                        "replaceable file")
                source_parent = _open_chain(
                    staging_fd, parts[:-1], create=False, closer=closer)
                if source_parent is _MISSING:
                    raise BackendExecutionError(
                        f"the staged export member {item.rel!r} is missing")
                source_base = (source_parent if source_parent is not None
                               else staging_fd)
                try:
                    safefs.replace_at(source_base, leaf, base, leaf)
                except OSError as exc:
                    raise BackendExecutionError(
                        f"could not replace the export target {item.rel!r}: "
                        f"{exc}") from exc
                finally:
                    if source_parent is not None and source_parent is not _MISSING:
                        closer.release(source_parent)
                written += 1
            finally:
                if parent is not None:
                    closer.release(parent)
        return written

    @staticmethod
    def _same(staging_fd: int, item: _Staged, target_fd: int,
              leaf: str) -> bool:
        try:
            info = safefs.stat_at(target_fd, leaf)
        except OSError:
            return False
        if not stat.S_ISREG(info.st_mode):
            return False
        if stat.S_IMODE(info.st_mode) != item.mode:
            return False
        if info.st_size != item.size:
            return False
        try:
            descriptor = safefs.open_file_at(target_fd, leaf)
        except OSError:
            return False
        try:
            return _digest_fd(descriptor) == item.sha256
        except OSError:
            return False
        finally:
            os.close(descriptor)

    @staticmethod
    def _canonical(name: str) -> str:
        try:
            return canonical_member(name)
        except BackendConfigurationError as exc:
            raise BackendExecutionError(str(exc)) from exc

    @staticmethod
    def _skip_write(rel: str, policy: WorkspacePolicy,
                    state_prefix: str | None) -> bool:
        parts = rel.split("/")
        if any(part == ".git" for part in parts):
            return True
        if parts and parts[0].startswith(STAGING_PREFIX):
            return True
        if state_prefix and (rel == state_prefix
                             or rel.startswith(state_prefix + "/")):
            return True
        if not policy.is_export_path(rel):
            return True
        return policy.is_excluded(rel)


def _open_chain(base_fd: int, parts: list[str], *, create: bool,
                closer: _Closer):
    current = base_fd
    owned = False
    for part in parts:
        try:
            nxt = safefs.open_dir_at(current, part)
        except FileNotFoundError:
            if not create:
                if owned:
                    closer.release(current)
                return _MISSING
            try:
                safefs.mkdir_at(current, part)
            except FileExistsError:
                pass
            nxt = safefs.open_dir_at(current, part)
        except OSError:
            if owned:
                closer.release(current)
            raise
        closer.track(nxt)
        if owned:
            closer.release(current)
        current = nxt
        owned = True
    return current if owned else None


def _contained(root: str, rel: str) -> bool:
    resolved = os.path.abspath(os.path.join(root, rel))
    root_abs = os.path.abspath(root)
    return os.path.commonpath([root_abs, resolved]) == root_abs


def _digest_fd(descriptor: int) -> str:
    digest = hashlib.sha256()
    while True:
        chunk = os.read(descriptor, _READ_CHUNK)
        if not chunk:
            break
        digest.update(chunk)
    return digest.hexdigest()


def _report(wrote: int, deleted: int, notes: list[PathNote], *,
            complete: bool) -> MirrorReport:
    preserved = tuple(note for note in notes if note.reason != SKIP_REASON)
    skipped = tuple(note for note in notes if note.reason == SKIP_REASON)
    detail = (f"wrote={wrote} deleted={deleted} "
              f"preserved={len(preserved)} skipped={len(skipped)}")
    return MirrorReport(
        exported=wrote > 0 or deleted > 0, wrote=wrote, deleted=deleted,
        preserved=preserved, skipped=skipped, complete=complete,
        detail=detail)

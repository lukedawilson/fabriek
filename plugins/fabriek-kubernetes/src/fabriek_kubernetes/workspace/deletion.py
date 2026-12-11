"""Delete seeded local paths that the validated remote inventory no longer has.

A path is a candidate only when the remote archive is valid, the baseline is
complete and matches the claim, the path is absent from the remote inventory,
it is inside a declared writable root, it has no ``.git`` component, it is
outside the plugin state directory, and the local object is unchanged since
seeding. Deletion never recurses, never follows a symlink, and never removes a
new file, an edit, a directory, a FIFO, a socket, or a device.
"""

from __future__ import annotations

import hashlib
import os
import stat
from collections.abc import Callable
from dataclasses import dataclass

from ..errors import LeaseLostError
from . import safefs
from .baseline import Baseline, BaselineEntry
from .policy import WorkspacePolicy

_READ_CHUNK = 65536
_DELETION_CHUNK = 64
SKIP_REASON = "not deletable"
_MISSING = object()
_NOT_DIR = object()


@dataclass(frozen=True)
class PathNote:
    """Why one baseline path was preserved or skipped."""

    path: str
    reason: str


@dataclass(frozen=True)
class MirrorReport:
    """The result of one export mirror pass."""

    exported: bool
    wrote: int
    deleted: int
    preserved: tuple[PathNote, ...]
    skipped: tuple[PathNote, ...]
    complete: bool
    detail: str


def delete_absent(*, workspace_real: str, state_dir: str,
                  policy: WorkspacePolicy, baseline: Baseline,
                  present: frozenset[str],
                  fence: Callable[[], None],
                  notes: list[PathNote]) -> int:
    """Delete every eligible seeded path absent from ``present``.

    Returns the number of unlinked objects. Appends one :class:`PathNote` per
    preserved or skipped path. The pass fences before each chunk of at most
    ``_DELETION_CHUNK`` candidates and once after the last delete; a fence
    failure propagates unchanged.
    """
    candidates = [
        entry for entry in baseline.entries
        if entry.kind in ("file", "symlink") and entry.path not in present]
    root_fd = safefs.open_root(workspace_real)
    state_real = os.path.realpath(state_dir) if state_dir else ""
    deleted = 0
    try:
        chunk: list[BaselineEntry] = []
        for entry in candidates:
            if not _deletable(entry.path, workspace_real, state_real, policy):
                notes.append(PathNote(entry.path, SKIP_REASON))
                continue
            chunk.append(entry)
            if len(chunk) >= _DELETION_CHUNK:
                fence()
                deleted += _process(chunk, root_fd, workspace_real,
                                    state_real, notes)
                chunk = []
        if chunk:
            fence()
            deleted += _process(chunk, root_fd, workspace_real, state_real,
                                notes)
        fence()
    except LeaseLostError as exc:
        exc.partial = _partial_report(deleted, notes)
        raise
    finally:
        os.close(root_fd)
    return deleted


def _partial_report(deleted: int, notes: list[PathNote]) -> "MirrorReport":
    preserved = tuple(note for note in notes if note.reason != SKIP_REASON)
    skipped = tuple(note for note in notes if note.reason == SKIP_REASON)
    detail = (f"wrote=0 deleted={deleted} "
              f"preserved={len(preserved)} skipped={len(skipped)}")
    return MirrorReport(exported=deleted > 0, wrote=0, deleted=deleted,
                        preserved=preserved, skipped=skipped,
                        complete=False, detail=detail)


def _process(entries: list[BaselineEntry], root_fd: int, workspace_real: str,
             state_real: str, notes: list[PathNote]) -> int:
    deleted = 0
    for entry in entries:
        if _delete_one(entry, root_fd, workspace_real, state_real, notes):
            deleted += 1
    return deleted


def _delete_one(entry: BaselineEntry, root_fd: int, workspace_real: str,
                state_real: str, notes: list[PathNote]) -> bool:
    parts = entry.path.split("/")
    parent = _open_parent(root_fd, parts[:-1])
    if parent is _MISSING:
        return False
    if parent is _NOT_DIR:
        notes.append(PathNote(entry.path, SKIP_REASON))
        return False
    base = parent if parent is not None else root_fd
    try:
        try:
            info = safefs.stat_at(base, parts[-1])
        except FileNotFoundError:
            return False
        except OSError:
            notes.append(PathNote(entry.path, "unreadable"))
            return False
        if entry.kind == "file":
            reason = _file_reason(base, parts[-1], info, entry)
            if reason is not None:
                notes.append(PathNote(entry.path, reason))
                return False
        else:
            reason = _symlink_reason(base, parts[-1], info, entry)
            if reason is not None:
                notes.append(PathNote(entry.path, reason))
                return False
        if not _inside_state(entry.path, workspace_real, state_real):
            notes.append(PathNote(entry.path, SKIP_REASON))
            return False
        if entry.kind == "symlink":
            try:
                target = safefs.readlink_at(base, parts[-1])
            except OSError:
                notes.append(PathNote(entry.path, "unreadable"))
                return False
            if target != entry.link_target:
                notes.append(PathNote(entry.path, "retargeted"))
                return False
        try:
            final = safefs.stat_at(base, parts[-1])
        except OSError:
            notes.append(PathNote(entry.path, "unreadable"))
            return False
        if entry.kind == "file" and not stat.S_ISREG(final.st_mode):
            notes.append(PathNote(entry.path, "kind changed"))
            return False
        if entry.kind == "symlink" and not stat.S_ISLNK(final.st_mode):
            notes.append(PathNote(entry.path, "kind changed"))
            return False
        if not _same_identity(info, final):
            notes.append(PathNote(entry.path, "modified"))
            return False
        try:
            safefs.unlink_at(base, parts[-1])
        except FileNotFoundError:
            return False
        except OSError:
            notes.append(PathNote(entry.path, "unreadable"))
            return False
        return True
    finally:
        if parent is not None:
            os.close(parent)


def _file_reason(base: int, name: str, info: os.stat_result,
                 entry: BaselineEntry) -> str | None:
    if not stat.S_ISREG(info.st_mode):
        if stat.S_ISLNK(info.st_mode):
            return "kind changed"
        return "not a regular file"
    if stat.S_IMODE(info.st_mode) & 0o777 != entry.mode & 0o777:
        return "mode"
    if info.st_size != entry.size:
        return "modified"
    try:
        descriptor = safefs.open_file_at(base, name)
    except OSError:
        return "unreadable"
    try:
        digest = _digest(descriptor)
    except OSError:
        return "unreadable"
    finally:
        os.close(descriptor)
    if digest != entry.sha256:
        return "modified"
    return None


def _symlink_reason(base: int, name: str, info: os.stat_result,
                    entry: BaselineEntry) -> str | None:
    if not stat.S_ISLNK(info.st_mode):
        return "kind changed"
    try:
        target = safefs.readlink_at(base, name)
    except OSError:
        return "unreadable"
    if target != entry.link_target:
        return "retargeted"
    return None


def _same_identity(initial: os.stat_result,
                   final: os.stat_result) -> bool:
    """The object about to be unlinked is still the validated object."""
    if (initial.st_dev, initial.st_ino) != (final.st_dev, final.st_ino):
        return False
    if (stat.S_IMODE(initial.st_mode) != stat.S_IMODE(final.st_mode)
            or initial.st_size != final.st_size
            or initial.st_mtime_ns != final.st_mtime_ns
            or initial.st_ctime_ns != final.st_ctime_ns):
        return False
    return True


def _deletable(path: str, workspace_real: str, state_real: str,
               policy: WorkspacePolicy) -> bool:
    parts = path.split("/")
    if any(part == ".git" for part in parts):
        return False
    if not policy.is_export_path(path):
        return False
    if policy.is_excluded(path):
        return False
    return _inside_state(path, workspace_real, state_real)


def _inside_state(path: str, workspace_real: str, state_real: str) -> bool:
    if not state_real:
        return True
    try:
        if os.path.commonpath(
                [workspace_real, state_real]) != workspace_real:
            return True
    except ValueError:
        return True
    candidate = os.path.realpath(
        os.path.join(workspace_real, *path.split("/")))
    try:
        return os.path.commonpath([state_real, candidate]) != state_real
    except ValueError:
        return True


def _open_parent(root_fd: int, parts: list[str]) -> int | None:
    current = root_fd
    owned = False
    for part in parts:
        try:
            nxt = safefs.open_dir_at(current, part)
        except FileNotFoundError:
            if owned:
                os.close(current)
            return _MISSING
        except OSError:
            if owned:
                os.close(current)
            return _NOT_DIR
        if owned:
            os.close(current)
        current = nxt
        owned = True
    return current if owned else None


def _digest(descriptor: int) -> str:
    digest = hashlib.sha256()
    while True:
        chunk = os.read(descriptor, _READ_CHUNK)
        if not chunk:
            break
        digest.update(chunk)
    return digest.hexdigest()

"""POSIX directory-fd helpers for the no-follow export write path.

Every helper opens a path relative to an already-open directory descriptor
with ``O_NOFOLLOW`` so a symlinked component can never redirect a read or a
write outside the workspace. The helpers raise ``OSError`` unchanged; callers
translate into the public backend error taxonomy.
"""

from __future__ import annotations

import os

_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW
_CREATE_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW


def open_root(path: str) -> int:
    """Open a real directory as the base for relative descriptor operations."""
    return os.open(path, _DIR_FLAGS)


def open_dir_at(dir_fd: int, name: str) -> int:
    """Open a child directory without following a symlink."""
    return os.open(name, _DIR_FLAGS, dir_fd=dir_fd)


def stat_at(dir_fd: int, name: str) -> os.stat_result:
    """``lstat`` a child name relative to ``dir_fd``."""
    return os.stat(name, dir_fd=dir_fd, follow_symlinks=False)


def open_file_at(dir_fd: int, name: str) -> int:
    """Open a regular file for reading without following a symlink."""
    return os.open(name, _FILE_FLAGS, dir_fd=dir_fd)


def create_file_at(dir_fd: int, name: str, mode: int = 0o600) -> int:
    """Create a new regular file, never reusing an existing name."""
    return os.open(name, _CREATE_FLAGS, mode, dir_fd=dir_fd)


def mkdir_at(dir_fd: int, name: str, mode: int = 0o755) -> None:
    """Create a child directory relative to ``dir_fd``."""
    os.mkdir(name, mode, dir_fd=dir_fd)


def replace_at(src_dir_fd: int, src_name: str, dst_dir_fd: int,
               dst_name: str) -> None:
    """Atomically rename a name inside one directory to another directory."""
    os.replace(src_name, dst_name, src_dir_fd=src_dir_fd,
               dst_dir_fd=dst_dir_fd)


def readlink_at(dir_fd: int, name: str) -> str:
    """Read a child symlink's target without resolving it."""
    return os.readlink(name, dir_fd=dir_fd)


def unlink_at(dir_fd: int, name: str) -> None:
    """Unlink a child name relative to ``dir_fd`` without following it."""
    os.unlink(name, dir_fd=dir_fd)

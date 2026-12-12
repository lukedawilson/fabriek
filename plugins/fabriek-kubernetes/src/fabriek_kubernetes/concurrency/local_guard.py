"""Same-machine advisory lock keyed by the canonical workspace path.

This prevents two local processes from mutating one checkout. It is not the
cross-machine run authority; the Kubernetes Lease is. The lock lives in
``FABRIEK_LOCK_DIR`` when set, otherwise ``~/.cache/fabriek/locks``, and is
independent of the run state directory so two state directories still
serialise one checkout. No PID is written: a stale lock file is harmless
because the lock itself is ``fcntl.flock`` on the open descriptor.
"""

from __future__ import annotations

import fcntl
import hashlib
import os
from pathlib import Path

from fabriek.plugin import BackendExecutionError

_DEFAULT_DIR = ("~", ".cache", "fabriek", "locks")


def lock_dir() -> Path:
    override = os.environ.get("FABRIEK_LOCK_DIR")
    if override:
        return Path(os.path.expanduser(override))
    return Path(os.path.expanduser(os.path.join(*_DEFAULT_DIR)))


class LocalWorkspaceGuard:
    def __init__(self, state_dir: str, workspace: str) -> None:
        self._workspace = os.path.realpath(workspace)
        digest = hashlib.sha256(
            self._workspace.encode("utf-8")).hexdigest()[:16]
        self._path = lock_dir() / f"{digest}.lock"
        self._handle = None

    @property
    def held(self) -> bool:
        return self._handle is not None

    def acquire(self) -> None:
        if self._handle is not None:
            return
        self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor = os.open(self._path, os.O_CREAT | os.O_RDWR, 0o600)
        handle = os.fdopen(descriptor, "r+")
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            handle.close()
            raise BackendExecutionError(
                f"another local process holds the workspace guard for "
                f"{self._workspace!r}") from exc
        self._handle = handle

    def release(self) -> None:
        handle = self._handle
        if handle is None:
            return
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()
            self._handle = None

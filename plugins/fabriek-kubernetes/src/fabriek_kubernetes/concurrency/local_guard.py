"""Same-machine advisory lock keyed by the local workspace path.

This prevents two local processes from mutating one checkout. It is not the
cross-machine run authority; the Kubernetes Lease is.
"""

from __future__ import annotations

import fcntl
import hashlib
import os
from pathlib import Path

from fabriek.plugin import BackendExecutionError


class LocalWorkspaceGuard:
    def __init__(self, state_dir: str, workspace: str) -> None:
        self._workspace = os.path.abspath(workspace)
        digest = hashlib.sha256(
            self._workspace.encode("utf-8")).hexdigest()[:16]
        self._path = Path(state_dir) / "fabriek-kubernetes" / "locks" / (
            f"{digest}.lock")
        self._handle = None

    @property
    def held(self) -> bool:
        return self._handle is not None

    def acquire(self) -> None:
        if self._handle is not None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self._path, "a+")
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            handle.close()
            raise BackendExecutionError(
                f"another local process holds the workspace guard for "
                f"{self._workspace!r}") from exc
        handle.seek(0)
        handle.truncate()
        handle.write(str(os.getpid()))
        handle.flush()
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

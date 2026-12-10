"""Same-machine local workspace guard."""

from __future__ import annotations

import pytest

from fabriek.plugin import BackendExecutionError
from fabriek_kubernetes.concurrency.local_guard import LocalWorkspaceGuard


def test_guard_is_exclusive_and_released(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    first = LocalWorkspaceGuard(str(tmp_path), str(workspace))
    second = LocalWorkspaceGuard(str(tmp_path), str(workspace))
    first.acquire()
    with pytest.raises(BackendExecutionError):
        second.acquire()
    first.release()
    second.acquire()
    second.release()


def test_guard_is_keyed_by_workspace_path(tmp_path):
    left = tmp_path / "left"
    right = tmp_path / "right"
    left.mkdir()
    right.mkdir()
    a = LocalWorkspaceGuard(str(tmp_path), str(left))
    b = LocalWorkspaceGuard(str(tmp_path), str(right))
    a.acquire()
    b.acquire()
    a.release()
    b.release()

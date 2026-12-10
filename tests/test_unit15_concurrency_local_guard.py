"""Same-machine local workspace guard."""

from __future__ import annotations

import pytest

from fabriek.plugin import BackendExecutionError
from fabriek_kubernetes.concurrency.local_guard import LocalWorkspaceGuard


@pytest.fixture(autouse=True)
def _lock_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("FABRIEK_LOCK_DIR", str(tmp_path / "locks"))
    yield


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


def test_guard_keys_on_the_realpath(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    a = LocalWorkspaceGuard(str(tmp_path), str(real))
    b = LocalWorkspaceGuard(str(tmp_path), str(link))
    a.acquire()
    with pytest.raises(BackendExecutionError):
        b.acquire()
    a.release()
    b.acquire()
    b.release()


def test_guard_uses_fabriek_lock_dir(tmp_path, monkeypatch):
    lockdir = tmp_path / "custom-locks"
    monkeypatch.setenv("FABRIEK_LOCK_DIR", str(lockdir))
    workspace = tmp_path / "ws"
    workspace.mkdir()
    guard = LocalWorkspaceGuard(str(tmp_path), str(workspace))
    guard.acquire()
    assert list(lockdir.glob("*.lock")), "the lock lives in FABRIEK_LOCK_DIR"
    guard.release()

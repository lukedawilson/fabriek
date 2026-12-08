"""Unit-15 adversarial: cross-process scope-lock ownership."""

from __future__ import annotations

import os
import signal
import sys
import time
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings

sys.path.insert(0, str(Path(__file__).resolve().parent / "support"))

from fabriek.plugin import BackendExecutionError  # noqa: E402
from fabriek_kubernetes.recovery import RecoveryLedger  # noqa: E402
from unit15_adversarial import (  # noqa: E402
    EXAMPLES,
    LOCK_ROUNDS,
    spawn_barrier_child,
    spawn_holder_child,
    wait_for_file,
)


def _lock_file(state_dir: Path, scope: str) -> Path:
    return state_dir / "fabriek-kubernetes" / "ledger" / f"{scope}.lock"


def _wait_result(path: Path) -> str:
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        if path.is_file():
            value = path.read_text()
            if value in ("winner", "loser"):
                return value
        time.sleep(0.01)
    raise AssertionError(f"{path.name} did not settle within 15s")


def _barrier(tmp_path: Path, round_index: int) -> None:
    state_dir = tmp_path / f"state-{round_index}"
    state_dir.mkdir(parents=True, exist_ok=True)
    lock = _lock_file(state_dir, "scope")
    lock.parent.mkdir(parents=True, exist_ok=True)
    if round_index % 2:
        lock.write_text(f"leftover-{os.getpid()}")
    release = state_dir / "release"
    first = state_dir / "first.result"
    second = state_dir / "second.result"
    processes = [
        spawn_barrier_child(state_dir, "scope", first, release),
        spawn_barrier_child(state_dir, "scope", second, release),
    ]
    try:
        results = [_wait_result(first), _wait_result(second)]
        assert sorted(results) == ["loser", "winner"]
    finally:
        release.write_text("go")
        for process in processes:
            try:
                process.wait(timeout=10)
            except Exception:
                process.kill()


def test_stale_lock_barrier_has_exactly_one_winner(tmp_path):
    for round_index in range(LOCK_ROUNDS):
        _barrier(tmp_path, round_index)


def test_fresh_contenders_have_exactly_one_winner(tmp_path):
    for round_index in range(LOCK_ROUNDS, LOCK_ROUNDS * 2):
        _barrier(tmp_path, round_index)


def test_killed_holder_is_reacquired_after_exit(tmp_path):
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    marker = state_dir / "holder.pid"
    process = spawn_holder_child(state_dir, "scope", marker)
    try:
        wait_for_file(marker, timeout=15, process=process)
        os.kill(process.pid, signal.SIGKILL)
        process.wait(timeout=10)
    finally:
        if process.poll() is None:
            process.kill()
    ledger = RecoveryLedger(str(state_dir))
    deadline = time.monotonic() + 5.0
    while True:
        try:
            ledger.acquire_scope("scope")
            break
        except BackendExecutionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.02)
    ledger.release_scope("scope")


@settings(max_examples=EXAMPLES, deadline=None,
          suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(contents=__import__("hypothesis").strategies.binary(max_size=32))
def test_lock_file_contents_never_grant_ownership(contents, tmp_path):
    lock = _lock_file(tmp_path, "scope")
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_bytes(contents)
    ledger = RecoveryLedger(str(tmp_path))
    ledger.acquire_scope("scope")
    ledger.release_scope("scope")
    assert lock.is_file()

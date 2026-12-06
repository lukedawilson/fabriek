"""Test-only host-process backend (unit-7).

Implements the same async core contract as the production container backend
using host processes and temporary directories, so the seam is proved without a
container engine. It lives under ``tests/support`` and is never exported from
``fabriek`` or selectable by users.

All waits are bounded: a command with no explicit timeout is killed after
``DEFAULT_TIMEOUT`` seconds and reported as timed out.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from collections.abc import Mapping

from fabriek.core.backend import (
    BackendCapabilities,
    BackendError,
    BackendOpenRequest,
    BackendResult,
    BackendSession,
    ExecutionRequest,
    ExportReport,
    ExportRequest,
    PrepareRequest,
    PreparedWorkspace,
)

DEFAULT_TIMEOUT = 10.0
# A timed-out command gets SIGTERM, then SIGKILL if it has not exited within
# this grace. The final communicate is bounded too: a child that escaped the
# process group must never hang the test process.
TERMINATE_GRACE_SECONDS = 1.0
REAP_TIMEOUT_SECONDS = 5.0


def _signal_process_group(process: subprocess.Popen, sig: int) -> None:
    try:
        os.killpg(os.getpgid(process.pid), sig)
    except (ProcessLookupError, PermissionError):
        try:
            process.send_signal(sig)
        except OSError:
            pass


def _terminate_process(process: subprocess.Popen) -> None:
    """Terminate the shell and its children, not only the shell process."""
    _signal_process_group(process, signal.SIGTERM)


def _kill_process(process: subprocess.Popen) -> None:
    _signal_process_group(process, signal.SIGKILL)


def _wait_bounded(process: subprocess.Popen, timeout: float) -> bool:
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        return False
    return True


def _stop_process(process: subprocess.Popen) -> None:
    """SIGTERM the process group, then SIGKILL it when the grace expires."""
    _terminate_process(process)
    if _wait_bounded(process, TERMINATE_GRACE_SECONDS):
        return
    _kill_process(process)
    _wait_bounded(process, REAP_TIMEOUT_SECONDS)


class HostProcessBackendSession:
    backend_name = "host"
    backend_capabilities = BackendCapabilities(export=True)

    def __init__(self, open_request: BackendOpenRequest) -> None:
        self._open_request = open_request
        self._root: str | None = None
        self._closed = False
        self._cancelled = False
        self._process: subprocess.Popen | None = None
        self._process_lock = threading.Lock()

    @property
    def root(self) -> str:
        if self._root is None:
            raise BackendError("host session is not prepared")
        return self._root

    async def prepare(self, request: PrepareRequest) -> PreparedWorkspace:
        self._root = tempfile.mkdtemp(prefix="fabriek-host-")
        return PreparedWorkspace(root=self.root)

    async def provision(self, command: str, env: Mapping[str, str]) -> None:
        if not command:
            return
        result = await self._run(command, env, DEFAULT_TIMEOUT)
        if result.exit_code != 0:
            raise BackendError(
                f"host provision failed (exit {result.exit_code}): "
                f"{result.stderr.strip()}")

    async def execute(self, request: ExecutionRequest) -> BackendResult:
        timeout = DEFAULT_TIMEOUT if request.timeout is None else request.timeout
        return await self._run(request.command, request.env, timeout)

    async def _run(self, command: str, env: Mapping[str, str],
                   timeout: float) -> BackendResult:
        cwd = self.root
        child_env = dict(os.environ)
        child_env.update(env)
        start = time.monotonic()
        process = subprocess.Popen(
            command, cwd=cwd, env=child_env, shell=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            start_new_session=True)
        with self._process_lock:
            self._process = process
        try:
            try:
                stdout, stderr = await asyncio.to_thread(
                    process.communicate, timeout=timeout)
                return BackendResult(
                    exit_code=process.returncode,
                    stdout=stdout,
                    stderr=stderr,
                    duration_seconds=time.monotonic() - start,
                    timed_out=False,
                    wrote_workspace=True,
                    backend_name=self.backend_name)
            except subprocess.TimeoutExpired:
                await asyncio.to_thread(_stop_process, process)
                try:
                    stdout, stderr = await asyncio.to_thread(
                        process.communicate, timeout=REAP_TIMEOUT_SECONDS)
                except subprocess.TimeoutExpired:
                    stdout, stderr = "", ""
                return BackendResult(
                    exit_code=None,
                    stdout=stdout or "",
                    stderr=stderr or "",
                    duration_seconds=time.monotonic() - start,
                    timed_out=True,
                    backend_name=self.backend_name)
        finally:
            with self._process_lock:
                if self._process is process:
                    self._process = None

    async def export(self, request: ExportRequest) -> ExportReport:
        return ExportReport(exported=True, detail=self.root)

    async def cancel(self, reason: str) -> None:
        self._cancelled = True
        with self._process_lock:
            process = self._process
        if process is not None and process.poll() is None:
            _terminate_process(process)

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._root is not None:
            shutil.rmtree(self._root, ignore_errors=True)
            self._root = None


class HostProcessBackendProvider:
    """Named factory for the test-only host backend."""

    name = "host"
    capabilities = BackendCapabilities(export=True)

    def open(self, request: BackendOpenRequest) -> BackendSession:
        return HostProcessBackendSession(request)

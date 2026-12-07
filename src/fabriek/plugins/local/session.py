"""Bundled local backend session: trusted host-process execution.

The plugin runs commands on the host with no sandboxing. It streams ordered
log events and owns its cleanup. All waits are bounded: a command with no
explicit timeout is killed after ``DEFAULT_TIMEOUT`` seconds and reported as
timed out.
"""

from __future__ import annotations

import asyncio
import os
import signal
import subprocess
import threading
import time
from collections.abc import AsyncIterator, Mapping

from fabriek.plugin import (
    BackendCapabilities,
    BackendError,
    BackendOpenRequest,
    BackendResult,
    ExecutionRequest,
    ExportReport,
    ExportRequest,
    LogEvent,
    PrepareRequest,
    PreparedWorkspace,
)

DEFAULT_TIMEOUT = 10.0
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


def _wait_bounded(process: subprocess.Popen, timeout: float) -> bool:
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        return False
    return True


def _stop_process(process: subprocess.Popen) -> None:
    _signal_process_group(process, signal.SIGTERM)
    if _wait_bounded(process, TERMINATE_GRACE_SECONDS):
        return
    _signal_process_group(process, signal.SIGKILL)
    _wait_bounded(process, REAP_TIMEOUT_SECONDS)


class LocalBackendSession:
    """One run-scoped session over host processes."""

    backend_name = "local"
    backend_capabilities = BackendCapabilities()

    def __init__(self, open_request: BackendOpenRequest) -> None:
        self._open_request = open_request
        self._root: str | None = None
        self._closed = False
        self._cancelled = False
        self._process: subprocess.Popen | None = None
        self._process_lock = threading.Lock()
        self._events: list[LogEvent] = []
        self._sequence = 0
        self._executions = 0
        self._status = "new"

    @property
    def status(self) -> str:
        return self._status

    @property
    def root(self) -> str:
        if self._root is None:
            raise BackendError("local session is not prepared")
        return self._root

    def _emit(self, message: str, *, level: str = "info",
              step: str | None = None) -> None:
        self._sequence += 1
        self._events.append(LogEvent(
            sequence=self._sequence,
            message=message,
            timestamp=f"{time.time():.6f}",
            level=level,
            step=step,
        ))

    async def logs(self) -> AsyncIterator[LogEvent]:
        for event in list(self._events):
            yield event

    async def prepare(self, request: PrepareRequest) -> PreparedWorkspace:
        # Trusted local execution runs in the run workspace itself, so command
        # output and produces artifacts land where the operator expects. There
        # is no export copy and no sync-back: the workspace IS the working
        # tree, and close must never delete it.
        workspace = request.workspace or self._open_request.workspace
        if not workspace:
            raise BackendError(
                "local backend prepare requires a workspace directory")
        path = os.path.abspath(os.fspath(workspace))
        if not os.path.isdir(path):
            raise BackendError(
                f"local backend workspace {path!r} does not exist")
        self._root = path
        self._status = "prepared"
        self._emit(f"prepared {self._root}")
        return PreparedWorkspace(root=self._root)

    async def provision(self, command: str, env: Mapping[str, str]) -> None:
        if not command:
            return
        self._emit("provision started")
        result = await self._run(command, env, DEFAULT_TIMEOUT)
        if result.exit_code != 0:
            raise BackendError(
                f"{self.backend_name} provision failed "
                f"(exit {result.exit_code}): {result.stderr.strip()}")
        self._status = "provisioned"
        self._emit("provision finished")

    async def execute(self, request: ExecutionRequest) -> BackendResult:
        self._status = "executing"
        self._emit(f"execute: {request.command}", step=request.step)
        timeout = (DEFAULT_TIMEOUT if request.timeout is None
                   else request.timeout)
        result = await self._run(request.command, request.env, timeout,
                                 step=request.step, cwd=request.cwd)
        self._executions += 1
        self._status = "executed"
        self._emit(
            f"execute finished: exit={result.exit_code!r} "
            f"timed_out={result.timed_out}",
            level="error" if not result.succeeded() else "info",
            step=request.step)
        return result

    def _resolve_cwd(self, cwd: str | None) -> str:
        if not cwd:
            return self.root
        candidate = cwd if os.path.isabs(cwd) else os.path.join(self.root, cwd)
        path = os.path.abspath(candidate)
        if not os.path.isdir(path):
            raise BackendError(f"local backend cwd {path!r} does not exist")
        return path

    async def _run(self, command: str, env: Mapping[str, str],
                   timeout: float, *, step: str | None = None,
                   cwd: str | None = None) -> BackendResult:
        cwd = self._resolve_cwd(cwd)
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
                if stdout:
                    self._emit(stdout.rstrip("\n"), step=step)
                if stderr:
                    self._emit(stderr.rstrip("\n"), level="error", step=step)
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
                self._emit("execution timed out", level="error", step=step)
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
        self._status = "exported"
        self._emit("export finished")
        if self._root is None:
            return ExportReport(exported=False, detail="session not prepared")
        return ExportReport(
            exported=self._executions > 0,
            detail=f"local execution ran in place at {self._root}")

    def _active_process(self) -> subprocess.Popen | None:
        with self._process_lock:
            process = self._process
        if process is None or process.poll() is not None:
            return None
        return process

    async def cancel(self, reason: str) -> None:
        self._cancelled = True
        self._emit(f"cancel requested: {reason}", level="warning")
        process = self._active_process()
        if process is not None:
            await asyncio.to_thread(_stop_process, process)
            self._emit("cancel finished", level="warning")

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._status = "closed"
        self._emit("closed")
        process = self._active_process()
        if process is not None:
            await asyncio.to_thread(_stop_process, process)
        # The workspace is operator-owned; close releases only session state.
        self._root = None

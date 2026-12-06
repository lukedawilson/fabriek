"""Run-scoped container backend session over the peer container backend.

Wraps the synchronous peer sandbox in the async core contract using
``asyncio.to_thread``. The session owns resources for one run and returns
execution facts only; it never changes run state, routing, retries, verdicts,
or view shape.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable, Mapping

from fabriek.core.backend import (
    BackendCapabilities,
    BackendError,
    BackendOpenRequest,
    BackendResult,
    ExecutionRequest,
    ExportReport,
    ExportRequest,
    PrepareRequest,
    PreparedWorkspace,
)

from .runtime import to_backend_result

SandboxFactory = Callable[[BackendOpenRequest], object]


class DockerBackendSession:
    """One run-scoped session over a peer container sandbox."""

    backend_name = 'docker'
    backend_capabilities = BackendCapabilities()

    def __init__(self, open_request: BackendOpenRequest, *,
                 sandbox_factory: SandboxFactory) -> None:
        self._open_request = open_request
        self._factory = sandbox_factory
        self._sandbox: object | None = None
        self._closed = False
        self._cancelled = False
        self._wrote_workspace = False
        self._executions = 0

    @property
    def sandbox(self) -> object:
        if self._sandbox is None:
            self._sandbox = self._factory(self._open_request)
        return self._sandbox

    async def prepare(self, request: PrepareRequest) -> PreparedWorkspace:
        sandbox = self.sandbox
        root = getattr(sandbox, "export_root", None)
        if not root:
            raise BackendError(
                f"prepare failed: the container export for request "
                f"{self._open_request.run_id!r} was not materialised")
        path = os.fspath(root)
        if not os.path.isdir(path) or not os.access(path, os.R_OK):
            raise BackendError(
                f"prepare failed: the container export {path!r} for request "
                f"{self._open_request.run_id!r} is missing or unreadable")
        return PreparedWorkspace(root=path)

    async def provision(self, command: str, env: Mapping[str, str]) -> None:
        sandbox = self.sandbox
        provision = getattr(sandbox, "provision", None)
        if provision is None:
            raise BackendError("container sandbox does not support provisioning")
        await asyncio.to_thread(provision, command, env=dict(env))

    async def execute(self, request: ExecutionRequest) -> BackendResult:
        sandbox = self.sandbox
        run = getattr(sandbox, "run", None)
        if run is None:
            raise BackendError("container sandbox does not support execution")
        prepared = request.payload if request.payload is not None else request
        raw = await asyncio.to_thread(run, prepared)
        result = to_backend_result(raw, self.backend_name)
        self._executions += 1
        if result.wrote_workspace:
            self._wrote_workspace = True
        return result

    async def export(self, request: ExportRequest) -> ExportReport:
        if self._wrote_workspace:
            return ExportReport(
                exported=True,
                detail="workspace changes were synchronised per execution")
        if self._executions == 0:
            detail = "no workspace writes were synchronised (no executions)"
        else:
            detail = ("no workspace writes were synchronised "
                      "(read-only executions)")
        return ExportReport(exported=False, detail=detail)

    async def cancel(self, reason: str) -> None:
        if self._cancelled:
            return
        self._cancelled = True
        sandbox = self._sandbox
        cancel = getattr(sandbox, "cancel", None) if sandbox else None
        if cancel is not None:
            await asyncio.to_thread(cancel, reason)

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        sandbox = self._sandbox
        close = getattr(sandbox, "close", None) if sandbox else None
        if close is not None:
            try:
                await asyncio.to_thread(close)
            except Exception as exc:  # close is best effort, but logged loudly
                print(f"[backend] close failed: {exc!r}", flush=True)

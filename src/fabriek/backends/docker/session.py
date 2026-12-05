"""Run-scoped container backend session.

Wraps the existing synchronous sandbox in the async core contract using
``asyncio.to_thread``. The session owns resources for one run and returns
execution facts only; it never changes run state, routing, retries, verdicts,
or view shape.
"""

from __future__ import annotations

import asyncio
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

from .runtime import default_request_adapter, to_backend_result

SandboxFactory = Callable[[BackendOpenRequest], object]
RequestAdapter = Callable[[ExecutionRequest], object]


class DockerBackendSession:
    """One run-scoped session over a sandbox-like object."""

    backend_name = "docker"
    backend_capabilities = BackendCapabilities()

    def __init__(self, open_request: BackendOpenRequest, *,
                 sandbox_factory: SandboxFactory,
                 request_adapter: RequestAdapter | None = None) -> None:
        self._open_request = open_request
        self._factory = sandbox_factory
        self._adapter = request_adapter or default_request_adapter
        self._sandbox: object | None = None
        self._closed = False
        self._cancelled = False

    @property
    def sandbox(self) -> object:
        if self._sandbox is None:
            self._sandbox = self._factory(self._open_request)
        return self._sandbox

    async def prepare(self, request: PrepareRequest) -> PreparedWorkspace:
        sandbox = self.sandbox
        root = getattr(sandbox, "export_root", None) or request.workspace
        return PreparedWorkspace(root=str(root))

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
        raw = await asyncio.to_thread(run, self._adapter(request))
        return to_backend_result(raw, self.backend_name)

    async def export(self, request: ExportRequest) -> ExportReport:
        return ExportReport(exported=False, detail="container export is implicit")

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

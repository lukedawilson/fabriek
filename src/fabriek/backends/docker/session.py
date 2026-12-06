"""Run-scoped container backend session over the peer container backend.

Wraps the synchronous peer sandbox in the async core contract using
``asyncio.to_thread``. The session owns resources for one run and returns
execution facts only; it never changes run state, routing, retries, verdicts,
or view shape.
"""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import Callable, Mapping
from pathlib import PurePosixPath

from fabriek.core.execution import (
    EgressPolicy,
    Mount,
    MountSet,
    SandboxExecutionRequest,
    TargetEntry,
    command_argv,
)

from fabriek.core.backend import (
    API_VERSION,
    BackendCapabilities,
    BackendError,
    BackendOpenRequest,
    BackendResult,
    ExecutionRequest,
    LogEvent,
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
    api_version = API_VERSION
    backend_capabilities = BackendCapabilities()

    def __init__(self, open_request: BackendOpenRequest, *,
                 sandbox_factory: SandboxFactory) -> None:
        self._open_request = open_request
        self._factory = sandbox_factory
        self._sandbox: object | None = None
        self._prepared_root: str | None = None
        self._closed = False
        self._cancelled = False
        self._wrote_workspace = False
        self._executions = 0
        self._events: list[LogEvent] = []
        self._sequence = 0
        self._status = 'new'

    @property
    def status(self) -> str:
        return self._status

    def _emit(self, message: str, *, level: str = 'info',
              step: str | None = None) -> None:
        self._sequence += 1
        self._events.append(LogEvent(
            sequence=self._sequence, message=message,
            timestamp=f'{time.time():.6f}', level=level, step=step))

    async def logs(self):
        for event in list(self._events):
            yield event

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
        self._prepared_root = path
        self._status = 'prepared'
        self._emit(f'prepared {path}')
        return PreparedWorkspace(root=path)

    async def provision(self, command: str, env: Mapping[str, str]) -> None:
        sandbox = self.sandbox
        provision = getattr(sandbox, "provision", None)
        if provision is None:
            raise BackendError("container sandbox does not support provisioning")
        self._emit('provision started')
        await asyncio.to_thread(provision, command, env=dict(env))
        self._status = 'provisioned'
        self._emit('provision finished')

    async def execute(self, request: ExecutionRequest) -> BackendResult:
        sandbox = self.sandbox
        run = getattr(sandbox, "run", None)
        if run is None:
            raise BackendError("container sandbox does not support execution")
        prepared = (request.payload if request.payload is not None
                    else self._translate(request))
        self._status = 'executing'
        self._emit(f'execute: {request.command}', step=request.step)
        raw = await asyncio.to_thread(run, prepared)
        result = to_backend_result(raw, self.backend_name)
        self._status = 'executed'
        self._emit(f'execute finished: exit={result.exit_code!r}',
                   level='error' if not result.succeeded() else 'info',
                   step=request.step)
        self._executions += 1
        if result.wrote_workspace:
            self._wrote_workspace = True
        return result

    def _translate(self, request: ExecutionRequest) -> SandboxExecutionRequest:
        """Translate a payload-free core request into the peer request.

        The engine normally carries the richer prepared request in
        ``payload``. A caller using only the core contract must still get a
        safe, typed peer request instead of the core value reaching
        ``Sandbox.run`` and failing on missing ``argv``. A relative or omitted
        ``cwd`` resolves against the prepared export root (the container's
        mounted tree), never the unmounted host checkout.
        """
        if not request.command:
            raise BackendError("execution request requires a command")
        cwd = request.cwd
        if not cwd or not (os.path.isabs(cwd)
                           or PurePosixPath(cwd).is_absolute()):
            # The container mounts the prepared export at its own path; the
            # host checkout (open_request.workspace) is not mounted, so a
            # relative or omitted cwd must never resolve against it.
            root = self._prepared_root
            if root is None:
                raise BackendError(
                    "payload-free execution needs the prepared export root to "
                    "resolve a relative or omitted cwd - call prepare() first")
            cwd = os.path.join(root, cwd) if cwd else root
        mounts = MountSet(tuple(Mount(path=str(path), mode="ro")
                                for path in request.mounts))
        egress_policy = None
        if request.egress:
            if request.egress == "browser":
                egress_policy = EgressPolicy(policy_class="browser")
            else:
                egress_policy = EgressPolicy(
                    targets=(TargetEntry.from_spec(request.egress),))
        if request.companions:
            raise BackendError(
                "payload-free execution cannot resolve companion host paths; "
                "use the prepared engine request")
        return SandboxExecutionRequest(
            argv=command_argv(request.command),
            cwd=cwd,
            env=dict(request.env),
            timeout=request.timeout,
            network=request.network,
            mount_set=mounts,
            egress_policy=egress_policy,
            pipeline=request.pipeline,
            step=request.step,
            allowlist=(tuple(request.allowlist) if request.allowlist else None),
        )

    async def export(self, request: ExportRequest) -> ExportReport:
        self._status = 'exported'
        self._emit('export finished')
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
        self._emit(f'cancel requested: {reason}',
                   level='warning')
        sandbox = self._sandbox
        cancel = getattr(sandbox, "cancel", None) if sandbox else None
        if cancel is not None:
            await asyncio.to_thread(cancel, reason)

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._status = 'closed'
        self._emit('closed')
        sandbox = self._sandbox
        close = getattr(sandbox, "close", None) if sandbox else None
        if close is not None:
            try:
                await asyncio.to_thread(close)
            except Exception as exc:  # close is best effort, but logged loudly
                print(f"[backend] close failed: {exc!r}", flush=True)

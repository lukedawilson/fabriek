"""Test-only live-session wrapper over the interface fake sandbox.

The production composition accepts only the run-scoped live session; this
wrapper gives the existing fake sandbox that shape while delegating every
attribute the stage tests already assert on (``script``, ``requests``,
``closed``, ``handler``, ``export_root``).
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping

from fabriek.core.backend import (
    BackendResult,
    ExecutionRequest,
    ExportReport,
    ExportRequest,
)


class _EchoSession:
    """Minimal core session shape so the shared StepExecutor drives the fake."""

    def __init__(self, sandbox: object) -> None:
        self._sandbox = sandbox

    async def execute(self, request: ExecutionRequest) -> BackendResult:
        prepared = request.payload if request.payload is not None else request
        raw = self._sandbox.run(prepared)
        return BackendResult(
            exit_code=raw.exit_code, stdout=raw.stdout, stderr=raw.stderr,
            duration_seconds=getattr(raw, "duration_seconds", 0.0) or 0.0,
            timed_out=bool(getattr(raw, "timed_out", False)),
            wrote_workspace=bool(getattr(raw, "wrote_workspace", False)),
            backend_name=str(getattr(raw, "backend", "fake") or "fake"))

    async def provision(self, command: str, env: Mapping[str, str]) -> None:
        provision = getattr(self._sandbox, "provision", None)
        if provision is not None:
            provision(command, env=dict(env))


class LiveSandbox:
    """Live-session shape over a fake sandbox, with attribute delegation."""

    def __init__(self, sandbox: object) -> None:
        self._sandbox = sandbox
        self._session = _EchoSession(sandbox)
        self._closed = False

    @property
    def export_root(self):
        return getattr(self._sandbox, "export_root", None)

    @property
    def infra_error(self):
        return getattr(self._sandbox, "infra_error", None)

    @infra_error.setter
    def infra_error(self, value):
        self._sandbox.infra_error = value

    def execute_prepared(self, prepared: object) -> BackendResult:
        from fabriek.engine import compose

        request = ExecutionRequest(command="", payload=prepared)
        return asyncio.run(compose.StepExecutor().execute(self._session, request))

    def run(self, prepared: object) -> BackendResult:
        return self.execute_prepared(prepared)

    def provision(self, command: str,
                  env: Mapping[str, str] | None = None) -> None:
        from fabriek.engine import compose

        asyncio.run(compose.StepExecutor().provision(
            self._session, command, env or {}))

    def export(self, request: ExportRequest | None = None) -> ExportReport:
        export = getattr(self._sandbox, "export", None)
        if export is not None:
            return export(request)
        return ExportReport(exported=True, detail="fake export")

    def cancel(self, reason: str = "cancelled") -> None:
        cancel = getattr(self._sandbox, "cancel", None)
        if cancel is not None:
            cancel(reason)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._sandbox.close()

    def __getattr__(self, name):
        return getattr(self._sandbox, name)

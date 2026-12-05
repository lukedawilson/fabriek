"""Ports and value objects for the run-scoped backend execution boundary.

Every backend implements the same async lifecycle: ``open -> prepare ->
provision -> execute(s) -> export -> cancel -> close``. The values here carry
execution facts only: no routing, retry, verdict, fanout, or view shape.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable


class BackendError(Exception):
    """Base class for typed backend failures. Expected conditions raise a
    subclass rather than a generic exception so callers can classify them."""

    code = "backend-error"


class BackendTimeoutError(BackendError):
    code = "backend-timeout"


class BackendCancelledError(BackendError):
    code = "backend-cancelled"


@dataclass(frozen=True)
class BackendCapabilities:
    """What a provider declares it supports. Capabilities grant no authority
    over orchestration decisions."""

    provision: bool = True
    execute: bool = True
    export: bool = True
    cancel: bool = True
    remote_durable_status: bool = False

    def supports(self, operation: str) -> bool:
        return bool(getattr(self, operation, False))


@dataclass(frozen=True)
class BackendOpenRequest:
    """Identity for opening one run-scoped session."""

    run_id: str
    workspace: str
    state_dir: str
    metadata: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class PrepareRequest:
    """Run-scoped workspace preparation inputs."""

    workspace: str
    state_dir: str


@dataclass(frozen=True)
class PreparedWorkspace:
    """Handle to the prepared run workspace."""

    root: str

    def __str__(self) -> str:
        return self.root


@dataclass(frozen=True)
class ExecutionRequest:
    """One prepared step to execute. No routing or retry decision appears here."""

    command: str
    cwd: str | None = None
    env: Mapping[str, str] = field(default_factory=dict)
    mounts: Sequence[str] = ()
    timeout: float | None = None
    egress: str | None = None
    companions: Sequence[str] = ()
    pipeline: str | None = None
    step: str | None = None
    allowlist: Sequence[str] = ()
    network: bool = False
    # Opaque prepared payload for an adapter that needs richer engine
    # parameters than the core fields express; it carries no routing data.
    payload: object | None = None


@dataclass(frozen=True)
class BackendResult:
    """Immutable execution facts returned by a session."""

    exit_code: int | None
    stdout: str = ""
    stderr: str = ""
    duration_seconds: float = 0.0
    timed_out: bool = False
    wrote_workspace: bool = False
    backend_name: str = ""

    def succeeded(self) -> bool:
        return self.exit_code == 0 and not self.timed_out


@dataclass(frozen=True)
class ExportRequest:
    """Request to export workspace changes or artifacts for the run."""

    destination: str | None = None


@dataclass(frozen=True)
class ExportReport:
    """Result of an export."""

    exported: bool = False
    detail: str = ""


@runtime_checkable
class BackendSession(Protocol):
    """A run-scoped execution handle. One per run; never a per-step global."""

    backend_name: str

    async def prepare(self, request: PrepareRequest) -> PreparedWorkspace: ...

    async def provision(self, command: str, env: Mapping[str, str]) -> None: ...

    async def execute(self, request: ExecutionRequest) -> BackendResult: ...

    async def export(self, request: ExportRequest) -> ExportReport: ...

    async def cancel(self, reason: str) -> None: ...

    async def close(self) -> None: ...


@runtime_checkable
class BackendProvider(Protocol):
    """A named factory for one backend family.

    ``open`` is synchronous because it only constructs the run-scoped handle
    (no I/O, no workspace preparation); every session operation after it is
    ``async``. This split keeps provider lookup cheap and deterministic at the
    composition root while the execution contract stays asynchronous.
    """

    name: str
    capabilities: BackendCapabilities

    def open(self, request: BackendOpenRequest) -> BackendSession: ...

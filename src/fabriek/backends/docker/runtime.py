"""Pure translation helpers between core values and a sandbox-like object."""

from __future__ import annotations

from fabriek.core.backend import BackendResult, ExecutionRequest


def to_backend_result(raw: object, backend_name: str = "docker") -> BackendResult:
    """Normalize an execution-fact object into the shared ``BackendResult``.

    Uses attribute access so the adapter does not import the engine's concrete
    sandbox result type.
    """
    return BackendResult(
        exit_code=getattr(raw, "exit_code", None),
        stdout=getattr(raw, "stdout", "") or "",
        stderr=getattr(raw, "stderr", "") or "",
        duration_seconds=float(getattr(raw, "duration_seconds", 0.0) or 0.0),
        timed_out=bool(getattr(raw, "timed_out", False)),
        wrote_workspace=bool(getattr(raw, "wrote_workspace", False)),
        backend_name=str(getattr(raw, "backend", backend_name) or backend_name),
    )


def default_request_adapter(request: ExecutionRequest) -> ExecutionRequest:
    """Identity adapter used when no engine-specific builder is injected."""
    return request

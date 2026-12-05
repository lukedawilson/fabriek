"""Dependency-free backend contract and internal registry (unit-7).

The shared core defines the run-scoped execution boundary; concrete adapters
(the container backend, the test-only host backend) implement it and depend on
the core, never the reverse. No module here imports an adapter.
"""

from .contract import (
    BackendCancelledError,
    BackendCapabilities,
    BackendError,
    BackendOpenRequest,
    BackendProvider,
    BackendResult,
    BackendSession,
    BackendTimeoutError,
    ExecutionRequest,
    ExportReport,
    ExportRequest,
    PrepareRequest,
    PreparedWorkspace,
)
from .registry import BackendRegistry

__all__ = [
    "BackendRegistry",
    "BackendProvider",
    "BackendSession",
    "BackendCapabilities",
    "BackendOpenRequest",
    "BackendResult",
    "ExecutionRequest",
    "PrepareRequest",
    "PreparedWorkspace",
    "ExportRequest",
    "ExportReport",
    "BackendError",
    "BackendTimeoutError",
    "BackendCancelledError",
]

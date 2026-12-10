"""Public error aliases and plugin-local concurrency errors.

Every expected failure maps to exactly one public :mod:`fabriek.plugin`
subclass. Importing them here keeps the plugin modules from repeating the
import list and makes the taxonomy visible in one place.

The concurrency types below are plugin-local: they are not part of the public
``fabriek.plugin`` surface. ``LeaseLostError`` is the single lost-Lease type
and derives from ``BackendExecutionError`` so callers that already handle
execution failures keep working; its ``partial`` payload is opaque and is
assigned by plan 100.
"""

from __future__ import annotations

from fabriek.plugin import (
    BackendAuthenticationError,
    BackendCancelledError,
    BackendCapabilityError,
    BackendCleanupError,
    BackendConfigurationError,
    BackendError,
    BackendExecutionError,
    BackendTimeoutError,
    BackendVersionError,
)


class LeaseLostError(BackendExecutionError):
    """The run Lease is no longer held by this process."""

    def __init__(self, message: str, *,
                 partial: object | None = None) -> None:
        super().__init__(message)
        self.partial = partial


class LeaseConflictError(BackendExecutionError):
    """A Lease create, update, or delete hit a resource conflict."""


class ReferenceConflictError(BackendExecutionError):
    """A run-reference ConfigMap patch or delete hit a conflict."""


class WorkspaceQuarantineError(BackendConfigurationError):
    """The workspace PVC is quarantined after a failed seed."""


__all__ = [
    "BackendAuthenticationError",
    "BackendCancelledError",
    "BackendCapabilityError",
    "BackendCleanupError",
    "BackendConfigurationError",
    "BackendError",
    "BackendExecutionError",
    "BackendTimeoutError",
    "BackendVersionError",
    "LeaseConflictError",
    "LeaseLostError",
    "ReferenceConflictError",
    "WorkspaceQuarantineError",
]

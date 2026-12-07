"""Dependency-free backend contract and internal registry (unit-7, unit-14).

The shared core defines the run-scoped execution boundary. The canonical value
types and protocols live in :mod:`fabriek.plugin`; this package re-exports
them so core code keeps one import path. Concrete adapters implement the
public contract and depend on it, never the reverse. No module here imports an
adapter.
"""

from .contract import (
    API_VERSION,
    SUPPORTED_API_MAJOR,
    BackendAuthenticationError,
    BackendCancelledError,
    BackendCapabilities,
    BackendCapabilityError,
    BackendCleanupError,
    BackendConfigurationError,
    BackendError,
    BackendExecutionError,
    BackendOpenRequest,
    BackendProvider,
    BackendResult,
    BackendSelection,
    BackendSession,
    BackendTimeoutError,
    BackendVersionError,
    ExecutionRequest,
    ExportReport,
    ExportRequest,
    JsonValue,
    LogEvent,
    PluginConfig,
    PluginDescriptor,
    PluginRegistry,
    PrepareRequest,
    PreparedWorkspace,
    check_api_version,
)
from .registry import BackendRegistry

__all__ = [
    "API_VERSION",
    "SUPPORTED_API_MAJOR",
    "JsonValue",
    "PluginConfig",
    "PluginDescriptor",
    "PluginRegistry",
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
    "LogEvent",
    "BackendSelection",
    "BackendError",
    "BackendConfigurationError",
    "BackendAuthenticationError",
    "BackendVersionError",
    "BackendCapabilityError",
    "BackendExecutionError",
    "BackendTimeoutError",
    "BackendCancelledError",
    "BackendCleanupError",
    "check_api_version",
]

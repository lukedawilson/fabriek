"""Compatibility re-exports of the public backend plugin contract.

The canonical definitions live in :mod:`fabriek.plugin.contract`. Core imports
them through this module so there is one value model, one protocol set, and
one error taxonomy. ``fabriek.core`` may depend on ``fabriek.plugin``; the
public module never imports core.
"""

from __future__ import annotations

from fabriek.plugin.contract import (  # noqa: F401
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

__all__ = [
    "API_VERSION",
    "SUPPORTED_API_MAJOR",
    "JsonValue",
    "PluginConfig",
    "PluginDescriptor",
    "PluginRegistry",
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

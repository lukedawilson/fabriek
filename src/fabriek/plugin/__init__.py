"""The public Fabriek backend plugin API.

External plugins import only this package. It is versioned with the main
``fabriek`` distribution and uses the Python standard library only.

Plugins are trusted in-process code with the operator's privileges. They own
their sandboxing, authentication, and support; Fabriek does not sandbox a
plugin.
"""

from __future__ import annotations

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
    ConformanceCheck,
    ConformanceReport,
    ConformanceResult,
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
from .conformance import run_conformance

__all__ = [
    "API_VERSION",
    "SUPPORTED_API_MAJOR",
    "JsonValue",
    "PluginConfig",
    "PluginDescriptor",
    "PluginRegistry",
    "BackendProvider",
    "BackendSession",
    "BackendOpenRequest",
    "PrepareRequest",
    "PreparedWorkspace",
    "ExecutionRequest",
    "BackendResult",
    "BackendCapabilities",
    "BackendSelection",
    "LogEvent",
    "ExportRequest",
    "ExportReport",
    "ConformanceCheck",
    "ConformanceResult",
    "ConformanceReport",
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
    "run_conformance",
]

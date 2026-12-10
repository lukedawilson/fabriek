"""Public error aliases used across the plugin.

Every expected failure maps to exactly one public :mod:`fabriek.plugin`
subclass. Importing them here keeps the plugin modules from repeating the
import list and makes the taxonomy visible in one place.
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
]

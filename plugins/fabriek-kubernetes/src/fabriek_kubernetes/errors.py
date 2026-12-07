"""Public error re-exports for the Kubernetes backend.

The plugin raises only the public taxonomy; this module keeps those imports in
one place so every component maps a Kubernetes failure onto the same stable
code without carrying credential text.
"""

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

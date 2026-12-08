"""Public error re-exports for the Kubernetes backend.

The plugin raises only the public taxonomy; this module keeps those imports in
one place so every component maps a Kubernetes failure onto the same stable
code without carrying credential text. ``BackendStreamError`` is a private
subclass used for pod exec stream failures so callers can distinguish a broken
stream from a Job that merely exited nonzero.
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


class BackendStreamError(BackendExecutionError):
    """A pod exec stream failed or closed without a definite return code."""


__all__ = [
    "BackendAuthenticationError",
    "BackendCancelledError",
    "BackendCapabilityError",
    "BackendCleanupError",
    "BackendConfigurationError",
    "BackendError",
    "BackendExecutionError",
    "BackendStreamError",
    "BackendTimeoutError",
    "BackendVersionError",
]

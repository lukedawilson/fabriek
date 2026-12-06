"""Engine-facing execution boundary types.

The container implementation lives in the peer backend package; this module
re-exports only the shared execution value types and the ``Sandbox`` boundary
that engine code and tests resolve through the engine namespace. Import the
container backend itself from ``fabriek.backends`` directly.
"""

from fabriek.backends.docker.backend import (
    EffectiveProfile,
    Sandbox,
    SandboxError,
    SandboxExecutionRequest,
    SandboxExecutionResult,
)

__all__ = [
    "EffectiveProfile",
    "Sandbox",
    "SandboxError",
    "SandboxExecutionRequest",
    "SandboxExecutionResult",
]

"""Built-in local container backend adapter.

Implements the shared backend port over the existing run-scoped sandbox. It
depends on ``fabriek.core`` only; the engine composition is the one place that
names this adapter.
"""

from .provider import DockerBackendProvider
from .session import DockerBackendSession

__all__ = ["DockerBackendProvider", "DockerBackendSession"]

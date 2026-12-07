"""Bundled local host-process backend plugin.

Trusted local execution without sandboxing. It is not a production default;
select it explicitly with ``--backend local`` after listing its extension in
the pipeline ``extensions:`` block.
"""

from .provider import LocalBackendExtension, LocalBackendProvider
from .session import LocalBackendSession

__all__ = [
    "LocalBackendExtension",
    "LocalBackendProvider",
    "LocalBackendSession",
]

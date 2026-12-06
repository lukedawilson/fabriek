"""Public plugin registry contract.

The concrete implementation is the single internal ``BackendRegistry``; there
is no second registry. This module re-exports the public protocol so plugins
can type against it without importing Fabriek internals.
"""

from __future__ import annotations

from .contract import PluginDescriptor, PluginRegistry

__all__ = ["PluginDescriptor", "PluginRegistry"]

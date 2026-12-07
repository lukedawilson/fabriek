"""Deterministic named registry of backend providers (unit-7, unit-14).

Code-only selection: registration is explicit and in-process, duplicate names
fail loudly, and an unknown lookup names both the request and what is
registered. The registry does no discovery and owns no session lifecycle.

Unit 14 makes this the one public ``PluginRegistry`` implementation. The
permissive ``register`` path is used by composition for trusted built-ins and
test providers; ``add_backend`` is the public, validating path an extension
uses (version check and duplicate rejection, atomically).
"""

from __future__ import annotations

from fabriek.plugin.contract import (
    BackendCapabilities,
    BackendOpenRequest,
    BackendProvider,
    BackendSession,
    PluginDescriptor,
    check_api_version,
)


class BackendRegistry:
    """Holds named providers and descriptors and resolves them."""

    def __init__(self) -> None:
        self._providers: dict[str, BackendProvider] = {}
        self._descriptors: dict[str, PluginDescriptor] = {}

    def register(self, provider: BackendProvider, *,
                 source: str = "built-in",
                 descriptor: PluginDescriptor | None = None) -> None:
        name = provider.name
        if not name:
            raise ValueError("backend provider name must be non-empty")
        if name in self._providers:
            raise ValueError(
                f"duplicate backend name {name!r} "
                f"(registered: {sorted(self._providers)})")
        if descriptor is None:
            descriptor = PluginDescriptor.from_provider(provider,
                                                        source=source)
        self._providers[name] = provider
        self._descriptors[name] = descriptor

    def add_backend(self, provider: BackendProvider, *,
                    source: str | None = None) -> None:
        """Validate provider metadata and register it atomically.

        Checks the declared public API major version and the provider's
        declared capabilities before touching the registry, so a failed check
        leaves no partial entry. The session log stream is checked when the
        session opens, not here.
        """
        name = getattr(provider, "name", "")
        if not name or name != name.strip():
            raise ValueError(
                f"backend provider name {name!r} is not a valid identifier")
        check_api_version(getattr(provider, "api_version", None), name=name)
        capabilities = getattr(provider, "capabilities", None)
        if not isinstance(capabilities, BackendCapabilities):
            raise ValueError(
                f"backend {name!r} must declare BackendCapabilities")
        self.register(provider, source=source or "plugin")

    def get(self, name: str) -> BackendProvider:
        try:
            return self._providers[name]
        except KeyError:
            raise ValueError(
                f"unknown backend {name!r} "
                f"(registered: {sorted(self._providers)})") from None

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._providers))

    def descriptors(self) -> tuple[PluginDescriptor, ...]:
        return tuple(self._descriptors[name] for name in sorted(self._providers))

    def descriptor(self, name: str) -> PluginDescriptor:
        self.get(name)
        return self._descriptors[name]

    def open(self, name: str, request: BackendOpenRequest) -> BackendSession:
        return self.get(name).open(request)

    def __contains__(self, name: object) -> bool:
        return name in self._providers

    def __len__(self) -> int:
        return len(self._providers)

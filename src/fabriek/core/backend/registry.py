"""Deterministic named registry of backend providers (unit-7).

Code-only selection: registration is explicit and in-process, duplicate names
fail loudly, and an unknown lookup names both the request and what is
registered. The registry does no discovery and owns no session lifecycle.
"""

from __future__ import annotations

from .contract import BackendOpenRequest, BackendProvider, BackendSession


class BackendRegistry:
    """Holds named providers and resolves them for composition."""

    def __init__(self) -> None:
        self._providers: dict[str, BackendProvider] = {}

    def register(self, provider: BackendProvider) -> None:
        name = provider.name
        if not name:
            raise ValueError("backend provider name must be non-empty")
        if name in self._providers:
            raise ValueError(
                f"duplicate backend name {name!r} "
                f"(registered: {sorted(self._providers)})")
        self._providers[name] = provider

    def get(self, name: str) -> BackendProvider:
        try:
            return self._providers[name]
        except KeyError:
            raise ValueError(
                f"unknown backend {name!r} "
                f"(registered: {sorted(self._providers)})") from None

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._providers))

    def open(self, name: str, request: BackendOpenRequest) -> BackendSession:
        return self.get(name).open(request)

    def __contains__(self, name: object) -> bool:
        return name in self._providers

    def __len__(self) -> int:
        return len(self._providers)

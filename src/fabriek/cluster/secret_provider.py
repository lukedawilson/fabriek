"""Kubernetes secrets behind the existing SecretSpec seam (unit 6, FR-6.10).

Run requests carry secret refs, never values. In cluster mode the worker
resolves each ref at runtime from a Kubernetes Secret in the run's sandbox
namespace. The provider implements the same ``resolve(keys)`` contract as the
shipped ``env`` and ``file`` providers, so swapping the provider is seam-local.
"""

from __future__ import annotations

import base64
from collections.abc import Mapping
from typing import Any

from fabriek.engine.secrets import SecretResolutionError


def secret_manifest(*, name: str, namespace: str, data: Mapping[str, str],
                    labels: Mapping[str, str] | None = None
                    ) -> dict[str, Any]:
    """Render a Secret whose values are base64-encoded once, at the boundary."""
    return {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {"name": name, "namespace": namespace,
                     "labels": dict(labels or {})},
        "type": "Opaque",
        "data": {key: base64.b64encode(value.encode("utf-8")).decode("ascii")
                 for key, value in sorted(data.items())},
    }


def decode_secret_data(data: Mapping[str, str] | None) -> dict[str, str]:
    """Decode a Kubernetes Secret's ``data`` map; a bad entry fails loud."""
    decoded: dict[str, str] = {}
    for key, value in (data or {}).items():
        try:
            decoded[key] = base64.b64decode(value).decode("utf-8")
        except (ValueError, UnicodeDecodeError) as exc:
            raise SecretResolutionError(
                f"kubernetes secret key {key!r} is not valid base64 UTF-8: "
                f"{exc}") from exc
    return decoded


class KubernetesSecretProvider:
    """Resolve refs from one namespace's Secrets (worker runtime)."""

    name = "kubernetes"

    def __init__(self, namespace: str, *, client: Any | None = None):
        if not namespace:
            raise ValueError("the kubernetes secret provider needs a namespace")
        self.namespace = namespace
        self._client = client
        self._cache: dict[str, dict[str, str]] = {}

    def _api(self) -> Any:
        if self._client is not None:
            return self._client
        try:
            from kubernetes import client as k8s_client
        except ImportError as exc:
            raise SecretResolutionError(
                "the kubernetes client is not installed - install fabriek "
                "with the [cloud] extra") from exc
        from .k8s_backend import ClusterConfigError, load_k8s_config
        try:
            load_k8s_config()
        except ClusterConfigError as exc:
            raise SecretResolutionError(str(exc)) from exc
        self._client = k8s_client.CoreV1Api()
        return self._client

    def _secret(self, name: str) -> dict[str, str]:
        if name in self._cache:
            return self._cache[name]
        api = self._api()
        try:
            secret = api.read_namespaced_secret(name, self.namespace)
        except Exception as exc:  # noqa: BLE001 - client error classes vary
            raise SecretResolutionError(
                f"kubernetes secret {name!r} not readable in namespace "
                f"{self.namespace!r}: {exc}") from exc
        resolved = decode_secret_data(getattr(secret, "data", None))
        self._cache[name] = resolved
        return resolved

    def resolve(self, keys: list[str],
                selectors: Mapping[str, str | None] | None = None
                ) -> dict[str, str]:
        """``keys`` are ``<secret-name>/<data-key>`` locators."""
        selected = selectors or {}
        values: dict[str, str] = {}
        missing: list[str] = []
        for locator in keys:
            if "/" not in locator:
                raise SecretResolutionError(
                    f"kubernetes secret locator must be "
                    f"<secret>/<key>; got {locator!r}")
            secret_name, data_key = locator.split("/", 1)
            if selected.get(locator):
                data_key = str(selected[locator])
            data = self._secret(secret_name)
            if data_key not in data:
                missing.append(locator)
                continue
            values[locator] = data[data_key]
        if missing:
            raise SecretResolutionError(
                "kubernetes secret key(s) not found: " + ", ".join(missing))
        return values


def register_cluster_provider(namespace: str, *, client: Any | None = None,
                              registry: dict[str, Any] | None = None
                              ) -> "KubernetesSecretProvider":
    """Register the Kubernetes provider behind the SecretSpec seam.

    The deployed worker resolves refs through the same ``PROVIDERS`` registry
    the ``env`` and ``file`` providers use, so a pipeline whose ``secrets:``
    entry declares ``from: kubernetes`` resolves at worker runtime. A fresh
    registry may be supplied for tests; the global seam is the default.
    """
    from fabriek.engine import secrets as seam
    target = seam.PROVIDERS if registry is None else registry
    provider = KubernetesSecretProvider(namespace, client=client)
    if provider.name in target:
        raise ValueError(
            f"secret provider {provider.name!r} is already registered")
    target[provider.name] = provider
    return provider

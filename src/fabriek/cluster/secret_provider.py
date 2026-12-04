"""Kubernetes secrets behind the existing SecretSpec seam (unit 6, FR-6.10).

Run requests carry secret refs, never values. In cluster mode the worker
resolves each ref at runtime from a Kubernetes Secret in the run's sandbox
namespace. The provider implements the same ``resolve(keys)`` contract as the
shipped ``env`` and ``file`` providers, so swapping the provider is seam-local.
"""

from __future__ import annotations

import base64
import json
import re
from collections.abc import Mapping
from typing import Any

from fabriek.engine.secrets import SecretResolutionError

TENANT_LABEL = "fabriek.io/tenant-id"
TENANT_LOCATOR_PREFIX = "tenant/"
# Secrets that carry the control plane's own bearer tokens must never be
# mappable to a tenant (a submitted ref could otherwise read them).
CONTROL_PLANE_SECRETS = frozenset({
    "fabriek-api-tokens",
    "fabriek-system-tokens",
    "fabriek-api-token",
    "fabriek-control-plane-token",
    "fabriek-retention-token",
})
_K8S_NAME_RE = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")


class TenantSecretMap:
    """The operator's ``tenant -> Secret name`` mapping (names only, no data).

    Parsed and validated once at the entry point. One distinct Secret per
    tenant; duplicate tenants, ambiguous Secrets, invalid names, and an
    explicit control-plane token Secret are all rejected before any read.
    """

    def __init__(self, mapping: Mapping[str, str]):
        cleaned: dict[str, str] = {}
        seen_secrets: dict[str, str] = {}
        for tenant, secret in mapping.items():
            tenant_name = str(tenant).strip()
            secret_name = str(secret).strip()
            if not tenant_name:
                raise ValueError("tenant secret map has an empty tenant id")
            if not _K8S_NAME_RE.match(secret_name):
                raise ValueError(
                    f"tenant {tenant_name!r} maps to invalid Kubernetes "
                    f"Secret name {secret_name!r}")
            if secret_name in CONTROL_PLANE_SECRETS:
                raise ValueError(
                    f"tenant {tenant_name!r} maps to the control-plane token "
                    f"Secret {secret_name!r}; that Secret is not tenant data")
            if secret_name in seen_secrets:
                raise ValueError(
                    f"Secret {secret_name!r} is mapped to more than one "
                    f"tenant ({seen_secrets[secret_name]!r}, {tenant_name!r})")
            seen_secrets[secret_name] = tenant_name
            cleaned[tenant_name] = secret_name
        self._mapping = cleaned

    @classmethod
    def from_json(cls, raw: str) -> "TenantSecretMap":
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"tenant secret map is not valid JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError("tenant secret map must be a JSON object")
        return cls(data)

    def secret_for(self, tenant: str) -> str:
        try:
            return self._mapping[tenant]
        except KeyError as exc:
            raise SecretResolutionError(
                f"tenant {tenant!r} has no mapped Kubernetes Secret") from exc

    def tenants(self) -> tuple[str, ...]:
        return tuple(sorted(self._mapping))

    def secret_names(self) -> tuple[str, ...]:
        return tuple(sorted(set(self._mapping.values())))

    def as_dict(self) -> dict[str, str]:
        return dict(self._mapping)

    def canonical_json(self) -> str:
        return json.dumps(self._mapping, sort_keys=True,
                          separators=(",", ":"))

    def __eq__(self, other: object) -> bool:
        return (isinstance(other, TenantSecretMap)
                and other.as_dict() == self._mapping)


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
            decoded[key] = base64.b64decode(value, validate=True).decode("utf-8")
        except (ValueError, UnicodeDecodeError) as exc:
            raise SecretResolutionError(
                f"kubernetes secret key {key!r} is not valid base64 UTF-8: "
                f"{exc}") from exc
    return decoded


class KubernetesSecretProvider:
    """Resolve refs from one namespace's Secrets (worker runtime).

    With ``tenant`` set the provider is run-scoped: it reads only that
    tenant's mapped Secret and accepts only the logical ``tenant/<key>``
    locator. A physical Secret name in a submitted locator is refused even
    when it equals the mapped name, and the returned Secret's tenant label
    must match before a value is extracted.
    """

    name = "kubernetes"

    def __init__(self, namespace: str, *, tenant: str | None = None,
                 secret_name: str | None = None,
                 client: Any | None = None):
        if not namespace:
            raise ValueError("the kubernetes secret provider needs a namespace")
        if tenant is not None and not secret_name:
            raise ValueError(
                "a tenant-scoped kubernetes provider needs its mapped Secret")
        self.namespace = namespace
        self.tenant = tenant
        self.secret_name = secret_name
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
        if self.tenant is not None:
            labels = getattr(getattr(secret, "metadata", None), "labels", None)
            label = (labels or {}).get(TENANT_LABEL)
            if label != self.tenant:
                raise SecretResolutionError(
                    f"kubernetes secret {name!r} is not labelled for tenant "
                    f"{self.tenant!r} (expected {TENANT_LABEL}={self.tenant!r})")
        resolved = decode_secret_data(getattr(secret, "data", None))
        self._cache[name] = resolved
        return resolved

    def resolve(self, keys: list[str],
                selectors: Mapping[str, str | None] | None = None
                ) -> dict[str, str]:
        """Resolve locators to values.

        Tenant-scoped providers accept only ``tenant/<data-key>`` and read the
        run tenant's mapped Secret. The legacy ``<secret-name>/<data-key>``
        form remains for direct (untenanted) use.
        """
        values: dict[str, str] = {}
        missing: list[str] = []
        for locator in keys:
            if "/" not in locator:
                raise SecretResolutionError(
                    f"kubernetes secret locator must be "
                    f"<secret>/<key>; got {locator!r}")
            if self.tenant is not None:
                if not locator.startswith(TENANT_LOCATOR_PREFIX):
                    raise SecretResolutionError(
                        f"cluster secret locator must use "
                        f"{TENANT_LOCATOR_PREFIX}<key>; physical Secret names "
                        f"are refused (got {locator!r})")
                data_key = locator[len(TENANT_LOCATOR_PREFIX):]
                data = self._secret(str(self.secret_name))
            else:
                secret_name, data_key = locator.split("/", 1)
                data = self._secret(secret_name)
            if data_key not in data:
                missing.append(locator)
                continue
            values[locator] = data[data_key]
        if missing:
            raise SecretResolutionError(
                "kubernetes secret key(s) not found: " + ", ".join(missing))
        return values


def resolve_step_secrets(
        secret_specs: Mapping[str, Mapping[str, Any]],
        refs: list[str] | tuple[str, ...], *,
        kubernetes: "KubernetesSecretProvider | None" = None,
        environ: Mapping[str, str] | None = None,
        cluster_only: bool = False) -> dict[str, str]:
    """Resolve a step's refs through the pipeline's own ``SecretSpec`` entries.

    The returned map is keyed by the step environment name: the ref name for
    ``kubernetes`` (whose locator is ``<secret>/<key>`` and is never a valid
    env name), the spec ``key`` for ``env``/``file``. A missing value is a
    loud :class:`SecretResolutionError`, never an empty env var.
    """
    from fabriek.engine import secrets as seam

    resolved: dict[str, str] = {}
    for ref in refs:
        spec = secret_specs.get(ref)
        if spec is None:
            raise SecretResolutionError(
                f"step references undeclared secret ref {ref!r}")
        provider_name = str(spec.get("from") or "")
        locator = str(spec.get("key") or "")
        if not provider_name or not locator:
            raise SecretResolutionError(
                f"secret ref {ref!r} has an incomplete SecretSpec")
        if provider_name == "kubernetes":
            if kubernetes is None:
                raise SecretResolutionError(
                    f"secret ref {ref!r} uses the kubernetes provider but no "
                    "Kubernetes secret provider is configured")
            value = kubernetes.resolve([locator])[locator]
            env_name = ref
        elif cluster_only:
            # Cluster execution authorizes only the mapped Kubernetes Secret;
            # a worker environment or file read is never in scope.
            raise SecretResolutionError(
                f"secret ref {ref!r} uses the {provider_name!r} provider, "
                "which is not allowed in cluster execution; use "
                "'from: kubernetes' with a 'tenant/<key>' locator")
        elif provider_name == "env":
            value = seam.EnvProvider(environ).resolve([locator])[locator]
            env_name = locator
        elif provider_name == "file":
            value = seam.FileProvider().resolve(
                [locator], {locator: spec.get("json_key")})[locator]
            env_name = locator
        else:
            raise SecretResolutionError(
                f"secret ref {ref!r}: unknown provider {provider_name!r}")
        resolved[env_name] = value
    return resolved

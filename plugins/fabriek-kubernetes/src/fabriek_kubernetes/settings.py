"""Validated immutable plugin configuration.

``SettingsResolver`` is the only configuration reader. It accepts the public
``PluginConfig`` mapping, rejects unknown keys and unsafe values, and returns a
frozen ``KubernetesSettings``. It never reads the ambient environment, a
worker environment, or a Fabriek control-plane credential.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from fabriek.plugin import BackendConfigurationError, PluginConfig

_DIGEST_RE = re.compile(r"^[^\s@]+@sha256:[0-9a-f]{64}$")
_DNS_LABEL_RE = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")
_QUANTITY_RE = re.compile(r"^(\d+)(Ki|Mi|Gi|Ti|K|M|G|T)?$")
_SUFFIX = {
    "": 1, "K": 1000, "M": 1000 ** 2, "G": 1000 ** 3, "T": 1000 ** 4,
    "Ki": 1024, "Mi": 1024 ** 2, "Gi": 1024 ** 3, "Ti": 1024 ** 4,
}

_RETENTION = frozenset({"delete", "keep"})

_REQUIRED = ("namespace", "storage_class", "image", "transfer_image")
_OPTIONAL = (
    "kubeconfig", "kubeconfig_content", "context", "workspace_size",
    "workspace_mount_path", "service_account", "image_pull_secrets",
    "cpu_request", "cpu_limit", "memory_request", "memory_limit",
    "ephemeral_storage_request", "ephemeral_storage_limit",
    "job_timeout_seconds", "provision_timeout_seconds",
    "transfer_timeout_seconds", "transfer_ready_timeout_seconds",
    "log_idle_seconds", "cleanup_timeout_seconds",
    "orphan_timeout_seconds", "lease_duration_seconds", "lease_renew_seconds",
    "lease_acquire_timeout_seconds", "reference_ttl_seconds",
    "reference_renew_seconds", "drain_timeout_seconds",
    "proxy_ready_timeout_seconds", "egress_profile",
    "egress_profiles", "proxy_image", "proxy_port", "workspace_retention",
    "commit_archive", "labels",
)
_KNOWN = frozenset(_REQUIRED + _OPTIONAL + (
    "kubeconfig", "kubeconfig_content"))


@dataclass(frozen=True)
class ResourceRequests:
    cpu_request: str = "500m"
    cpu_limit: str = "2"
    memory_request: str = "1Gi"
    memory_limit: str = "4Gi"
    ephemeral_storage_request: str | None = None
    ephemeral_storage_limit: str | None = None


@dataclass(frozen=True)
class Timeouts:
    job_seconds: float = 3600.0
    provision_seconds: float = 1800.0
    transfer_seconds: float = 1800.0
    transfer_ready_seconds: float = 120.0
    log_idle_seconds: float = 120.0
    cleanup_seconds: float = 120.0
    orphan_seconds: float = 600.0


@dataclass(frozen=True)
class LeaseSettings:
    duration_seconds: int = 30
    renew_seconds: int = 10
    acquire_timeout_seconds: int = 75
    reference_ttl_seconds: int = 120
    reference_renew_seconds: int = 30
    drain_timeout_seconds: int = 120


@dataclass(frozen=True)
class KubernetesSettings:
    kubeconfig_path: str | None
    kubeconfig_content: str | None
    context: str | None
    namespace: str
    service_account: str
    image: str
    transfer_image: str
    storage_class: str
    workspace_size: str | None
    workspace_mount_path: str
    image_pull_secrets: tuple[str, ...]
    resources: ResourceRequests
    timeouts: Timeouts
    leases: LeaseSettings
    egress_profile: str
    egress_profiles: Mapping[str, object]
    proxy_image: str | None
    proxy_port: int
    proxy_ready_timeout_seconds: float
    workspace_retention: str
    commit_archive: bool
    labels: Mapping[str, str]

    @property
    def has_kubeconfig(self) -> bool:
        return bool(self.kubeconfig_path or self.kubeconfig_content)

    def settings_hash(self) -> str:
        import hashlib
        import json
        payload = json.dumps({
            "namespace": self.namespace,
            "storage_class": self.storage_class,
            "image": self.image,
            "transfer_image": self.transfer_image,
            "workspace_size": self.workspace_size,
            "workspace_mount_path": self.workspace_mount_path,
            "service_account": self.service_account,
            "egress_profile": self.egress_profile,
            "egress_profiles": _canonical(self.egress_profiles),
            "proxy_image": self.proxy_image,
            "proxy_port": self.proxy_port,
            "commit_archive": self.commit_archive,
        }, sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _canonical(value: object) -> object:
    """Recursively normalise a mapping so key order never affects the hash."""
    if isinstance(value, Mapping):
        return {str(key): _canonical(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canonical(item) for item in value]
    return value


def validate_image(reference: object, *, key: str) -> str:
    if not isinstance(reference, str) or not reference:
        raise BackendConfigurationError(
            f"backend_config key {key!r} must be a non-empty image reference")
    if not _DIGEST_RE.match(reference):
        raise BackendConfigurationError(
            f"backend_config key {key!r} must be digest-pinned "
            f"(repository@sha256:<64 hex>); got a mutable tag")
    return reference


def validate_namespace(name: object) -> str:
    if not isinstance(name, str) or not name:
        raise BackendConfigurationError(
            "backend_config key 'namespace' must be a non-empty string")
    if len(name) > 63 or not _DNS_LABEL_RE.match(name):
        raise BackendConfigurationError(
            f"backend_config key 'namespace' is not a valid DNS label: {name!r}")
    return name


def validate_storage_class(name: object) -> str:
    if not isinstance(name, str) or not name:
        raise BackendConfigurationError(
            "backend_config key 'storage_class' must be a non-empty string")
    if len(name) > 253 or not re.match(r"^[a-z0-9]([-a-z0-9.]*[a-z0-9])?$", name):
        raise BackendConfigurationError(
            f"backend_config key 'storage_class' is not valid: {name!r}")
    return name


def validate_workspace_size(size: object) -> int:
    if not isinstance(size, str):
        raise BackendConfigurationError(
            "backend_config key 'workspace_size' must be a string quantity")
    match = _QUANTITY_RE.match(size.strip())
    if not match:
        raise BackendConfigurationError(
            f"backend_config key 'workspace_size' is not a valid quantity: "
            f"{size!r}")
    return int(match.group(1)) * _SUFFIX[match.group(2) or ""]


def _as_str(value: object, key: str) -> str:
    if not isinstance(value, str) or not value:
        raise BackendConfigurationError(
            f"backend_config key {key!r} must be a non-empty string")
    return value


def _as_seconds(value: object, key: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BackendConfigurationError(
            f"backend_config key {key!r} must be a number of seconds")
    if float(value) <= 0:
        raise BackendConfigurationError(
            f"backend_config key {key!r} must be positive")
    return float(value)


def _as_positive_int(value: object, key: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise BackendConfigurationError(
            f"backend_config key {key!r} must be an integer")
    if value <= 0:
        raise BackendConfigurationError(
            f"backend_config key {key!r} must be positive")
    return value


def _as_str_tuple(value: object, key: str) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        raise BackendConfigurationError(
            f"backend_config key {key!r} must be a list of strings")
    out = []
    for item in value:
        out.append(_as_str(item, key))
    return tuple(out)


def _as_mapping(value: object, key: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise BackendConfigurationError(
            f"backend_config key {key!r} must be a mapping")
    return MappingProxyType(dict(value))


def _as_bool(value: object, key: str) -> bool:
    if not isinstance(value, bool):
        raise BackendConfigurationError(
            f"backend_config key {key!r} must be a boolean")
    return value


def _as_labels(value: object, key: str) -> Mapping[str, str]:
    mapping = _as_mapping(value, key)
    out: dict[str, str] = {}
    for label, item in mapping.items():
        if not isinstance(label, str) or not label:
            raise BackendConfigurationError(
                f"backend_config key {key!r} keys must be non-empty strings")
        if not isinstance(item, str) or not item:
            raise BackendConfigurationError(
                f"backend_config key {key!r} value for {label!r} must be a "
                "non-empty string")
        out[label] = item
    return MappingProxyType(out)


def _as_retention(value: object) -> str:
    if value is None:
        return "delete"
    text = _as_str(value, "workspace_retention")
    if text not in _RETENTION:
        raise BackendConfigurationError(
            "backend_config key 'workspace_retention' must be one of: "
            + ", ".join(sorted(_RETENTION)))
    return text


class SettingsResolver:
    """Resolve and validate a ``PluginConfig`` into settings."""

    def resolve(self, config: PluginConfig) -> KubernetesSettings:
        raw = config if isinstance(config, Mapping) else PluginConfig()
        unknown = sorted(set(raw) - _KNOWN)
        if unknown:
            raise BackendConfigurationError(
                "unknown backend_config key(s): " + ", ".join(unknown))
        has_path = "kubeconfig" in raw
        has_content = "kubeconfig_content" in raw
        if has_path == has_content:
            raise BackendConfigurationError(
                "backend_config must supply exactly one of 'kubeconfig' or "
                "'kubeconfig_content'")
        for key in _REQUIRED:
            if key not in raw:
                raise BackendConfigurationError(
                    f"backend_config is missing required key {key!r}")

        kubeconfig_path = self._kubeconfig_path(raw.get("kubeconfig"))
        kubeconfig_content = self._kubeconfig_content(
            raw.get("kubeconfig_content"))
        namespace = validate_namespace(raw.get("namespace"))
        storage_class = validate_storage_class(raw.get("storage_class"))
        image = validate_image(raw.get("image"), key="image")
        transfer_image = validate_image(
            raw.get("transfer_image"), key="transfer_image")
        workspace_size = raw.get("workspace_size")
        if workspace_size is not None:
            validate_workspace_size(workspace_size)
            workspace_size = workspace_size.strip()
        proxy_image = raw.get("proxy_image")
        if proxy_image is not None:
            proxy_image = validate_image(proxy_image, key="proxy_image")
        return KubernetesSettings(
            kubeconfig_path=kubeconfig_path,
            kubeconfig_content=kubeconfig_content,
            context=self._opt_str(raw.get("context"), "context"),
            namespace=namespace,
            service_account=self._opt_str(
                raw.get("service_account"), "service_account") or "default",
            image=image,
            transfer_image=transfer_image,
            storage_class=storage_class,
            workspace_size=workspace_size,
            workspace_mount_path=self._opt_str(
                raw.get("workspace_mount_path"), "workspace_mount_path")
            or "/workspace",
            image_pull_secrets=_as_str_tuple(
                raw.get("image_pull_secrets", []), "image_pull_secrets"),
            resources=ResourceRequests(
                cpu_request=self._opt_str(raw.get("cpu_request"), "cpu_request")
                or "500m",
                cpu_limit=self._opt_str(raw.get("cpu_limit"), "cpu_limit")
                or "2",
                memory_request=self._opt_str(
                    raw.get("memory_request"), "memory_request") or "1Gi",
                memory_limit=self._opt_str(
                    raw.get("memory_limit"), "memory_limit") or "4Gi",
                ephemeral_storage_request=self._opt_str(
                    raw.get("ephemeral_storage_request"),
                    "ephemeral_storage_request"),
                ephemeral_storage_limit=self._opt_str(
                    raw.get("ephemeral_storage_limit"),
                    "ephemeral_storage_limit"),
            ),
            timeouts=Timeouts(
                job_seconds=_as_seconds(
                    raw.get("job_timeout_seconds", 3600.0),
                    "job_timeout_seconds"),
                provision_seconds=_as_seconds(
                    raw.get("provision_timeout_seconds", 1800.0),
                    "provision_timeout_seconds"),
                transfer_seconds=_as_seconds(
                    raw.get("transfer_timeout_seconds", 1800.0),
                    "transfer_timeout_seconds"),
                transfer_ready_seconds=_as_seconds(
                    raw.get("transfer_ready_timeout_seconds", 120.0),
                    "transfer_ready_timeout_seconds"),
                log_idle_seconds=_as_seconds(
                    raw.get("log_idle_seconds", 120.0), "log_idle_seconds"),
                cleanup_seconds=_as_seconds(
                    raw.get("cleanup_timeout_seconds", 120.0),
                    "cleanup_timeout_seconds"),
                orphan_seconds=_as_seconds(
                    raw.get("orphan_timeout_seconds", 600.0),
                    "orphan_timeout_seconds"),
            ),
            leases=LeaseSettings(
                duration_seconds=_as_positive_int(
                    raw.get("lease_duration_seconds", 30),
                    "lease_duration_seconds"),
                renew_seconds=_as_positive_int(
                    raw.get("lease_renew_seconds", 10),
                    "lease_renew_seconds"),
                acquire_timeout_seconds=_as_positive_int(
                    raw.get("lease_acquire_timeout_seconds", 75),
                    "lease_acquire_timeout_seconds"),
                reference_ttl_seconds=_as_positive_int(
                    raw.get("reference_ttl_seconds", 120),
                    "reference_ttl_seconds"),
                reference_renew_seconds=_as_positive_int(
                    raw.get("reference_renew_seconds", 30),
                    "reference_renew_seconds"),
                drain_timeout_seconds=_as_positive_int(
                    raw.get("drain_timeout_seconds", 120),
                    "drain_timeout_seconds"),
            ),
            egress_profile=self._opt_str(
                raw.get("egress_profile"), "egress_profile") or "deny",
            egress_profiles=_as_mapping(
                raw.get("egress_profiles", {}), "egress_profiles"),
            proxy_image=proxy_image,
            proxy_port=self._proxy_port(raw.get("proxy_port", 8080)),
            proxy_ready_timeout_seconds=_as_seconds(
                raw.get("proxy_ready_timeout_seconds", 120.0),
                "proxy_ready_timeout_seconds"),
            workspace_retention=_as_retention(
                raw.get("workspace_retention")),
            commit_archive=_as_bool(
                raw.get("commit_archive", False), "commit_archive"),
            labels=_as_labels(raw.get("labels", {}), "labels"),
        )

    @staticmethod
    def _kubeconfig_path(value: object) -> str | None:
        if value is None:
            return None
        return _as_str(value, "kubeconfig")

    @staticmethod
    def _kubeconfig_content(value: object) -> str | None:
        if value is None:
            return None
        return _as_str(value, "kubeconfig_content")

    @staticmethod
    def _opt_str(value: object, key: str) -> str | None:
        if value is None:
            return None
        return _as_str(value, key)

    @staticmethod
    def _proxy_port(value: object) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise BackendConfigurationError(
                "backend_config key 'proxy_port' must be an integer")
        if not (1 <= value <= 65535):
            raise BackendConfigurationError(
                "backend_config key 'proxy_port' must be 1..65535")
        return value

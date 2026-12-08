"""Closed ``backend_config`` schema for the Kubernetes backend.

``SettingsResolver`` reads only the explicit ``PluginConfig`` mapping and
returns an immutable :class:`KubernetesSettings`. Unknown keys, a second
kubeconfig source, a mutable image tag, or an invalid Kubernetes name fails
loudly before any cluster call.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from fabriek.plugin import BackendConfigurationError, JsonValue, PluginConfig

REQUIRED_KEYS = (
    "kubeconfig",
    "kubeconfig_content",
    "namespace",
    "storage_class",
    "image",
    "transfer_image",
)

OPTIONAL_KEYS = (
    "context",
    "workspace_size",
    "workspace_mount_path",
    "service_account",
    "image_pull_secrets",
    "resources",
    "timeouts",
    "egress_profile",
    "egress_profiles",
    "proxy_image",
    "proxy_port",
    "workspace_retention",
    "commit_archive",
    "run_scope",
    "labels",
)

KNOWN_KEYS = frozenset(REQUIRED_KEYS + OPTIONAL_KEYS)

_DIGEST_RE = re.compile(r"@sha256:[0-9a-f]{64}$")
_DNS1123_RE = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")
_LABEL_VALUE_RE = re.compile(r"^[A-Za-z0-9]([-A-Za-z0-9_.]*[A-Za-z0-9])?$")
_SIZE_RE = re.compile(r"^([0-9]+)(Ki|Mi|Gi|Ti)?$")

_SIZE_MULTIPLIERS = {"Ki": 1024, "Mi": 1024**2, "Gi": 1024**3, "Ti": 1024**4}
_BYTE_UNITS = ("Ki", "Mi", "Gi", "Ti")
_DEFAULT_MOUNT_PATH = "/workspace"


def parse_size(value: str) -> int:
    """Parse a positive Kubernetes quantity (``"2Gi"``) into bytes."""
    if not isinstance(value, str) or not value:
        raise BackendConfigurationError("workspace_size must be a non-empty string")
    match = _SIZE_RE.match(value.strip())
    if not match:
        raise BackendConfigurationError(
            f"workspace_size {value!r} is not a positive byte quantity "
            "(for example 2Gi)")
    amount = int(match.group(1))
    if amount <= 0:
        raise BackendConfigurationError(
            f"workspace_size {value!r} must be greater than zero")
    return amount * _SIZE_MULTIPLIERS.get(match.group(2) or "", 1)


def format_size(size_bytes: int) -> str:
    """Render a byte count as the smallest whole ``Ki``/``Mi``/``Gi`` unit."""
    if size_bytes <= 0:
        raise BackendConfigurationError("a workspace size must be positive")
    for unit in reversed(_BYTE_UNITS):
        multiplier = _SIZE_MULTIPLIERS[unit]
        if size_bytes % multiplier == 0:
            return f"{size_bytes // multiplier}{unit}"
    return str(size_bytes)


@dataclass(frozen=True)
class ResourceRequests:
    cpu_request: str = "500m"
    cpu_limit: str = "2"
    memory_request: str = "1Gi"
    memory_limit: str = "4Gi"


@dataclass(frozen=True)
class Timeouts:
    prepare_seconds: float = 1800.0
    job_seconds: float = 3600.0
    provision_seconds: float = 1800.0
    transfer_seconds: float = 1800.0
    log_idle_seconds: float = 120.0
    log_eof_grace_seconds: float = 30.0
    pod_start_seconds: float = 300.0
    proxy_ready_seconds: float = 180.0
    cleanup_seconds: float = 120.0
    orphan_seconds: float = 600.0
    api_seconds: float = 30.0


@dataclass(frozen=True)
class KubernetesSettings:
    namespace: str
    service_account: str
    image: str
    transfer_image: str
    storage_class: str
    kubeconfig_path: str | None = None
    kubeconfig_content: str | None = None
    workspace_size: str | None = None
    workspace_mount_path: str = _DEFAULT_MOUNT_PATH
    context: str | None = None
    image_pull_secrets: tuple[str, ...] = ()
    resources: ResourceRequests = field(default_factory=ResourceRequests)
    timeouts: Timeouts = field(default_factory=Timeouts)
    egress_profile: str = "deny"
    egress_profiles: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    proxy_image: str | None = None
    proxy_port: int = 8443
    workspace_retention: str = "delete"
    commit_archive: bool = False
    run_scope: str | None = None
    labels: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "egress_profiles", MappingProxyType(
            dict(self.egress_profiles)))
        object.__setattr__(self, "labels", MappingProxyType(dict(self.labels)))

    @property
    def kubeconfig_source(self) -> str | None:
        return self.kubeconfig_path or self.kubeconfig_content


def _require_string(config: Mapping[str, JsonValue], key: str) -> str:
    value = config.get(key)
    if not isinstance(value, str) or not value.strip():
        raise BackendConfigurationError(
            f"backend_config key {key!r} is required and must be a string")
    return value.strip()


def _validate_dns1123(value: str, *, key: str) -> str:
    if len(value) > 63 or not _DNS1123_RE.match(value):
        raise BackendConfigurationError(
            f"backend_config key {key!r} value {value!r} is not a valid "
            "lower-case DNS-1123 name")
    return value


def _validate_image(value: str, *, key: str) -> str:
    if not _DIGEST_RE.search(value):
        raise BackendConfigurationError(
            f"backend_config key {key!r} image {value!r} is not digest-pinned; "
            "use repository@sha256:<64 hex chars>")
    return value


def _as_str_tuple(value: JsonValue, *, key: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    if isinstance(value, (list, tuple)):
        items: list[str] = []
        for item in value:
            if not isinstance(item, str):
                raise BackendConfigurationError(
                    f"backend_config key {key!r} must contain strings")
            items.append(item)
        return tuple(items)
    raise BackendConfigurationError(
        f"backend_config key {key!r} must be a string or a list of strings")


def _parse_resources(value: JsonValue | None) -> ResourceRequests:
    defaults = ResourceRequests()
    if value is None:
        return defaults
    if not isinstance(value, Mapping):
        raise BackendConfigurationError("backend_config key 'resources' must be a mapping")
    allowed = {"cpu_request", "cpu_limit", "memory_request", "memory_limit"}
    unknown = set(value) - allowed
    if unknown:
        raise BackendConfigurationError(
            f"backend_config resources has unknown keys: {sorted(unknown)}")
    values = {key: str(value.get(key, getattr(defaults, key))) for key in allowed}
    return ResourceRequests(**values)


def _parse_timeouts(value: JsonValue | None) -> Timeouts:
    defaults = Timeouts()
    if value is None:
        return defaults
    if not isinstance(value, Mapping):
        raise BackendConfigurationError("backend_config key 'timeouts' must be a mapping")
    allowed = set(Timeouts().__dataclass_fields__)
    unknown = set(value) - allowed
    if unknown:
        raise BackendConfigurationError(
            f"backend_config timeouts has unknown keys: {sorted(unknown)}")
    parsed: dict[str, float] = {}
    for key in allowed:
        raw = value.get(key)
        if raw is None:
            continue
        if not isinstance(raw, (int, float)) or isinstance(raw, bool) or raw <= 0:
            raise BackendConfigurationError(
                f"backend_config timeout {key!r} must be a positive number")
        parsed[key] = float(raw)
    return Timeouts(**parsed)


def _parse_labels(value: JsonValue | None) -> dict[str, str]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise BackendConfigurationError("backend_config key 'labels' must be a mapping")
    labels: dict[str, str] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not isinstance(item, str):
            raise BackendConfigurationError("backend_config labels must map strings to strings")
        if len(item) > 63 or (item and not _LABEL_VALUE_RE.match(item)):
            raise BackendConfigurationError(
                f"backend_config label {key!r} value {item!r} is not a valid "
                "Kubernetes label value")
        labels[key] = item
    return labels


def _parse_egress_profiles(value: JsonValue | None) -> dict[str, tuple[str, ...]]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise BackendConfigurationError(
            "backend_config key 'egress_profiles' must be a mapping of "
            "profile name to target list")
    profiles: dict[str, tuple[str, ...]] = {}
    for name, targets in value.items():
        if not isinstance(name, str) or not name:
            raise BackendConfigurationError(
                "egress profile names must be non-empty strings")
        profiles[name] = _as_str_tuple(targets, key=f"egress_profiles.{name}")
    return profiles


class SettingsResolver:
    """Validate a ``PluginConfig`` into immutable ``KubernetesSettings``."""

    def resolve(self, config: PluginConfig | Mapping[str, JsonValue]) -> KubernetesSettings:
        mapping: Mapping[str, JsonValue] = config
        unknown = set(mapping) - KNOWN_KEYS
        if unknown:
            raise BackendConfigurationError(
                f"backend_config has unknown keys: {sorted(unknown)}")

        has_path = isinstance(mapping.get("kubeconfig"), str) and bool(
            mapping.get("kubeconfig"))
        has_content = isinstance(mapping.get("kubeconfig_content"), str) and bool(
            mapping.get("kubeconfig_content"))
        if has_path and has_content:
            raise BackendConfigurationError(
                "backend_config must supply exactly one of 'kubeconfig' or "
                "'kubeconfig_content', not both")
        if not has_path and not has_content:
            raise BackendConfigurationError(
                "backend_config requires 'kubeconfig' or 'kubeconfig_content'")

        namespace = _validate_dns1123(
            _require_string(mapping, "namespace"), key="namespace")
        storage_class = _validate_dns1123(
            _require_string(mapping, "storage_class"), key="storage_class")
        image = _validate_image(_require_string(mapping, "image"), key="image")
        transfer_image = _validate_image(
            _require_string(mapping, "transfer_image"), key="transfer_image")

        proxy_image = mapping.get("proxy_image")
        if proxy_image is not None:
            if not isinstance(proxy_image, str):
                raise BackendConfigurationError(
                    "backend_config key 'proxy_image' must be a string")
            _validate_image(proxy_image, key="proxy_image")
        else:
            proxy_image = None

        workspace_size = mapping.get("workspace_size")
        if workspace_size is not None:
            if not isinstance(workspace_size, str):
                raise BackendConfigurationError(
                    "backend_config key 'workspace_size' must be a string")
            parse_size(workspace_size)
        else:
            workspace_size = None

        mount_path = mapping.get("workspace_mount_path", _DEFAULT_MOUNT_PATH)
        if not isinstance(mount_path, str) or not mount_path.startswith("/"):
            raise BackendConfigurationError(
                "backend_config key 'workspace_mount_path' must be an "
                "absolute container path")

        service_account = mapping.get("service_account", "fabriek-runner")
        if not isinstance(service_account, str):
            raise BackendConfigurationError(
                "backend_config key 'service_account' must be a string")
        _validate_dns1123(service_account, key="service_account")

        context = mapping.get("context")
        if context is not None and not isinstance(context, str):
            raise BackendConfigurationError(
                "backend_config key 'context' must be a string")

        run_scope = mapping.get("run_scope")
        if run_scope is not None and not isinstance(run_scope, str):
            raise BackendConfigurationError(
                "backend_config key 'run_scope' must be a string")

        retention = mapping.get("workspace_retention", "delete")
        if retention not in ("preserve", "delete"):
            raise BackendConfigurationError(
                "backend_config key 'workspace_retention' must be "
                "'preserve' or 'delete'")

        commit_archive = mapping.get("commit_archive", False)
        if not isinstance(commit_archive, bool):
            raise BackendConfigurationError(
                "backend_config key 'commit_archive' must be a boolean")

        proxy_port = mapping.get("proxy_port", 8443)
        if not isinstance(proxy_port, int) or isinstance(proxy_port, bool) \
                or not (1 <= proxy_port <= 65535):
            raise BackendConfigurationError(
                "backend_config key 'proxy_port' must be an integer port")

        egress_profile = mapping.get("egress_profile", "deny")
        if not isinstance(egress_profile, str) or not egress_profile:
            raise BackendConfigurationError(
                "backend_config key 'egress_profile' must be a non-empty string")

        return KubernetesSettings(
            kubeconfig_path=(
                _require_string(mapping, "kubeconfig") if has_path else None),
            kubeconfig_content=(
                _require_string(mapping, "kubeconfig_content")
                if has_content else None),
            context=context,
            namespace=namespace,
            service_account=service_account,
            image=image,
            transfer_image=transfer_image,
            storage_class=storage_class,
            workspace_size=workspace_size,
            workspace_mount_path=mount_path,
            image_pull_secrets=_as_str_tuple(
                mapping.get("image_pull_secrets"), key="image_pull_secrets"),
            resources=_parse_resources(mapping.get("resources")),
            timeouts=_parse_timeouts(mapping.get("timeouts")),
            egress_profile=egress_profile,
            egress_profiles=_parse_egress_profiles(
                mapping.get("egress_profiles")),
            proxy_image=proxy_image,
            proxy_port=proxy_port,
            workspace_retention=retention,
            commit_archive=commit_archive,
            run_scope=run_scope,
            labels=_parse_labels(mapping.get("labels")),
        )

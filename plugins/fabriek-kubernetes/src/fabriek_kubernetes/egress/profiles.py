"""Named operator egress profiles.

Profiles are DNS names or public IP literals with optional ports. Raw CIDRs,
wildcards, schemes, paths, loopback, link-local, cluster-internal names, the
cloud metadata address, NAT64, 6to4, and Teredo are rejected.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
from collections.abc import Mapping
from dataclasses import dataclass

from fabriek.plugin import BackendConfigurationError, ExecutionRequest

from ..settings import KubernetesSettings

_METADATA_HOSTS = {"169.254.169.254", "metadata.google.internal",
                   "metadata", "instance-data"}
_CLUSTER_SUFFIXES = (".svc", ".svc.cluster.local", ".cluster.local")


@dataclass(frozen=True)
class EgressTarget:
    host: str
    port: int | None = None

    def render(self) -> str:
        return f"{self.host}:{self.port}" if self.port else self.host


@dataclass(frozen=True)
class EgressProfile:
    name: str
    targets: tuple[EgressTarget, ...]
    proxy_image: str
    proxy_port: int
    digest: str = ""

    def render_targets(self) -> tuple[str, ...]:
        return tuple(target.render() for target in self.targets)


def _reject(host: str) -> None:
    lowered = host.strip().lower()
    if not lowered:
        raise BackendConfigurationError("egress target host is empty")
    if "*" in lowered:
        raise BackendConfigurationError(
            f"egress target wildcard is forbidden: {host!r}")
    if "/" in lowered:
        raise BackendConfigurationError(
            f"egress target CIDR/scheme/path is forbidden: {host!r}")
    if lowered in _METADATA_HOSTS:
        raise BackendConfigurationError(
            f"egress target cloud metadata address is forbidden: {host!r}")
    if lowered.endswith(_CLUSTER_SUFFIXES) or lowered == "kubernetes.default":
        raise BackendConfigurationError(
            f"egress target cluster-internal name is forbidden: {host!r}")
    if lowered == "localhost" or lowered.endswith(".localhost"):
        raise BackendConfigurationError(
            f"egress target loopback name is forbidden: {host!r}")
    try:
        address = ipaddress.ip_address(lowered)
    except ValueError:
        return
    if (address.is_loopback or address.is_link_local
            or address.is_unspecified or address.is_private
            or address.is_multicast or address.is_reserved):
        raise BackendConfigurationError(
            f"egress target private range is forbidden: {host!r}")
    if address.version == 6:
        if address in ipaddress.ip_network("64:ff9b::/96"):
            raise BackendConfigurationError(
                f"egress target NAT64 range is forbidden: {host!r}")
        if address in ipaddress.ip_network("2002::/16"):
            raise BackendConfigurationError(
                f"egress target 6to4 range is forbidden: {host!r}")
        if address in ipaddress.ip_network("2001::/32"):
            raise BackendConfigurationError(
                f"egress target Teredo range is forbidden: {host!r}")


def _parse_target(value: object) -> EgressTarget:
    if isinstance(value, str):
        host, _, port = value.partition(":")
        if ":" in port or (port and not port.isdigit()):
            raise BackendConfigurationError(
                f"egress target is malformed: {value!r}")
        _reject(host)
        parsed_port = int(port) if port else None
        if parsed_port is not None and not (1 <= parsed_port <= 65535):
            raise BackendConfigurationError(
                f"egress target port is out of range: {value!r}")
        return EgressTarget(host=host.strip().lower(), port=parsed_port)
    if isinstance(value, Mapping):
        host = value.get("host")
        port = value.get("port")
        if not isinstance(host, str):
            raise BackendConfigurationError(
                "egress target must declare a string 'host'")
        _reject(host)
        if port is not None and (isinstance(port, bool)
                                 or not isinstance(port, int)
                                 or not (1 <= port <= 65535)):
            raise BackendConfigurationError(
                f"egress target port is invalid: {port!r}")
        return EgressTarget(host=host.strip().lower(), port=port)
    raise BackendConfigurationError(
        "egress target must be a 'host[:port]' string or an object")


def _digest(name: str, targets: tuple[EgressTarget, ...],
            proxy_image: str, proxy_port: int) -> str:
    payload = json.dumps({
        "name": name,
        "targets": sorted(target.render() for target in targets),
        "proxy_image": proxy_image,
        "proxy_port": proxy_port,
    }, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


class EgressProfileCatalog:
    def __init__(self, profiles: Mapping[str, EgressProfile]) -> None:
        self._profiles = dict(profiles)

    @classmethod
    def from_settings(cls, settings: KubernetesSettings) -> "EgressProfileCatalog":
        profiles: dict[str, EgressProfile] = {}
        raw_profiles = settings.egress_profiles or {}
        proxy_image = settings.proxy_image or settings.image
        for name, spec in raw_profiles.items():
            if not isinstance(spec, Mapping):
                raise BackendConfigurationError(
                    f"egress profile {name!r} must be a mapping")
            raw_targets = spec.get("targets", [])
            if not isinstance(raw_targets, (list, tuple)):
                raise BackendConfigurationError(
                    f"egress profile {name!r} targets must be a list")
            targets = tuple(_parse_target(item) for item in raw_targets)
            port = spec.get("proxy_port", settings.proxy_port)
            image = spec.get("proxy_image", proxy_image)
            profiles[str(name)] = EgressProfile(
                name=str(name), targets=targets, proxy_image=image,
                proxy_port=int(port),
                digest=_digest(str(name), targets, image, int(port)))
        profiles.setdefault("deny", EgressProfile(
            name="deny", targets=(), proxy_image=proxy_image,
            proxy_port=settings.proxy_port,
            digest=_digest("deny", (), proxy_image, settings.proxy_port)))
        return cls(profiles)

    def get(self, name: str) -> EgressProfile:
        try:
            return self._profiles[name]
        except KeyError as exc:
            raise BackendConfigurationError(
                f"unknown egress profile {name!r}; configured: "
                + ", ".join(sorted(self._profiles))) from exc

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._profiles))

    def resolve_for_request(self, request: ExecutionRequest,
                            default_name: str) -> EgressProfile:
        profile = self.get(default_name)
        requested = getattr(request, "egress", None)
        if requested and requested != default_name:
            raise BackendConfigurationError(
                f"step egress profile {requested!r} does not match the run "
                f"profile {default_name!r}")
        return profile

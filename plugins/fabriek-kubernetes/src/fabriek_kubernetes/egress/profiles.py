"""Named operator egress profiles.

Profiles are DNS names or public IP literals with optional ports. Raw CIDRs,
wildcards, schemes, paths, loopback, link-local, cluster-internal names, the
cloud metadata address, NAT64, 6to4, and Teredo are rejected.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass

from fabriek.plugin import BackendConfigurationError, ExecutionRequest

from ..settings import KubernetesSettings, validate_image

_METADATA_HOSTS = {"169.254.169.254", "metadata.google.internal",
                   "metadata", "instance-data"}
_CLUSTER_SUFFIXES = (".svc", ".svc.cluster.local", ".cluster.local")
_DNS_LABEL_RE = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")
_NUMERIC_HOST_PART_RE = re.compile(r"^(?:0[xX][0-9a-fA-F]+|[0-9]+)$")
_RESERVED_POLICIES = frozenset({"browser"})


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
    proxy_image: str | None
    proxy_port: int
    digest: str = ""

    @property
    def requires_proxy(self) -> bool:
        return bool(self.targets)

    def render_targets(self) -> tuple[str, ...]:
        return tuple(target.render() for target in self.targets)

    def render_policy(self) -> dict:
        return {
            "class": "allowlist",
            "public_addresses_only": True,
            "targets": [
                {"host": target.host, "port": target.port}
                for target in self.targets
            ],
        }


@dataclass(frozen=True)
class StepEgress:
    profile: EgressProfile
    inject_proxy: bool = False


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
    if _alternate_numeric_ipv4(lowered):
        raise BackendConfigurationError(
            f"egress target alternate numeric address is forbidden: {host!r}")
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


def _alternate_numeric_ipv4(host: str) -> bool:
    """True for numeric IPv4 spellings that ``ipaddress`` does not parse.

    ``inet_aton`` and the resolver accept forms such as ``2130706433``,
    ``0xA9FEA9FE``, ``127.1``, and ``0177.0.0.1`` as IPv4 addresses, but
    ``ipaddress.ip_address`` rejects them, so they would otherwise pass as
    hostnames and bypass the forbidden-range check.
    """
    parts = host.split(".")
    if not all(_NUMERIC_HOST_PART_RE.match(part) for part in parts):
        return False
    try:
        ipaddress.IPv4Address(host)
    except ValueError:
        return True
    return False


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
        for raw_name, spec in raw_profiles.items():
            name = str(raw_name)
            _validate_name(name)
            if not isinstance(spec, Mapping):
                raise BackendConfigurationError(
                    f"egress profile {name!r} must be a mapping")
            raw_targets = spec.get("targets", [])
            if not isinstance(raw_targets, (list, tuple)):
                raise BackendConfigurationError(
                    f"egress profile {name!r} targets must be a list")
            targets = tuple(_parse_target(item) for item in raw_targets)
            port = int(spec.get("proxy_port", settings.proxy_port))
            if name == "deny":
                if targets:
                    raise BackendConfigurationError(
                        "egress profile 'deny' is reserved and must have no "
                        "targets")
                profiles["deny"] = EgressProfile(
                    name="deny", targets=(), proxy_image=None,
                    proxy_port=port, digest="")
                continue
            override = spec.get("proxy_image")
            image = override if override is not None else settings.proxy_image
            if image is not None:
                image = validate_image(
                    image, key=f"egress_profiles.{name}.proxy_image")
            if targets and image is None:
                raise BackendConfigurationError(
                    f"egress profile {name!r} has targets and requires a "
                    "digest-pinned 'proxy_image'")
            profiles[name] = EgressProfile(
                name=name, targets=targets, proxy_image=image,
                proxy_port=port,
                digest=_digest(name, targets, image or "", port))
        profiles.setdefault("deny", EgressProfile(
            name="deny", targets=(), proxy_image=None,
            proxy_port=settings.proxy_port, digest=""))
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

    def run_egress(self, default_name: str) -> StepEgress:
        profile = self.get(default_name)
        return StepEgress(profile=profile,
                          inject_proxy=profile.requires_proxy)

    def resolve_for_request(self, request: ExecutionRequest,
                            default_name: str) -> StepEgress:
        profile = self.get(default_name)
        requested = getattr(request, "egress", None)
        if requested is None:
            return StepEgress(profile=profile, inject_proxy=False)
        if not isinstance(requested, str):
            raise BackendConfigurationError(
                "step egress must be a comma-separated host[:port] string")
        text = requested.strip()
        if not text:
            return StepEgress(profile=profile, inject_proxy=False)
        lowered = text.lower()
        if lowered == "deny":
            return StepEgress(profile=profile, inject_proxy=False)
        if lowered in _RESERVED_POLICIES:
            raise BackendConfigurationError(
                f"step egress {text!r} names the reserved browser policy, "
                "which this backend does not support")
        if text in self._profiles and text != profile.name:
            raise BackendConfigurationError(
                f"step egress profile {text!r} does not match the run "
                f"profile {profile.name!r}")
        targets = tuple(_parse_target(part.strip())
                        for part in text.split(",") if part.strip())
        if not targets:
            return StepEgress(profile=profile, inject_proxy=False)
        for target in targets:
            if not _covered(target, profile.targets):
                raise BackendConfigurationError(
                    f"step egress target {target.render()!r} is not allowed "
                    f"by the run profile {profile.name!r}")
        return StepEgress(profile=profile, inject_proxy=True)


def _validate_name(name: str) -> None:
    if (len(name) > 63 or not _DNS_LABEL_RE.match(name)):
        raise BackendConfigurationError(
            f"egress profile name {name!r} must be a lowercase DNS-1123 "
            "label of at most 63 characters")
    if name in _RESERVED_POLICIES:
        raise BackendConfigurationError(
            f"egress profile {name!r} is reserved: the browser policy is not "
            "supported by this backend")


def _covered(requested: EgressTarget,
             targets: tuple[EgressTarget, ...]) -> bool:
    for target in targets:
        if target.host != requested.host:
            continue
        if requested.port is None:
            if target.port is None:
                return True
            continue
        if target.port is None or target.port == requested.port:
            return True
    return False

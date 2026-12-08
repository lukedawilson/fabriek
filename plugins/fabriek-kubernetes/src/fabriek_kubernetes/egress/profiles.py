"""Named operator egress profiles.

Pipeline input selects a profile name only. Each profile is a strict list of
DNS names or public IP literals with optional ports; raw CIDRs, wildcards,
loopback, link-local, cluster-internal names, the cloud metadata address,
NAT64, 6to4, and Teredo ranges are rejected.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass

from fabriek.plugin import (
    BackendConfigurationError,
    ExecutionRequest,
)

from ..settings import KubernetesSettings

_HOST_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_CLUSTER_SUFFIXES = (".svc", ".svc.cluster.local", ".cluster.local", ".local",
                     ".internal")
_METADATA_IPS = {ipaddress.ip_address("169.254.169.254"),
                 ipaddress.ip_address("fd00:ec2::254")}
_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_SIX_TO_FOUR = ipaddress.ip_network("2002::/16")
_TEREDO = ipaddress.ip_network("2001::/32")


@dataclass(frozen=True)
class EgressTarget:
    host: str
    port: int | None = None


@dataclass(frozen=True)
class EgressProfile:
    name: str
    targets: tuple[EgressTarget, ...]
    digest: str
    proxy_image: str
    proxy_port: int

    @property
    def label_value(self) -> str:
        """A Kubernetes-label-sized value (labels cap at 63 characters)."""
        return self.digest[:32]


def _reject(target: str, reason: str) -> None:
    raise BackendConfigurationError(
        f"egress target {target!r} is not allowed: {reason}")


def _split_host_port(spec: str) -> tuple[str, str | None]:
    """Split a DNS name, IPv4 literal, or IPv6 literal from an optional port."""
    if spec.startswith("["):
        end = spec.find("]")
        if end < 0:
            _reject(spec, "an IPv6 literal must close its bracket")
        host = spec[1:end]
        rest = spec[end + 1:]
        if rest and not rest.startswith(":"):
            _reject(spec, "unexpected text after the IPv6 bracket")
        return host, rest[1:] if rest else None
    if spec.count(":") > 1:
        return spec, None
    host, sep, port_text = spec.partition(":")
    return host, port_text if sep else None


def _parse_target(spec: str) -> EgressTarget:
    if not isinstance(spec, str) or not spec:
        raise BackendConfigurationError("egress targets must be non-empty strings")
    if "://" in spec or "/" in spec:
        _reject(spec, "schemes, paths, and CIDR blocks are not allowed")
    if "*" in spec:
        _reject(spec, "wildcards are not allowed")
    host, port_text = _split_host_port(spec)
    port: int | None = None
    if port_text is not None:
        if not port_text.isdigit() or not (1 <= int(port_text) <= 65535):
            raise BackendConfigurationError(
                f"egress target {spec!r} has an invalid port")
        port = int(port_text)
    if not host:
        _reject(spec, "the host is empty")
    lowered = host.lower()
    try:
        address = ipaddress.ip_address(lowered)
    except ValueError:
        address = None
        if not _HOST_RE.match(lowered):
            _reject(spec, "not a DNS name or IP literal")
        if lowered == "localhost":
            _reject(spec, "loopback is not allowed")
        if lowered in ("kubernetes", "kubernetes.default") or lowered.endswith(
                _CLUSTER_SUFFIXES):
            _reject(spec, "cluster-internal names are not allowed")
    if address is not None:
        if address.is_loopback:
            _reject(spec, "loopback is not allowed")
        if address.is_link_local:
            _reject(spec, "link-local is not allowed")
        if address.is_private:
            _reject(spec, "private addresses are not allowed")
        if address.is_multicast:
            _reject(spec, "multicast addresses are not allowed")
        if address.is_unspecified:
            _reject(spec, "unspecified addresses are not allowed")
        if not address.is_global:
            _reject(spec, "non-global addresses are not allowed")
        if address in _METADATA_IPS:
            _reject(spec, "the cloud metadata address is not allowed")
        if address.version == 6:
            if address in _NAT64:
                _reject(spec, "NAT64 is not allowed")
            if address in _SIX_TO_FOUR:
                _reject(spec, "6to4 is not allowed")
            if address in _TEREDO:
                _reject(spec, "Teredo is not allowed")
    return EgressTarget(host=lowered, port=port)


def profile_digest(name: str, targets: tuple[EgressTarget, ...], *,
                   proxy_image: str = "",
                   proxy_port: int | None = None) -> str:
    canonical = json.dumps(
        {"name": name,
         "targets": [[target.host, target.port] for target in targets],
         "proxy_image": proxy_image,
         "proxy_port": proxy_port},
        sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class EgressProfileCatalog:
    def __init__(self, profiles: Mapping[str, EgressProfile],
                 default_name: str) -> None:
        self._profiles = dict(profiles)
        self._default_name = default_name

    @classmethod
    def from_settings(cls, settings: KubernetesSettings) -> "EgressProfileCatalog":
        profiles: dict[str, EgressProfile] = {}
        for name, specs in settings.egress_profiles.items():
            targets = tuple(_parse_target(spec) for spec in specs)
            if targets:
                ensure_trusted_proxy_image(settings)
            profiles[name] = EgressProfile(
                name=name,
                targets=targets,
                digest=profile_digest(
                    name, targets,
                    proxy_image=settings.proxy_image or "",
                    proxy_port=settings.proxy_port),
                proxy_image=settings.proxy_image or "",
                proxy_port=settings.proxy_port,
            )
        if "deny" not in profiles:
            profiles["deny"] = EgressProfile(
                name="deny", targets=(),
                digest=profile_digest(
                    "deny", (),
                    proxy_image=settings.proxy_image or "",
                    proxy_port=settings.proxy_port),
                proxy_image=settings.proxy_image or "",
                proxy_port=settings.proxy_port)
        return cls(profiles, settings.egress_profile)

    def get(self, name: str) -> EgressProfile:
        profile = self._profiles.get(name)
        if profile is None:
            raise BackendConfigurationError(
                f"egress profile {name!r} is not configured")
        return profile

    def default(self) -> EgressProfile:
        return self.get(self._default_name)

    def resolve_for_request(self, request: ExecutionRequest,
                            default_name: str | None = None) -> EgressProfile:
        """Return the run-wide profile, failing on a step mismatch.

        Fabriek core renders a step's egress as a comma-joined target spec, not
        a profile name, so a request value is accepted in either form. The run
        has one per-run NetworkPolicy selected at ``prepare``; a step whose
        declared egress facts do not match that profile fails loudly instead of
        silently widening or narrowing the run.
        """
        default = self.get(default_name or self._default_name)
        requested = request.egress
        if not requested:
            return default
        text = requested.strip()
        if text in self._profiles:
            if text != default.name:
                raise BackendConfigurationError(
                    f"step selected egress profile {text!r}, but the run "
                    f"selected {default.name!r}; the run profile is run-wide")
            return default
        if text in ("deny", "browser"):
            if default.name == text or (text == "deny" and not default.targets):
                return default
            raise BackendConfigurationError(
                f"step requested egress class {text!r}, but the run selected "
                f"profile {default.name!r} with a different target set")
        try:
            requested_targets = tuple(
                _parse_target(part.strip()) for part in text.split(",")
                if part.strip())
        except BackendConfigurationError:
            requested_targets = ()
        if requested_targets and set(requested_targets) == set(default.targets):
            return default
        raise BackendConfigurationError(
            "a step cannot supply a raw target list that differs from the "
            f"selected run profile {default.name!r}; configure an operator "
            "profile and select it run-wide")

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._profiles))


def ensure_trusted_proxy_image(settings: KubernetesSettings) -> None:
    if not settings.proxy_image:
        raise BackendConfigurationError(
            "an egress profile with targets requires the digest-pinned "
            "proxy_image to be configured")

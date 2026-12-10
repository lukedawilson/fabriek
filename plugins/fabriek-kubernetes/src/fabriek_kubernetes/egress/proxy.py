"""Profile-scoped trusted egress proxy installation and pruning."""

from __future__ import annotations

import time
from dataclasses import dataclass

from fabriek.plugin import BackendExecutionError

from ..cluster.gateway import ClusterGateway
from ..identity import ResourceIdentity
from ..manifests import ManifestRenderer
from ..settings import KubernetesSettings
from .profiles import EgressProfile


@dataclass(frozen=True)
class EgressProxyHandle:
    deployment: str
    service: str
    config_map: str
    namespace: str
    profile_digest: str


def _is_live(reference) -> bool:
    try:
        expires = int(reference.data.get("expiresAt", "0"))
    except (TypeError, ValueError):
        return False
    return (expires > int(time.time())
            and reference.data.get("state") != "deleted")


class EgressProxyInstaller:
    def __init__(self, gateway: ClusterGateway,
                 settings: KubernetesSettings,
                 identity: ResourceIdentity,
                 renderer: ManifestRenderer | None = None) -> None:
        self._gateway = gateway
        self._settings = settings
        self._identity = identity
        self._renderer = renderer or ManifestRenderer()

    def _stack_name(self, profile: EgressProfile) -> str:
        return f"fk-proxy-{profile.digest}"

    def ensure(self, profile: EgressProfile) -> EgressProxyHandle:
        self.check_generation(profile)
        name = self._stack_name(profile)
        self._gateway.apply_config_map(
            self._renderer.proxy_config_map(profile, self._settings,
                                            self._identity))
        self._gateway.apply_deployment(
            self._renderer.proxy_deployment(profile, self._settings,
                                            self._identity))
        self._gateway.apply_service(
            self._renderer.proxy_service(profile, self._settings,
                                         self._identity))
        return EgressProxyHandle(
            deployment=name, service=name, config_map=name,
            namespace=self._identity.namespace, profile_digest=profile.digest)

    def check_generation(self, profile: EgressProfile) -> None:
        selector = ("fabriek.io/role=run-reference,"
                    f"fabriek.io/profile={profile.name}")
        for reference in self._gateway.list_config_maps(
                self._identity.namespace, selector):
            if not _is_live(reference):
                continue
            generation = reference.data.get("profileGeneration")
            if generation and generation != profile.digest:
                raise BackendExecutionError(
                    f"egress profile {profile.name!r} changed generation "
                    "while a live run uses the current stack; retry after "
                    "that run finishes")

    def health(self, profile: EgressProfile) -> bool:
        return True

    def live_profile_names(self) -> set[str]:
        names: set[str] = set()
        for reference in self._gateway.list_config_maps(
                self._identity.namespace, "fabriek.io/role=run-reference"):
            if _is_live(reference):
                label = reference.data.get("profileLabel")
                if label:
                    names.add(label)
        return names

    def prune(self) -> tuple[str, ...]:
        namespace = self._identity.namespace
        # A held run Lease means a run is in flight even if its reference is
        # momentarily missing; keep every profile stack in that case. The
        # profile Lease carries no run label, so it never self-matches here.
        if [lease for lease in self._gateway.list_leases(namespace, "")
                if lease.labels.get("fabriek.io/role") != "profile-lease"]:
            return ()
        live = self.live_profile_names()
        pruned: list[str] = []
        for deployment in self._gateway.list_deployments(
                namespace, "fabriek.io/role=egress-proxy"):
            labels = dict(deployment.labels)
            profile_name = labels.get("fabriek.io/profile-name")
            digest = labels.get("fabriek.io/profile")
            if profile_name and profile_name in live:
                continue
            if not digest:
                continue
            stack = f"fk-proxy-{digest}"
            self._gateway.delete_config_map(stack, namespace)
            self._gateway.delete_service(stack, namespace)
            self._gateway.delete_deployment(deployment.name, namespace)
            pruned.append(profile_name or digest)
        return tuple(pruned)

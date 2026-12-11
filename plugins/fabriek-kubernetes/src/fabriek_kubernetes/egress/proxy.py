"""Profile-scoped trusted egress proxy installation and pruning."""

from __future__ import annotations

import contextlib
import time
import warnings
from dataclasses import dataclass
from typing import Callable

from fabriek.plugin import BackendConfigurationError, BackendTimeoutError

from ..cluster.gateway import ClusterGateway
from ..concurrency.lease import lease_live
from ..identity import ResourceIdentity
from ..manifests import ManifestRenderer
from ..settings import KubernetesSettings
from .profiles import EgressProfile

_POLL_SECONDS = 0.02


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


def _warn(message: str) -> None:
    warnings.warn(message, RuntimeWarning, stacklevel=3)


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
        self._gateway.apply_network_policy(
            self._renderer.proxy_network_policy(profile, self._settings,
                                                self._identity))
        self.wait_ready(profile)
        return EgressProxyHandle(
            deployment=name, service=name, config_map=name,
            namespace=self._identity.namespace, profile_digest=profile.digest)

    def wait_ready(self, profile: EgressProfile) -> None:
        """Wait for the current Deployment generation to serve the port."""
        name = self._stack_name(profile)
        deadline = time.monotonic() + self._settings.proxy_ready_timeout_seconds
        while True:
            status = self._gateway.get_deployment_status(
                self._identity.namespace, name)
            if (status is not None
                    and status.observed_generation >= status.generation
                    and status.updated_replicas >= 1
                    and status.available_replicas >= 1):
                return
            if time.monotonic() >= deadline:
                raise BackendTimeoutError(
                    f"egress proxy Deployment {name!r} did not become ready "
                    f"within {self._settings.proxy_ready_timeout_seconds:g}s")
            time.sleep(_POLL_SECONDS)

    def check_generation(self, profile: EgressProfile,
                         reference: object | None = None) -> None:
        selector = ("fabriek.io/role=run-reference,"
                    f"fabriek.io/profile={profile.name}")
        for live in self._gateway.list_config_maps(
                self._identity.namespace, selector):
            if not _is_live(live):
                continue
            generation = live.data.get("profileGeneration")
            if generation and generation != profile.digest:
                raise BackendConfigurationError(
                    f"egress profile {profile.name!r} changed generation "
                    "while a live run uses the current stack; retry after "
                    "that run finishes")

    def live_profile_names(self) -> set[str]:
        names: set[str] = set()
        for reference in self._gateway.list_config_maps(
                self._identity.namespace, "fabriek.io/role=run-reference"):
            if _is_live(reference):
                label = reference.data.get("profileLabel")
                if label:
                    names.add(label)
        return names

    def prune(self, hold: Callable[[str], object] | None = None
              ) -> tuple[str, ...]:
        namespace = self._identity.namespace
        candidates = self._collect_candidates(namespace)
        pruned: list[str] = []
        for stack_name in sorted(candidates):
            candidate = candidates[stack_name]
            context = hold(candidate["profile_name"]) if hold else \
                contextlib.nullcontext(None)
            with context as handle:
                if handle is not None:
                    handle.assert_live()
                if not self._candidate_clear(candidate, handle):
                    continue
                for kind in ("config_map", "service", "deployment",
                             "network_policy"):
                    resource = candidate["kinds"].get(kind)
                    if resource is None:
                        continue
                    if handle is not None:
                        handle.assert_live()
                    if kind == "config_map":
                        self._gateway.delete_config_map(resource, namespace)
                    elif kind == "service":
                        self._gateway.delete_service(resource, namespace)
                    elif kind == "deployment":
                        self._gateway.delete_deployment(resource, namespace)
                    else:
                        self._gateway.delete_network_policy(
                            resource, namespace)
                pruned.append(candidate["profile_name"])
        return tuple(pruned)

    def _collect_candidates(self, namespace: str) -> dict[str, dict]:
        candidates: dict[str, dict] = {}
        for kind, items in (
                ("config_map", self._gateway.list_config_maps(
                    namespace, "fabriek.io/role=egress-proxy")),
                ("service", self._gateway.list_services(
                    namespace, "fabriek.io/role=egress-proxy")),
                ("deployment", self._gateway.list_deployments(
                    namespace, "fabriek.io/role=egress-proxy")),
                ("network_policy", self._gateway.list_network_policies(
                    namespace, "fabriek.io/role=egress-proxy")),
        ):
            for state in items:
                self._add_candidate(candidates, kind, state)
        return candidates

    def _add_candidate(self, candidates: dict[str, dict], kind: str,
                       state) -> None:
        labels = dict(state.labels)
        profile_name = labels.get("fabriek.io/profile-name")
        digest = labels.get("fabriek.io/profile")
        name = state.name
        if not profile_name:
            _warn(f"skipping egress stack resource {name!r} without "
                  "fabriek.io/profile-name")
            return
        expected = name[len("fk-proxy-"):] if name.startswith("fk-proxy-") \
            else None
        if not digest or digest != expected:
            _warn(f"skipping egress stack resource {name!r}: its "
                  "fabriek.io/profile digest does not match the stack name")
            return
        candidate = candidates.setdefault(name, {
            "profile_name": profile_name, "digest": digest, "kinds": {}})
        if candidate["profile_name"] != profile_name:
            _warn(f"skipping egress stack resource {name!r}: conflicting "
                  "fabriek.io/profile-name labels")
            return
        candidate["kinds"][kind] = name

    def _candidate_clear(self, candidate: dict, handle) -> bool:
        namespace = self._identity.namespace
        profile_name = candidate["profile_name"]
        if profile_name in self.live_profile_names():
            return False
        now = time.time()
        for lease in self._gateway.list_leases(namespace, "fabriek.io/run"):
            if not lease_live(lease, self._settings.leases, now):
                continue
            label = lease.labels.get("fabriek.io/profile")
            if not label or label == profile_name:
                return False
        for state in self._gateway.list_by_role(
                namespace, "fabriek.io/run", "job"):
            job = self._gateway.get_job(state.name, namespace)
            if job is None or job.succeeded or job.failed:
                continue
            label = dict(state.labels).get("fabriek.io/profile")
            if not label:
                _warn("preserving every egress stack: an unfinished Job "
                      "carries fabriek.io/run without fabriek.io/profile")
                return False
            if label == profile_name:
                return False
        return True

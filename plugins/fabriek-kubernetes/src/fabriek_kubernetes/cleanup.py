"""Close-path cleanup with the preservation gate.

Deletion runs only when the workspace may be discarded: no Job has started, a
successful export followed the last change, or the operator abandoned it.
Preservation is a successful safety outcome, not a cleanup failure. Workload
resources are deleted before isolation and storage, and a workload failure
stops the teardown before the NetworkPolicy and PVC.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from fabriek.plugin import BackendCleanupError

from . import teardown
from .cluster.gateway import ClusterGateway
from .identity import ResourceIdentity
from .settings import KubernetesSettings
from .workspace.volume import RunVolume

_POD_ROLES = ("step", "provision", "transfer")
_JOB_ROLES = ("step", "provision")


@dataclass(frozen=True)
class CleanupPlan:
    delete: tuple[str, ...] = ()
    preserve: tuple[str, ...] = ()
    reasons: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class CleanupReport:
    deleted: tuple[str, ...] = ()
    preserved: tuple[str, ...] = ()
    failures: dict[str, str] = field(default_factory=dict)


class CleanupCoordinator:
    def __init__(self, gateway: ClusterGateway, identity: ResourceIdentity,
                 volume: RunVolume, settings: KubernetesSettings) -> None:
        self._gateway = gateway
        self._identity = identity
        self._volume = volume
        self._settings = settings

    def _resources(self) -> tuple[list[str], list[str], list[str]]:
        namespace = self._settings.namespace
        jobs: list[str] = []
        pods: list[str] = []
        for role in _JOB_ROLES:
            jobs.extend(job.name for job in self._gateway.list_jobs(
                namespace, self._identity.selector(role=role)))
        for role in _POD_ROLES:
            pods.extend(pod.name for pod in self._gateway.list_pods(
                namespace, self._identity.selector(role=role)))
        secrets = [item.name for item in self._gateway.list_by_role(
            namespace, self._identity.selector(), "secret")]
        return jobs, pods, secrets

    def _pod_selectors(self) -> list[str]:
        return [self._identity.selector(role=role) for role in _POD_ROLES]

    def plan(self, *, job_started: bool, export_completed: bool,
             abandoned: bool) -> CleanupPlan:
        jobs, pods, secrets = self._resources()
        resources = [
            *jobs,
            *pods,
            *secrets,
            self._identity.name("netpol"),
            self._volume.pvc_name,
        ]
        delete_allowed = (
            not job_started or export_completed or abandoned)
        reason = (
            "no Job started"
            if not job_started else
            "a successful export followed the last change"
            if export_completed else
            "abandoned" if abandoned else
            "the workspace may hold unique changes")
        if delete_allowed:
            return CleanupPlan(delete=tuple(resources),
                               reasons={resource: reason for resource in resources})
        return CleanupPlan(preserve=tuple(resources),
                           reasons={resource: reason for resource in resources})

    def execute(self, plan: CleanupPlan) -> CleanupReport:
        if plan.preserve:
            return CleanupReport(preserved=plan.preserve)
        namespace = self._settings.namespace
        budget = self._settings.timeouts.cleanup_seconds
        deadline = time.monotonic() + budget
        deleted: list[str] = []
        failures: dict[str, str] = {}

        def _remaining() -> float:
            return deadline - time.monotonic()

        def _step(name: str, action, *args) -> bool:
            remaining = _remaining()
            if remaining <= 0:
                failures[name] = "cleanup deadline exceeded"
                return False
            per_call = min(remaining, self._settings.timeouts.api_seconds)
            try:
                action(*args, timeout=per_call)
            except Exception as exc:
                failures[name] = str(exc)
                return False
            deleted.append(name)
            return True

        jobs, _pods, _secrets = self._resources()
        for job in jobs:
            _step(job, self._gateway.delete_job, job, namespace)
        _jobs, pods, _secrets = self._resources()
        for pod in pods:
            _step(pod, self._gateway.delete_pod, pod, namespace)
        remaining = teardown.wait_for_pods_absent(
            self._gateway, namespace, self._pod_selectors(), deadline,
            call_timeout=self._settings.timeouts.api_seconds)
        if remaining:
            raise BackendCleanupError(
                "workload pods did not terminate before the cleanup "
                "deadline; preserving the Secrets, NetworkPolicy, and PVC")
        _jobs, _pods, secrets = self._resources()
        for secret in secrets:
            _step(secret, self._gateway.delete_secret, secret, namespace)
        if failures:
            detail = "; ".join(f"{name}: {reason}"
                               for name, reason in sorted(failures.items()))
            raise BackendCleanupError(
                f"workload teardown failed for {detail}; preserving the "
                "NetworkPolicy and PVC")
        netpol = self._identity.name("netpol")
        _step(netpol, self._gateway.delete_network_policy, netpol, namespace)
        if failures:
            detail = "; ".join(f"{name}: {reason}"
                               for name, reason in sorted(failures.items()))
            raise BackendCleanupError(
                f"isolation teardown failed for {detail}; preserving the PVC")
        if self._volume.pvc_name in plan.delete:
            _step(self._volume.pvc_name, self._volume.delete)
        if failures:
            detail = "; ".join(f"{name}: {reason}"
                               for name, reason in sorted(failures.items()))
            raise BackendCleanupError(f"cleanup failed for {detail}")
        return CleanupReport(deleted=tuple(deleted))

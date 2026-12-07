"""Close-path cleanup with the preservation gate.

Deletion runs only when the workspace may be discarded: no Job has started, a
successful export followed the last change, or the operator abandoned it.
Preservation is a successful safety outcome, not a cleanup failure.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from fabriek.plugin import BackendCleanupError

from .cluster.gateway import ClusterGateway
from .identity import ResourceIdentity
from .settings import KubernetesSettings
from .workspace.volume import RunVolume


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
        for role in ("step", "provision"):
            jobs.extend(job.name for job in self._gateway.list_jobs(
                namespace, self._identity.selector(role=role)))
        for role in ("step", "provision", "transfer"):
            pods.extend(pod.name for pod in self._gateway.list_pods(
                namespace, self._identity.selector(role=role)))
        secrets = [item.name for item in self._gateway.list_by_role(
            namespace, self._identity.selector(), "secret")]
        return jobs, pods, secrets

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
        deleted: list[str] = []
        failures: dict[str, str] = {}
        jobs, pods, secrets = self._resources()
        namespace = self._settings.namespace
        for job in jobs:
            self._deleting(job, namespace, deleted, failures,
                           self._gateway.delete_job)
        for pod in pods:
            self._deleting(pod, namespace, deleted, failures,
                           self._gateway.delete_pod)
        for secret in secrets:
            self._deleting(secret, namespace, deleted, failures,
                           self._gateway.delete_secret)
        self._deleting(self._identity.name("netpol"), namespace, deleted,
                       failures, self._gateway.delete_network_policy)
        if self._volume.pvc_name in plan.delete:
            try:
                self._volume.delete()
                deleted.append(self._volume.pvc_name)
            except Exception as exc:
                failures[self._volume.pvc_name] = str(exc)
        if failures:
            detail = "; ".join(f"{name}: {reason}"
                               for name, reason in sorted(failures.items()))
            raise BackendCleanupError(f"cleanup failed for {detail}")
        return CleanupReport(deleted=tuple(deleted))

    @staticmethod
    def _deleting(name: str, namespace: str, deleted: list[str],
                  failures: dict[str, str], delete) -> None:
        try:
            delete(name, namespace)
        except Exception as exc:
            failures[name] = str(exc)
        else:
            deleted.append(name)

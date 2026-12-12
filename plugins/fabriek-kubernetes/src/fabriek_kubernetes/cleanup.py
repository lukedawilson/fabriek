"""Close-time cleanup planning and execution.

Deletion is allowed only when no Job has started, a successful export followed
the last change, or explicit abandonment was recorded. Otherwise the entire run
resource set is preserved. Failures aggregate into one BackendCleanupError.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from fabriek.plugin import BackendCleanupError, BackendConfigurationError

from .concurrency.maintenance import Fence
from .cluster.gateway import ClusterGateway
from .errors import LeaseLostError
from .identity import ResourceIdentity
from .settings import KubernetesSettings
from .workspace.volume import RunVolume


@dataclass(frozen=True)
class CleanupPlan:
    delete: tuple[str, ...] = ()
    preserve: tuple[str, ...] = ()
    reasons: Mapping[str, str] = field(
        default_factory=lambda: MappingProxyType({}))


@dataclass(frozen=True)
class CleanupReport:
    deleted: tuple[str, ...] = ()
    preserved: tuple[str, ...] = ()
    failures: Mapping[str, str] = field(
        default_factory=lambda: MappingProxyType({}))


class CleanupCoordinator:
    def __init__(self, gateway: ClusterGateway,
                 identity: ResourceIdentity,
                 volume: RunVolume,
                 settings: KubernetesSettings,
                 logs=None,
                 fence: Fence | None = None) -> None:
        self._gateway = gateway
        self._identity = identity
        self._volume = volume
        self._settings = settings
        self._logs = logs
        self._fence = fence

    def _check_fence(self) -> None:
        if self._fence is not None:
            self._fence()

    def plan(self, *, export_completed: bool, abandoned: bool,
             workspace_unique: bool, retain: bool = False) -> CleanupPlan:
        names = ("job", "secrets", "transfer", "network-policy", "pvc")
        if retain:
            return CleanupPlan(
                preserve=names,
                reasons=MappingProxyType({
                    name: "workspace_retention=keep" for name in names}))
        allowed = self._volume.can_delete(
            workspace_unique=workspace_unique,
            export_completed=export_completed, abandoned=abandoned)
        if allowed:
            return CleanupPlan(delete=names, reasons=MappingProxyType(
                {name: "cleanup allowed" for name in names}))
        return CleanupPlan(
            preserve=names,
            reasons=MappingProxyType(
                {name: "workspace may hold unique changes" for name in names}))

    def execute(self, plan: CleanupPlan) -> CleanupReport:
        if plan.preserve:
            if self._logs is not None:
                self._logs.emit("preserved " + ", ".join(plan.preserve),
                                level="warning")
            return CleanupReport(preserved=plan.preserve)
        failures: dict[str, str] = {}
        deleted: list[str] = []
        steps = (
            ("job", self._delete_jobs),
            ("secrets", self._delete_secrets),
            ("transfer", self._delete_transfer),
            ("network-policy", self._delete_network_policy),
            ("pvc", self._delete_pvc),
        )
        for name, fn in steps:
            try:
                self._check_fence()
                fn()
                deleted.append(name)
            except LeaseLostError:
                raise
            except Exception as exc:
                failures[name] = str(exc)
        if failures:
            raise BackendCleanupError(
                "cleanup failed for: " + "; ".join(
                    f"{name}: {reason}"
                    for name, reason in failures.items()))
        return CleanupReport(deleted=tuple(deleted))

    def _delete_jobs(self) -> None:
        selector = self._identity.selector()
        for job in self._gateway.list_jobs(self._identity.namespace, selector):
            self._check_fence()
            self._gateway.delete_job(job.name, self._identity.namespace)

    def _delete_secrets(self) -> None:
        selector = self._identity.selector(role="secret")
        for state in self._gateway.list_secrets(
                self._identity.namespace, selector):
            self._check_fence()
            self._gateway.delete_secret(state.name, self._identity.namespace)

    def _delete_transfer(self) -> None:
        selector = self._identity.selector(role="transfer")
        for state in self._gateway.list_pods(
                self._identity.namespace, selector):
            self._check_fence()
            self._gateway.delete_pod(state.name, self._identity.namespace)

    def _delete_network_policy(self) -> None:
        self._check_fence()
        self._gateway.delete_network_policy(
            self._identity.name("netpol"), self._identity.namespace)

    def _delete_pvc(self) -> None:
        self._check_fence()
        live = self._gateway.get_pvc(
            self._volume.pvc_name, self._identity.namespace)
        if live is None:
            return
        if self._volume.pvc_uid and live.uid != self._volume.pvc_uid:
            raise BackendConfigurationError(
                f"the PVC {self._volume.pvc_name!r} was recreated with UID "
                f"{live.uid}; refusing to delete it for run "
                f"{self._identity.run!r}")
        self._volume.delete()

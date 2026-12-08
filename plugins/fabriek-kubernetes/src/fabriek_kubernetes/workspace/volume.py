"""The one per-run PersistentVolumeClaim and its preservation decision."""

from __future__ import annotations

from dataclasses import dataclass, field

from fabriek.plugin import BackendConfigurationError

from ..cluster.gateway import ClusterGateway, PvcState
from ..identity import ResourceIdentity
from ..manifests import ManifestRenderer
from ..settings import KubernetesSettings, format_size, parse_size

HEADROOM_NUMERATOR = 5
HEADROOM_DENOMINATOR = 4
MINIMUM_BYTES = 1 * 1024**3


def plan_size(estimated_bytes: int) -> str:
    """Round the filtered estimate up with the documented build headroom."""
    estimate = max(int(estimated_bytes), 0)
    with_headroom = (estimate * HEADROOM_NUMERATOR
                     + HEADROOM_DENOMINATOR - 1) // HEADROOM_DENOMINATOR
    return format_size(max(with_headroom, MINIMUM_BYTES))


@dataclass(frozen=True)
class PreservationDecision:
    workspace_unique: bool
    export_completed: bool
    abandoned: bool
    job_started: bool

    @property
    def delete_allowed(self) -> bool:
        if not self.job_started:
            return True
        return self.export_completed or self.abandoned

    @property
    def reason(self) -> str:
        if not self.job_started:
            return "no Job has started; the claim is only a local copy"
        if self.export_completed:
            return "a successful export followed the last workspace change"
        if self.abandoned:
            return "the operator recorded explicit abandonment"
        return "the workspace may hold unique changes"


@dataclass
class RunVolume:
    gateway: ClusterGateway
    settings: KubernetesSettings
    identity: ResourceIdentity
    renderer: ManifestRenderer = field(default_factory=ManifestRenderer)
    pvc_name: str = ""
    requested_size: str = ""
    job_started: bool = False
    export_completed: bool = False
    abandoned: bool = False
    deleted: bool = False

    def __post_init__(self) -> None:
        if not self.pvc_name:
            self.pvc_name = self.identity.name("pvc")

    def plan_requested_size(self, estimated_bytes: int) -> str:
        planned = plan_size(estimated_bytes)
        explicit = self.settings.workspace_size
        if explicit is not None:
            if parse_size(explicit) < estimated_bytes:
                raise BackendConfigurationError(
                    f"workspace_size {explicit!r} is smaller than the filtered "
                    f"workspace estimate of {estimated_bytes} bytes")
            return explicit
        return planned

    def ensure(self, estimated_bytes: int) -> PvcState:
        self.requested_size = self.plan_requested_size(estimated_bytes)
        existing = self.gateway.get_pvc(self.pvc_name, self.settings.namespace)
        if existing is not None:
            return self._grow_if_needed(existing)
        manifest = self.renderer.pvc(self.identity, self.settings,
                                     self.requested_size)
        return self.gateway.create_pvc(manifest)

    def _grow_if_needed(self, existing: PvcState) -> PvcState:
        # Growth is allowed only through the storage class's expansion support;
        # a class that cannot expand makes the patch fail loudly.
        if parse_size(self.requested_size) <= parse_size(existing.requested_size):
            return existing
        return self.gateway.patch_pvc_size(
            self.pvc_name, self.settings.namespace, self.requested_size)

    def mark_workspace_changed(self) -> None:
        self.job_started = True
        self.export_completed = False

    @property
    def workspace_may_be_unique(self) -> bool:
        return self.job_started

    def record_export_completed(self) -> None:
        self.export_completed = True

    def decision(self) -> PreservationDecision:
        return PreservationDecision(
            workspace_unique=self.workspace_may_be_unique,
            export_completed=self.export_completed,
            abandoned=self.abandoned,
            job_started=self.job_started)

    def can_delete(self) -> bool:
        return self.decision().delete_allowed

    def delete(self, *, timeout: float | None = None) -> None:
        self.gateway.delete_pvc(
            self.pvc_name, self.settings.namespace, timeout=timeout)
        self.deleted = True

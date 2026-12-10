"""The one per-run ReadWriteOnce claim and its preservation state."""

from __future__ import annotations

from dataclasses import dataclass

from fabriek.plugin import BackendConfigurationError

from ..cluster.gateway import ClusterGateway, PvcState
from ..identity import ResourceIdentity
from ..manifests import ManifestRenderer
from ..settings import KubernetesSettings, validate_workspace_size

_HEADROOM = 256 * 1024 * 1024
_HEADROOM_FRACTION = 0.25


def _parse_quantity(size: str) -> int:
    return validate_workspace_size(size)


@dataclass
class RunVolume:
    gateway: ClusterGateway
    settings: KubernetesSettings
    identity: ResourceIdentity
    renderer: ManifestRenderer
    pvc_name: str = ""
    phase: str = "absent"
    job_started: bool = False
    workspace_may_be_unique: bool = False
    export_completed: bool = False
    abandoned: bool = False
    state: PvcState | None = None

    def __post_init__(self) -> None:
        if not self.pvc_name:
            self.pvc_name = self.identity.name("pvc")

    def plan_size(self, estimated_bytes: int) -> str:
        needed = int(estimated_bytes * (1 + _HEADROOM_FRACTION)) + _HEADROOM
        explicit = self.settings.workspace_size
        if explicit:
            explicit_bytes = _parse_quantity(explicit)
            if explicit_bytes < estimated_bytes:
                raise BackendConfigurationError(
                    "workspace_size is smaller than the filtered estimate: "
                    f"workspace_size={explicit!r} ({explicit_bytes} bytes) "
                    f"< estimate ({estimated_bytes} bytes)")
            return explicit
        mib = (needed + (1024 * 1024 - 1)) // (1024 * 1024)
        return f"{max(mib, 1)}Mi"

    def ensure(self, estimated_bytes: int) -> PvcState:
        size = self.plan_size(estimated_bytes)
        existing = self.gateway.get_pvc(self.pvc_name, self.identity.namespace)
        if existing is not None:
            self.state = existing
            if _parse_quantity(existing.requested_size or "0") < \
                    _parse_quantity(size):
                expandable = self.gateway.storage_class_allows_expansion(
                    self.settings.storage_class)
                if expandable is False:
                    raise BackendConfigurationError(
                        f"storage class {self.settings.storage_class!r} does "
                        "not support volume expansion; the run claim is "
                        f"smaller than the required {size}")
                self.state = self.gateway.patch_pvc_size(
                    self.pvc_name, self.identity.namespace, size)
            self.phase = "created"
            return self.state
        manifest = self.renderer.pvc(self.identity, self.settings, size)
        self.state = self.gateway.create_pvc(manifest)
        self.phase = "created"
        return self.state

    def mark_workspace_changed(self) -> None:
        self.job_started = True
        self.workspace_may_be_unique = True
        self.export_completed = False

    def record_export_completed(self) -> None:
        self.export_completed = True

    def record_abandoned(self) -> None:
        self.abandoned = True

    def can_delete(self, *, workspace_unique: bool | None = None,
                   export_completed: bool | None = None,
                   abandoned: bool | None = None) -> bool:
        unique = self.workspace_may_be_unique if workspace_unique is None \
            else workspace_unique
        exported = self.export_completed if export_completed is None \
            else export_completed
        abandon = self.abandoned if abandoned is None else abandoned
        if not unique and not self.job_started:
            return True
        if abandon:
            return True
        return exported

    def delete(self) -> None:
        if self.state is None:
            return
        self.gateway.delete_pvc(self.pvc_name, self.identity.namespace)
        self.phase = "deleted"

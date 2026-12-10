"""Short-lived transfer pods that seed and export the run claim."""

from __future__ import annotations

import io
from dataclasses import dataclass

from fabriek.plugin import BackendExecutionError

from ..cluster.gateway import ClusterGateway
from ..identity import ResourceIdentity
from ..manifests import ManifestRenderer
from ..settings import KubernetesSettings
from .archive import ArchivePlan, ArchiveStream
from .policy import WorkspacePolicy


@dataclass(frozen=True)
class TransferReport:
    pod_name: str
    entries: int
    bytes: int
    duration_seconds: float = 0.0


@dataclass(frozen=True)
class ExportArchive:
    stream: io.BytesIO
    entries: tuple[str, ...]
    size_bytes: int


class WorkspaceTransfer:
    def __init__(self, gateway: ClusterGateway,
                 settings: KubernetesSettings,
                 identity: ResourceIdentity,
                 renderer: ManifestRenderer | None = None) -> None:
        self._gateway = gateway
        self._settings = settings
        self._identity = identity
        self._renderer = renderer or ManifestRenderer()

    def seed(self, plan: ArchivePlan, stream: ArchiveStream) -> TransferReport:
        pod_name = self._identity.name("transfer", step="seed")
        manifest = self._renderer.transfer_pod(
            self._identity, self._settings, "seed")
        try:
            self._gateway.create_pod(manifest)
            self._gateway.exec_stream(
                pod_name, self._identity.namespace,
                container="transfer",
                command=["tar", "-x", "-C",
                         self._settings.workspace_mount_path],
                stdin=stream.stream,
                timeout=self._settings.timeouts.transfer_seconds)
        finally:
            try:
                self._gateway.delete_pod(pod_name, self._identity.namespace)
            except Exception:
                pass
        return TransferReport(pod_name=pod_name, entries=len(plan.entries),
                              bytes=plan.total_bytes)

    def export(self, policy: WorkspacePolicy) -> ExportArchive:
        pod_name = self._identity.name("transfer", step="export")
        manifest = self._renderer.transfer_pod(
            self._identity, self._settings, "export")
        buffer = io.BytesIO()
        try:
            self._gateway.create_pod(manifest)
            self._gateway.exec_stream(
                pod_name, self._identity.namespace,
                container="transfer",
                command=["tar", "-c", "-C",
                         self._settings.workspace_mount_path, "."],
                stdout=buffer,
                timeout=self._settings.timeouts.transfer_seconds)
        except BackendExecutionError:
            raise
        finally:
            try:
                self._gateway.delete_pod(pod_name, self._identity.namespace)
            except Exception:
                pass
        data = buffer.getvalue()
        return ExportArchive(stream=io.BytesIO(data), entries=(),
                             size_bytes=len(data))

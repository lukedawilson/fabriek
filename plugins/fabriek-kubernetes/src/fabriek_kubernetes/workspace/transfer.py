"""Short-lived transfer pods that seed and export the run claim."""

from __future__ import annotations

import io
import tarfile
import time
from dataclasses import dataclass
from typing import BinaryIO

from fabriek.plugin import BackendExecutionError

from ..cluster.gateway import ClusterGateway
from ..identity import ResourceIdentity
from ..manifests import ManifestRenderer
from ..settings import KubernetesSettings
from .archive import ArchivePlan, ArchiveStream
from .policy import WorkspacePolicy

_POD_READY_TIMEOUT = 120.0


@dataclass(frozen=True)
class TransferReport:
    pod_name: str
    entries: int
    bytes: int
    duration_seconds: float


@dataclass(frozen=True)
class ExportArchive:
    stream: BinaryIO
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

    def _pod_name(self) -> str:
        return self._identity.name("transfer")

    def _await_pod(self, pod_name: str) -> None:
        deadline = time.monotonic() + _POD_READY_TIMEOUT
        while time.monotonic() < deadline:
            pod = self._gateway.get_pod(pod_name, self._settings.namespace)
            if pod is not None and pod.running:
                return
            time.sleep(0.05)
        raise BackendExecutionError(
            f"transfer pod {pod_name!r} did not become ready within "
            f"{_POD_READY_TIMEOUT:.0f}s")

    def _create_pod(self) -> str:
        pod_name = self._pod_name()
        self._gateway.create_pod(self._renderer.transfer_pod(
            self._identity, self._settings, self._identity.name("pvc")))
        self._await_pod(pod_name)
        return pod_name

    def _delete_pod(self, pod_name: str) -> None:
        try:
            self._gateway.delete_pod(pod_name, self._settings.namespace)
        except Exception:
            pass

    def seed(self, plan: ArchivePlan, stream: ArchiveStream) -> TransferReport:
        start = time.monotonic()
        pod_name = self._create_pod()
        try:
            code = self._gateway.exec_stream(
                pod_name, self._settings.namespace, container="transfer",
                command=["tar", "-x", "-C", self._settings.workspace_mount_path],
                stdin=stream.stream,
                timeout=self._settings.timeouts.transfer_seconds)
            if code != 0:
                raise BackendExecutionError(
                    f"seed transfer into claim failed with exit {code}")
        finally:
            self._delete_pod(pod_name)
        return TransferReport(
            pod_name=pod_name, entries=len(plan.entries),
            bytes=plan.total_bytes,
            duration_seconds=time.monotonic() - start)

    def export(self, policy: WorkspacePolicy) -> ExportArchive:
        pod_name = self._create_pod()
        buffer = io.BytesIO()
        try:
            excludes: list[str] = [".git"]
            excludes.extend(policy.exclude_paths)
            excludes.extend(policy.cache_paths)
            command = ["tar"]
            for name in dict.fromkeys(excludes):
                command.append(f"--exclude=./{name}")
            command.extend(
                ["-c", "-C", self._settings.workspace_mount_path, "."])
            code = self._gateway.exec_stream(
                pod_name, self._settings.namespace, container="transfer",
                command=command, stdout=buffer,
                timeout=self._settings.timeouts.transfer_seconds)
            if code != 0:
                raise BackendExecutionError(
                    f"export transfer from claim failed with exit {code}")
        finally:
            self._delete_pod(pod_name)
        raw = buffer.getvalue()
        entries = self._entries(raw)
        return ExportArchive(stream=io.BytesIO(raw), entries=entries,
                             size_bytes=len(raw))

    @staticmethod
    def _entries(raw: bytes) -> tuple[str, ...]:
        entries: list[str] = []
        try:
            with tarfile.open(fileobj=io.BytesIO(raw), mode="r") as tar:
                for member in tar.getmembers():
                    name = member.name
                    if name.startswith("./"):
                        name = name[2:]
                    if name and name != "." and member.isfile():
                        entries.append(name)
        except tarfile.TarError as exc:
            raise BackendExecutionError(
                "the exported workspace archive is not a valid tar stream") from exc
        return tuple(entries)

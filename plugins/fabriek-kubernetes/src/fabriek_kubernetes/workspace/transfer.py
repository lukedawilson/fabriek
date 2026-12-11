"""Short-lived transfer pods that seed and export the run claim.

``seed`` streams one exact in-memory snapshot after the transfer container is
Running, closes stdin, and requires a zero remote exit. ``export`` waits for
readiness, reads the remote tar as binary, and returns one validated typed
inventory. A zero-byte stream, an unparseable stream, and a stream without a
zero end-of-archive marker are errors, never an empty success.
"""

from __future__ import annotations

import io
import tarfile
from dataclasses import dataclass

from fabriek.plugin import (
    BackendConfigurationError,
    BackendExecutionError,
)

from ..cluster.gateway import ClusterGateway
from ..identity import ResourceIdentity
from ..manifests import ManifestRenderer
from ..settings import KubernetesSettings
from .archive import (
    STAGING_PREFIX,
    ArchivePlan,
    SeedArchive,
    canonical_member,
)
from .policy import WorkspacePolicy, state_dir_prefix


@dataclass(frozen=True)
class TransferReport:
    pod_name: str
    entries: int
    bytes: int
    duration_seconds: float = 0.0


@dataclass(frozen=True)
class ArchiveMember:
    path: str
    kind: str
    mode: int
    size: int
    link_target: str


@dataclass(frozen=True)
class ExportArchive:
    stream: io.BytesIO
    members: tuple[ArchiveMember, ...]
    valid: bool
    size_bytes: int


def parse_export_archive(data: bytes, *, policy: WorkspacePolicy,
                        workspace: str) -> tuple[ArchiveMember, ...]:
    """Parse and validate one remote tar stream into typed members."""
    if not data:
        raise BackendExecutionError(
            "the export stream was empty; refusing to treat it as success")
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tar:
            raw = tar.getmembers()
            _check_end_of_archive(raw, data)
            return _typed_members(raw, policy, workspace)
    except BackendExecutionError:
        raise
    except (tarfile.TarError, OSError, BackendConfigurationError) as exc:
        raise BackendExecutionError(
            f"could not validate the export archive: {exc}") from exc


def _check_end_of_archive(raw: list[tarfile.TarInfo], data: bytes) -> None:
    end = max((member.offset_data + member.size for member in raw), default=0)
    marker_start = ((end + 511) // 512) * 512
    if len(data) < marker_start + 1024:
        raise BackendExecutionError(
            "the export archive is truncated: no end-of-archive marker")
    if any(data[marker_start:]):
        raise BackendExecutionError(
            "the export archive has data after its end-of-archive marker")
    # The declared end must coincide with the first block-aligned run of
    # trailing zeros. If the zeros begin earlier, the two end-of-archive
    # blocks fall inside a member's declared data, so a rewritten size field
    # is smuggling zero padding into the extracted file.
    true_marker = ((len(data.rstrip(b"\x00")) + 511) // 512) * 512
    if true_marker != marker_start:
        raise BackendExecutionError(
            "a member's declared data overlaps the end-of-archive marker")


def _typed_members(raw: list[tarfile.TarInfo], policy: WorkspacePolicy,
                   workspace: str) -> tuple[ArchiveMember, ...]:
    state_prefix = state_dir_prefix(workspace, policy.state_dir)
    members: list[ArchiveMember] = []
    seen: set[str] = set()
    for member in raw:
        path = canonical_member(member.name)
        if not path:
            continue
        parts = path.split("/")
        if any(part == ".git" for part in parts):
            continue
        if parts[0].startswith(STAGING_PREFIX):
            continue
        if state_prefix and (path == state_prefix
                             or path.startswith(state_prefix + "/")):
            continue
        if path in seen:
            continue
        seen.add(path)
        kind = _kind(member)
        members.append(ArchiveMember(
            path=path, kind=kind, mode=member.mode & 0o7777,
            size=member.size if kind == "file" else 0,
            link_target=member.linkname if kind == "symlink" else ""))
    return tuple(members)


def _kind(member: tarfile.TarInfo) -> str:
    if member.isfile():
        return "file"
    if member.isdir():
        return "dir"
    if member.issym():
        return "symlink"
    if member.isfifo():
        return "fifo"
    if member.ischr() or member.isblk():
        return "device"
    return "other"


def transfer_excludes(workspace: str, policy: WorkspacePolicy) -> list[str]:
    patterns = [
        "--exclude=.git", "--exclude=*/.git", "--exclude=./.git",
        "--exclude=./*/.git",
        f"--exclude={STAGING_PREFIX}*", f"--exclude=./{STAGING_PREFIX}*",
    ]
    prefix = state_dir_prefix(workspace, policy.state_dir)
    if prefix:
        patterns += [
            f"--exclude={prefix}", f"--exclude=./{prefix}",
            f"--exclude={prefix}/*", f"--exclude=./{prefix}/*",
        ]
    return patterns


class WorkspaceTransfer:
    def __init__(self, gateway: ClusterGateway,
                 settings: KubernetesSettings,
                 identity: ResourceIdentity,
                 renderer: ManifestRenderer | None = None) -> None:
        self._gateway = gateway
        self._settings = settings
        self._identity = identity
        self._renderer = renderer or ManifestRenderer()

    def seed(self, plan: ArchivePlan, seed: SeedArchive) -> TransferReport:
        pod_name = self._identity.name("transfer", step="seed")
        manifest = self._renderer.transfer_pod(
            self._identity, self._settings, "seed")
        try:
            self._gateway.create_pod(manifest)
            self._gateway.wait_for_container_started(
                pod_name, self._identity.namespace, container="transfer",
                timeout=self._settings.timeouts.transfer_ready_seconds)
            seed.stream.seek(0)
            self._gateway.exec_stream(
                pod_name, self._identity.namespace,
                container="transfer",
                command=["tar", "-x", "-C",
                         self._settings.workspace_mount_path],
                stdin=seed.stream, binary=True,
                timeout=self._settings.timeouts.transfer_seconds)
        finally:
            self._delete_pod(pod_name)
        return TransferReport(pod_name=pod_name, entries=len(seed.entries),
                              bytes=seed.size_bytes)

    def export(self, workspace: str,
               policy: WorkspacePolicy) -> ExportArchive:
        pod_name = self._identity.name("transfer", step="export")
        manifest = self._renderer.transfer_pod(
            self._identity, self._settings, "export")
        buffer = io.BytesIO()
        command = ["tar", "-c", "-C",
                   self._settings.workspace_mount_path,
                   *transfer_excludes(workspace, policy), "."]
        try:
            self._gateway.create_pod(manifest)
            self._gateway.wait_for_container_started(
                pod_name, self._identity.namespace, container="transfer",
                timeout=self._settings.timeouts.transfer_ready_seconds)
            self._gateway.exec_stream(
                pod_name, self._identity.namespace,
                container="transfer", command=command, stdout=buffer,
                binary=True,
                timeout=self._settings.timeouts.transfer_seconds)
        finally:
            self._delete_pod(pod_name)
        data = buffer.getvalue()
        members = parse_export_archive(data, policy=policy,
                                       workspace=workspace)
        return ExportArchive(stream=io.BytesIO(data), members=members,
                             valid=True, size_bytes=len(data))

    def _delete_pod(self, pod_name: str) -> None:
        try:
            self._gateway.delete_pod(pod_name, self._identity.namespace)
        except Exception:  # pragma: no cover - best-effort cleanup
            pass

"""Short-lived transfer pods that seed and export the run claim."""

from __future__ import annotations

import io
import os
import tarfile
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from typing import BinaryIO

from fabriek.plugin import BackendExecutionError

from ..cluster.gateway import ClusterGateway
from ..errors import BackendStreamError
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
    duration_seconds: float


@dataclass
class ExportArchive:
    stream: BinaryIO
    entries: tuple[str, ...]
    size_bytes: int
    complete: bool = True
    path: str | None = None
    _closed: bool = field(default=False, repr=False, compare=False)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.stream.close()
        finally:
            if self.path:
                try:
                    os.unlink(self.path)
                except OSError:
                    pass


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
        base = self._identity.name("transfer")
        suffix = uuid.uuid4().hex[:6]
        return f"{base[:56]}-{suffix}"

    def _await_pod(self, pod_name: str) -> None:
        timeout = self._settings.timeouts.pod_start_seconds
        deadline = time.monotonic() + timeout
        while True:
            pod = self._gateway.get_pod(pod_name, self._settings.namespace)
            if pod is not None and pod.running:
                return
            if time.monotonic() >= deadline:
                raise BackendExecutionError(
                    f"transfer pod {pod_name!r} did not become ready within "
                    f"{timeout:.0f}s")
            time.sleep(0.05)

    def _create_pod(self) -> str:
        pod_name = self._pod_name()
        self._gateway.create_pod(self._renderer.transfer_pod(
            self._identity, self._settings, self._identity.name("pvc"),
            name=pod_name))
        try:
            self._await_pod(pod_name)
        except Exception:
            self._delete_quietly(pod_name)
            raise
        return pod_name

    def _delete_pod(self, pod_name: str) -> None:
        timeout = self._settings.timeouts.cleanup_seconds
        self._gateway.delete_pod(pod_name, self._settings.namespace)
        deadline = time.monotonic() + timeout
        while True:
            if self._gateway.get_pod(pod_name, self._settings.namespace) is None:
                return
            if time.monotonic() >= deadline:
                raise BackendExecutionError(
                    f"transfer pod {pod_name!r} did not disappear within "
                    f"{timeout:.0f}s")
            time.sleep(0.05)

    def _delete_quietly(self, pod_name: str) -> None:
        try:
            self._delete_pod(pod_name)
        except Exception:
            pass

    def seed(self, plan: ArchivePlan, stream: ArchiveStream) -> TransferReport:
        start = time.monotonic()
        pod_name = self._create_pod()
        try:
            try:
                stderr = io.BytesIO()
                code = self._gateway.exec_stream(
                    pod_name, self._settings.namespace, container="transfer",
                    command=["tar", "-x", "-C",
                             self._settings.workspace_mount_path],
                    stdin=stream.stream, stderr=stderr,
                    timeout=self._settings.timeouts.transfer_seconds)
                if code != 0:
                    raise BackendExecutionError(
                        f"seed transfer into claim failed with exit {code}"
                        f"{_stderr_suffix(stderr)}")
            finally:
                stream.close()
        except Exception as exc:
            try:
                self._delete_pod(pod_name)
            except Exception as delete_exc:
                raise BackendStreamError(
                    f"seed transfer via pod {pod_name!r} failed and the pod "
                    f"could not be deleted: {type(delete_exc).__name__}: "
                    f"{delete_exc}") from exc
            raise
        self._delete_pod(pod_name)
        return TransferReport(
            pod_name=pod_name, entries=len(plan.entries),
            bytes=plan.total_bytes,
            duration_seconds=time.monotonic() - start)

    def export(self, policy: WorkspacePolicy) -> ExportArchive:
        pod_name = self._create_pod()
        try:
            handle, path = tempfile.mkstemp(
                prefix="fabriek-export-", suffix=".tar")
        except Exception as exc:
            self._delete_quietly(pod_name)
            raise BackendExecutionError(
                f"export transfer via pod {pod_name!r} could not allocate a "
                f"local archive: {type(exc).__name__}: {exc}") from exc
        stream = os.fdopen(handle, "w+b")
        try:
            excludes: list[str] = [".git"]
            excludes.extend(policy.exclude_paths)
            excludes.extend(policy.cache_paths)
            command = ["tar"]
            for name in dict.fromkeys(excludes):
                command.append(f"--exclude=./{name}")
            command.extend(
                ["-c", "-C", self._settings.workspace_mount_path, "."])
            exec_error: BaseException | None = None
            stderr = io.BytesIO()
            try:
                code = self._gateway.exec_stream(
                    pod_name, self._settings.namespace, container="transfer",
                    command=command, stdout=stream, stderr=stderr,
                    timeout=self._settings.timeouts.transfer_seconds)
            except Exception as exc:
                exec_error = exc
                code = 1
            delete_error: BaseException | None = None
            try:
                self._delete_pod(pod_name)
            except Exception as exc:
                delete_error = exc
            if exec_error is not None:
                stream.close()
                try:
                    os.unlink(path)
                except OSError:
                    pass
                suffix = (f"; the pod could not be deleted: "
                          f"{type(delete_error).__name__}: {delete_error}"
                          if delete_error is not None else "")
                suffix += _stderr_suffix(stderr)
                if delete_error is not None:
                    raise BackendStreamError(
                        f"export transfer via pod {pod_name!r} failed: "
                        f"{type(exec_error).__name__}: {exec_error}{suffix}"
                    ) from exec_error
                if isinstance(exec_error, BackendExecutionError):
                    raise exec_error
                raise BackendStreamError(
                    f"export transfer via pod {pod_name!r} failed: "
                    f"{type(exec_error).__name__}: {exec_error}{suffix}"
                ) from exec_error
            if delete_error is not None:
                stream.close()
                try:
                    os.unlink(path)
                except OSError:
                    pass
                raise BackendStreamError(
                    f"export transfer via pod {pod_name!r} completed but the "
                    f"pod could not be deleted: {type(delete_error).__name__}: "
                    f"{delete_error}") from delete_error
        except Exception:
            raise
        stream.flush()
        size = stream.tell()
        complete = code == 0 and _tar_complete(path, size)
        entries = _entries(path) if complete else ()
        stream.seek(0)
        return ExportArchive(stream=stream, entries=entries,
                             size_bytes=size, complete=complete, path=path)


def _stderr_suffix(stream: io.BytesIO) -> str:
    text = stream.getvalue()[:4096].decode("utf-8", "replace").strip()
    return f"; stderr: {text}" if text else ""


def _tar_complete(path: str, size: int) -> bool:
    if size < 1024 or size % 512 != 0:
        return False
    try:
        with open(path, "rb") as handle:
            handle.seek(-1024, os.SEEK_END)
            return handle.read(1024) == b"\x00" * 1024
    except OSError:
        return False


def _entries(path: str) -> tuple[str, ...]:
    entries: list[str] = []
    try:
        with tarfile.open(path, mode="r") as tar:
            for member in tar.getmembers():
                name = member.name
                if name.startswith("./"):
                    name = name[2:]
                if name and name != "." and (
                        member.isfile() or member.issym() or member.islnk()):
                    entries.append(name)
    except tarfile.TarError:
        return ()
    return tuple(entries)

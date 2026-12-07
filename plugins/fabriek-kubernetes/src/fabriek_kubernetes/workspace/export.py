"""Stage, validate, and apply an exported workspace archive.

The mirror applies only the policy's declared writable paths, never ``.git``,
and never deletes an untracked local file outside that policy. Every file is
validated before any write and each write is atomic.
"""

from __future__ import annotations

import io
import os
import shutil
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path

from fabriek.plugin import BackendConfigurationError, BackendExecutionError, ExportReport

from .policy import WorkspacePolicy
from .transfer import ExportArchive


@dataclass(frozen=True)
class ExportPlan:
    workspace: str
    write_paths: tuple[str, ...]
    exclude_paths: tuple[str, ...]
    staging_dir: str
    policy: WorkspacePolicy | None = None


def _validate(rel: str, workspace: Path) -> str:
    parts = [part for part in rel.replace("\\", "/").split("/")
             if part not in ("", ".")]
    if rel.startswith("/") or any(part == ".." for part in parts):
        raise BackendConfigurationError(
            f"export archive member {rel!r} is absolute or traverses outside "
            "the workspace")
    normalized = "/".join(parts)
    candidate = (workspace / normalized).resolve()
    try:
        candidate.relative_to(workspace.resolve())
    except ValueError as exc:
        raise BackendConfigurationError(
            f"export archive member {rel!r} escapes the workspace") from exc
    return normalized


class ExportMirror:
    def plan(self, workspace: str, policy: WorkspacePolicy) -> ExportPlan:
        staging = Path(policy.state_dir) / "fabriek-kubernetes" / "export-staging"
        return ExportPlan(
            workspace=workspace,
            write_paths=tuple(policy.write_paths),
            exclude_paths=tuple(policy.exclude_paths),
            staging_dir=str(staging),
            policy=policy)

    def apply(self, archive: ExportArchive, plan: ExportPlan) -> ExportReport:
        policy = plan.policy
        workspace = Path(plan.workspace)
        if policy is None:
            return ExportReport(exported=False, detail="no workspace policy")
        staged = self._stage(archive, plan)
        changed = False
        try:
            for rel, data in staged:
                if not policy.is_export_path(rel):
                    continue
                if policy.is_excluded(rel):
                    continue
                target = workspace / rel
                if target.is_file():
                    try:
                        if target.read_bytes() == data:
                            continue
                    except OSError:
                        pass
                self._write_atomic(target, data)
                changed = True
        finally:
            self.cleanup_staging(plan)
        detail = "applied declared writable paths" if changed else "no declared writable path changed"
        return ExportReport(exported=changed, detail=detail)

    def _stage(self, archive: ExportArchive,
               plan: ExportPlan) -> list[tuple[str, bytes]]:
        workspace = Path(plan.workspace)
        staging = Path(plan.staging_dir)
        staging.mkdir(parents=True, exist_ok=True)
        raw = archive.stream.read()
        staged: list[tuple[str, bytes]] = []
        try:
            with tarfile.open(fileobj=io.BytesIO(raw), mode="r") as tar:
                for member in tar.getmembers():
                    if not member.isfile():
                        continue
                    name = member.name[2:] if member.name.startswith("./") else member.name
                    rel = _validate(name, workspace)
                    handle = tar.extractfile(member)
                    data = handle.read() if handle is not None else b""
                    target = staging / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        target.write_bytes(data)
                    except OSError as exc:
                        raise BackendExecutionError(
                            f"could not stage export path {rel!r}") from exc
                    staged.append((rel, data))
        except tarfile.TarError as exc:
            raise BackendExecutionError(
                "the exported archive is not a valid tar stream") from exc
        return staged

    def _write_atomic(self, target: Path, data: bytes) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        handle, temp_name = tempfile.mkstemp(
            dir=str(target.parent), prefix=".fabriek-export-")
        try:
            with os.fdopen(handle, "wb") as temp:
                temp.write(data)
                temp.flush()
                os.fsync(temp.fileno())
            os.replace(temp_name, target)
        except OSError as exc:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
            raise BackendExecutionError(
                f"could not write export path {target.name!r}") from exc

    def cleanup_staging(self, plan: ExportPlan) -> None:
        staging = Path(plan.staging_dir)
        if staging.is_dir():
            shutil.rmtree(staging, ignore_errors=True)

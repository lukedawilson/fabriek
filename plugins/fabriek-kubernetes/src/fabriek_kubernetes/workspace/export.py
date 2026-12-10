"""Stage and atomically apply an export archive to the local workspace.

Only the policy's declared writable paths are applied. ``.git`` is never
written, untracked files outside the policy are never deleted, and a partial
local write is never reported as success.
"""

from __future__ import annotations

import io
import os
import tarfile
import tempfile
from dataclasses import dataclass

from fabriek.plugin import BackendConfigurationError, BackendExecutionError

from .archive import validate_member
from .policy import WorkspacePolicy
from .transfer import ExportArchive


@dataclass(frozen=True)
class ExportPlan:
    workspace: str
    write_paths: tuple[str, ...]
    exclude_paths: tuple[str, ...]
    staging_dir: str


class ExportMirror:
    def plan(self, workspace: str, policy: WorkspacePolicy,
             staging_dir: str | None = None) -> ExportPlan:
        root = os.path.abspath(workspace)
        staging = staging_dir or tempfile.mkdtemp(
            prefix="fabriek-kubernetes-export-")
        return ExportPlan(workspace=root, write_paths=policy.write_paths,
                          exclude_paths=policy.exclude_paths,
                          staging_dir=staging)

    def apply(self, archive: ExportArchive, plan: ExportPlan,
              policy: WorkspacePolicy):
        from fabriek.plugin import ExportReport
        os.makedirs(plan.staging_dir, exist_ok=True)
        try:
            self._extract(archive, plan)
        except BackendExecutionError:
            self.cleanup_staging(plan)
            raise
        changed = False
        for dirpath, _dirnames, filenames in os.walk(plan.staging_dir):
            for filename in filenames:
                source = os.path.join(dirpath, filename)
                rel = os.path.relpath(source, plan.staging_dir).replace(
                    os.sep, "/")
                if not policy.is_export_path(rel):
                    continue
                if policy.is_excluded(rel):
                    continue
                if rel == ".git" or rel.startswith(".git/"):
                    continue
                target = os.path.join(plan.workspace, *rel.split("/"))
                if self._same(source, target):
                    continue
                self._atomic_write(source, target)
                changed = True
        self.cleanup_staging(plan)
        return ExportReport(exported=changed,
                            detail="exported declared writable paths"
                            if changed else "no declared changes")

    def cleanup_staging(self, plan: ExportPlan) -> None:
        import shutil
        shutil.rmtree(plan.staging_dir, ignore_errors=True)

    def _extract(self, archive: ExportArchive, plan: ExportPlan) -> None:
        data = archive.stream.getvalue() if hasattr(
            archive.stream, "getvalue") else b""
        if not data:
            return
        try:
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tar:
                for member in tar.getmembers():
                    if member.name in ("", "."):
                        continue
                    normalized = validate_member(member.name,
                                                 plan.staging_dir)
                    if not member.isfile():
                        continue
                    if plan.workspace.endswith(normalized):
                        continue
                    target = os.path.join(plan.staging_dir,
                                         *normalized.split("/"))
                    source = tar.extractfile(member)
                    if source is None:
                        continue
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    with open(target, "wb") as handle:
                        handle.write(source.read())
        except (tarfile.TarError, OSError, BackendConfigurationError) as exc:
            raise BackendExecutionError(
                f"could not validate the export archive: {exc}") from exc

    @staticmethod
    def _same(left: str, right: str) -> bool:
        try:
            with open(left, "rb") as lh, open(right, "rb") as rh:
                return lh.read() == rh.read()
        except OSError:
            return False

    @staticmethod
    def _atomic_write(source: str, target: str) -> None:
        os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(target) or ".",
                                   prefix=".fabriek-export-")
        try:
            with os.fdopen(fd, "wb") as out, open(source, "rb") as inp:
                out.write(inp.read())
            os.replace(tmp, target)
        except OSError as exc:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise BackendExecutionError(
                f"could not apply export to {target!r}: {exc}") from exc

"""Stage, validate, and apply an exported workspace archive.

The mirror applies only the policy's declared writable paths, never ``.git``,
and never deletes an untracked local file outside that policy. The complete new
mirror is validated and staged on disk before any replaced file is touched.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tarfile
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from fabriek.plugin import (
    BackendConfigurationError,
    BackendExecutionError,
    ExportReport,
)

from .archive import BaselineEntry, normalise_mode
from .policy import WorkspacePolicy
from .transfer import ExportArchive

_BUFFER = 1024 * 1024


@dataclass(frozen=True)
class ExportPlan:
    workspace: str
    write_paths: tuple[str, ...]
    exclude_paths: tuple[str, ...]
    staging_dir: str
    policy: WorkspacePolicy | None = None
    baseline: tuple[BaselineEntry, ...] = ()


@dataclass(frozen=True)
class StagedEntry:
    rel: str
    kind: str
    mode: int
    digest: str = ""
    source: str | None = None
    linkname: str | None = None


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


def _resolve_target(workspace: Path, rel: str,
                    policy: WorkspacePolicy) -> tuple[Path, str]:
    """Resolve a write target, rejecting escaping or excluded ancestors."""
    root = workspace.resolve()
    parts = rel.split("/")
    current = root
    for part in parts[:-1]:
        current = current / part
        if current.is_symlink():
            resolved = current.resolve()
            try:
                relative = resolved.relative_to(root)
            except ValueError as exc:
                raise BackendConfigurationError(
                    f"export path {rel!r} has a symlink ancestor outside the "
                    "workspace") from exc
            if policy.is_excluded(relative.as_posix()):
                raise BackendConfigurationError(
                    f"export path {rel!r} has a symlink ancestor inside an "
                    "excluded path")
            current = resolved
    target = current / parts[-1]
    try:
        current.resolve().relative_to(root)
    except ValueError as exc:
        raise BackendConfigurationError(
            f"export path {rel!r} escapes the workspace") from exc
    resolved_rel = target.parent.resolve().relative_to(root).as_posix()
    if resolved_rel == ".":
        resolved_rel = parts[-1]
    else:
        resolved_rel = f"{resolved_rel}/{parts[-1]}"
    if not policy.is_export_path(resolved_rel):
        raise BackendConfigurationError(
            f"export path {rel!r} resolves outside the declared write paths")
    if policy.is_excluded(resolved_rel):
        raise BackendConfigurationError(
            f"export path {rel!r} resolves into an excluded path")
    return target, resolved_rel


def _file_digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_BUFFER), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _safe_link(current: Path, linkname: str, workspace: Path,
               policy: WorkspacePolicy) -> str:
    if linkname.startswith("/"):
        raise BackendConfigurationError(
            f"symlink target {linkname!r} is absolute")
    resolved = (current.parent / linkname).resolve()
    try:
        relative = resolved.relative_to(workspace.resolve())
    except ValueError as exc:
        raise BackendConfigurationError(
            f"symlink target {linkname!r} escapes the workspace") from exc
    if policy.is_excluded(relative.as_posix()):
        raise BackendConfigurationError(
            f"symlink target {linkname!r} points into an excluded path")
    return linkname


def _safe_hardlink(linkname: str, workspace: Path,
                   policy: WorkspacePolicy) -> str:
    if not linkname or linkname.startswith("/"):
        raise BackendConfigurationError(
            f"hard link target {linkname!r} is absolute")
    parts = [part for part in linkname.replace("\\", "/").split("/")
             if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise BackendConfigurationError(
            f"hard link target {linkname!r} traverses outside the workspace")
    normalized = "/".join(parts)
    if not normalized:
        raise BackendConfigurationError(
            "hard link target must name a path inside the workspace")
    root = workspace.resolve()
    resolved = (root / normalized).resolve()
    try:
        relative = resolved.relative_to(root)
    except ValueError as exc:
        raise BackendConfigurationError(
            f"hard link target {linkname!r} escapes the workspace") from exc
    if policy.is_excluded(relative.as_posix()):
        raise BackendConfigurationError(
            f"hard link target {linkname!r} points into an excluded path")
    return normalized


class ExportMirror:
    def plan(self, workspace: str, policy: WorkspacePolicy, *,
             baseline: tuple[BaselineEntry, ...] = ()) -> ExportPlan:
        staging = Path(policy.state_dir) / "fabriek-kubernetes" / "export-staging"
        return ExportPlan(
            workspace=workspace,
            write_paths=tuple(policy.write_paths),
            exclude_paths=tuple(policy.exclude_paths),
            staging_dir=str(staging),
            policy=policy,
            baseline=baseline)

    def apply(self, archive: ExportArchive, plan: ExportPlan) -> ExportReport:
        policy = plan.policy
        workspace = Path(plan.workspace)
        if policy is None:
            return ExportReport(exported=False, detail="no workspace policy")
        if not archive.complete:
            archive.close()
            raise BackendExecutionError(
                "the exported archive is incomplete; refusing to touch the "
                "local mirror")
        staging = Path(plan.staging_dir)
        try:
            staged = self._stage(archive, plan, staging)
            operations = self._operations(staged, plan, workspace)
            deletions, skipped = self._baseline_deletions(staged, plan,
                                                          workspace)
            changed = self._apply_operations(
                operations, deletions, workspace, policy)
        finally:
            archive.close()
            self.cleanup_staging(plan)
        detail = ("applied declared writable paths"
                  if changed else "no declared writable path changed")
        if skipped:
            detail += "; skipped locally modified: " + ", ".join(sorted(skipped))
        return ExportReport(exported=changed, detail=detail)

    def _stage(self, archive: ExportArchive, plan: ExportPlan,
               staging: Path) -> tuple[StagedEntry, ...]:
        policy = plan.policy
        assert policy is not None
        workspace = Path(plan.workspace)
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True, exist_ok=True)
        staged: list[StagedEntry] = []
        archive.stream.seek(0)
        try:
            with tarfile.open(fileobj=archive.stream, mode="r") as tar:
                for member in tar.getmembers():
                    name = member.name[2:] if member.name.startswith("./") else member.name
                    if not name or name == ".":
                        continue
                    rel = _validate(name, workspace)
                    if policy.is_excluded(rel) or not policy.is_export_path(rel):
                        continue
                    if member.issym():
                        linkname = _safe_link(
                            workspace / rel, member.linkname, workspace, policy)
                        staged.append(StagedEntry(
                            rel=rel, kind="symlink", mode=0o777,
                            linkname=linkname))
                        continue
                    if member.islnk():
                        linkname = _safe_hardlink(
                            member.linkname, workspace, policy)
                        staged.append(StagedEntry(
                            rel=rel, kind="hardlink", mode=0o755,
                            linkname=linkname))
                        continue
                    if not member.isfile():
                        continue
                    mode = normalise_mode(member.mode)
                    handle = tar.extractfile(member)
                    target = staging / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    hasher = hashlib.sha256()
                    try:
                        with target.open("wb") as out:
                            while True:
                                chunk = handle.read(_BUFFER) if handle else b""
                                if not chunk:
                                    break
                                hasher.update(chunk)
                                out.write(chunk)
                    except OSError as exc:
                        raise BackendExecutionError(
                            f"could not stage export path {rel!r}") from exc
                    os.chmod(target, mode)
                    staged.append(StagedEntry(
                        rel=rel, kind="file", mode=mode,
                        digest=hasher.hexdigest(), source=str(target)))
        except tarfile.TarError as exc:
            raise BackendExecutionError(
                "the exported archive is not a valid tar stream") from exc
        return tuple(staged)

    def _operations(self, staged: tuple[StagedEntry, ...], plan: ExportPlan,
                    workspace: Path) -> list[StagedEntry]:
        policy = plan.policy
        assert policy is not None
        operations: list[StagedEntry] = []
        for entry in staged:
            _resolve_target(workspace, entry.rel, policy)
            operations.append(entry)
        return operations

    def _baseline_deletions(self, staged: tuple[StagedEntry, ...],
                            plan: ExportPlan,
                            workspace: Path) -> tuple[list[str], list[str]]:
        policy = plan.policy
        assert policy is not None
        present = {entry.rel for entry in staged}
        deletions: list[str] = []
        skipped: list[str] = []
        for baseline in plan.baseline:
            rel = baseline.path
            if rel in present:
                continue
            if not policy.is_export_path(rel) or policy.is_excluded(rel):
                continue
            try:
                target, _ = _resolve_target(workspace, rel, policy)
            except BackendConfigurationError:
                continue
            if target.is_symlink():
                digest = f"symlink:{os.readlink(target)}"
                mode = 0o777
            elif target.is_file():
                digest = _file_digest(target)
                mode = normalise_mode(target.lstat().st_mode)
            else:
                continue
            if digest != baseline.digest or mode != baseline.mode:
                skipped.append(rel)
                continue
            deletions.append(rel)
        return deletions, skipped

    def _apply_operations(self, operations: list[StagedEntry],
                          deletions: list[str], workspace: Path,
                          policy: WorkspacePolicy) -> bool:
        changed = False
        temps: list[tuple[str, Path]] = []
        try:
            for entry in operations:
                if entry.kind != "file":
                    continue
                target = workspace / entry.rel
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.is_file() and not target.is_symlink():
                    if (_file_digest(target) == entry.digest
                            and normalise_mode(target.lstat().st_mode) == entry.mode):
                        continue
                handle, temp_name = tempfile.mkstemp(
                    dir=str(target.parent), prefix=".fabriek-export-")
                with os.fdopen(handle, "wb") as temp, \
                        open(entry.source, "rb") as source:  # type: ignore[arg-type]
                    for chunk in iter(lambda: source.read(_BUFFER), b""):
                        temp.write(chunk)
                    temp.flush()
                    os.fsync(temp.fileno())
                os.chmod(temp_name, entry.mode)
                temps.append((temp_name, target))
        except OSError as exc:
            for temp_name, _target in temps:
                try:
                    os.unlink(temp_name)
                except OSError:
                    pass
            raise BackendExecutionError(
                "could not stage the export mirror") from exc
        for temp_name, target in temps:
            os.replace(temp_name, target)
            changed = True
        for entry in operations:
            target, _ = _resolve_target(workspace, entry.rel, policy)
            if entry.kind == "symlink":
                _safe_link(target, entry.linkname, workspace, policy)
                changed |= self._apply_symlink(workspace, entry)
            elif entry.kind == "hardlink":
                _resolve_target(workspace, entry.linkname, policy)
                _safe_hardlink(entry.linkname, workspace, policy)
                changed |= self._apply_hardlink(workspace, entry)
            elif entry.kind == "file":
                if target.is_file() and normalise_mode(
                        target.lstat().st_mode) != entry.mode:
                    os.chmod(target, entry.mode)
                    changed = True
        for rel in deletions:
            target, _ = _resolve_target(workspace, rel, policy)
            if target.is_symlink() or target.is_file():
                target.unlink()
                changed = True
        return changed

    @staticmethod
    def _apply_symlink(workspace: Path, entry: StagedEntry) -> bool:
        target = workspace / entry.rel
        if target.is_symlink() and os.readlink(target) == entry.linkname:
            return False
        if target.is_symlink() or target.is_file():
            target.unlink()
        target.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(entry.linkname, target)
        return True

    @staticmethod
    def _apply_hardlink(workspace: Path, entry: StagedEntry) -> bool:
        target = workspace / entry.rel
        source = workspace / (entry.linkname or "")
        if not source.exists():
            raise BackendExecutionError(
                f"hard link {entry.rel!r} targets unavailable path "
                f"{entry.linkname!r}")
        if target.exists() and os.path.samefile(target, source):
            return False
        if target.is_symlink() or target.is_file():
            target.unlink()
        target.parent.mkdir(parents=True, exist_ok=True)
        os.link(source, target)
        return True

    def cleanup_staging(self, plan: ExportPlan) -> None:
        staging = Path(plan.staging_dir)
        if staging.is_dir():
            shutil.rmtree(staging, ignore_errors=True)

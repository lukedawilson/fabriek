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



def _ancestor_paths(rel: str) -> tuple[str, ...]:
    parts = rel.split("/")
    return tuple("/".join(parts[:index]) for index in range(1, len(parts)))


def _parent_rel(rel: str) -> str:
    parts = rel.split("/")
    return "/".join(parts[:-1])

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
            operations = self._preflight_operations(staged, plan, workspace)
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

    def _preflight_operations(self, staged: tuple[StagedEntry, ...],
                              plan: ExportPlan,
                              workspace: Path) -> list[StagedEntry]:
        """Validate the complete operation graph before any replacement."""
        policy = plan.policy
        assert policy is not None
        entries: dict[str, StagedEntry] = {}
        symlinks: dict[str, str] = {}
        hardlinks: dict[str, str] = {}
        files: set[str] = set()
        for entry in staged:
            if entry.rel in entries:
                raise BackendConfigurationError(
                    f"export archive declares {entry.rel!r} more than once")
            entries[entry.rel] = entry
            if entry.kind == "symlink":
                symlinks[entry.rel] = entry.linkname or ""
            elif entry.kind == "hardlink":
                hardlinks[entry.rel] = entry.linkname or ""
            elif entry.kind == "file":
                files.add(entry.rel)
        implied_dirs: set[str] = set()
        for rel in entries:
            implied_dirs.update(_ancestor_paths(rel))
        link_rels = set(symlinks) | set(hardlinks)
        for rel in entries:
            for ancestor in _ancestor_paths(rel):
                if ancestor in link_rels:
                    raise BackendConfigurationError(
                        f"export path {rel!r} lies under the same-set link "
                        f"{ancestor!r}")
            if rel in implied_dirs:
                raise BackendConfigurationError(
                    f"export path {rel!r} is both a link or file and a "
                    "directory needed by the operation set")
        for entry in entries.values():
            _resolve_target(workspace, entry.rel, policy)
        for rel, linkname in symlinks.items():
            target = workspace / rel
            _safe_link(target, linkname, workspace, policy)
            resolved = self._resolve_virtual(
                symlinks, hardlinks, files, _parent_rel(rel), linkname,
                follow_final=True, stack=(rel,))
            self._validate_virtual_target(workspace, policy, resolved)
        for rel, source in hardlinks.items():
            self._validate_hardlink_source(
                source, symlinks, hardlinks, files, workspace, policy,
                stack=(rel,))
        return list(entries.values())

    def _resolve_virtual(self, symlinks: dict[str, str],
                         hardlinks: dict[str, str], files: set[str],
                         base_dir: str, target: str, *,
                         follow_final: bool,
                         stack: tuple[str, ...]) -> str:
        """Resolve a path against the virtual post-operation namespace."""
        if target.startswith("/"):
            raise BackendConfigurationError(
                f"symlink target {target!r} is absolute")
        current: list[str] = base_dir.split("/") if base_dir else []
        parts = target.split("/")
        index = 0
        while index < len(parts):
            part = parts[index]
            index += 1
            if part in ("", "."):
                continue
            if part == "..":
                if not current:
                    raise BackendConfigurationError(
                        f"path {target!r} escapes the workspace")
                current.pop()
                continue
            candidate = "/".join([*current, part])
            if (candidate in symlinks
                    and (index < len(parts) or follow_final)):
                if candidate in stack:
                    raise BackendConfigurationError(
                        f"symlink cycle across {candidate!r}")
                linked = self._resolve_virtual(
                    symlinks, hardlinks, files, _parent_rel(candidate),
                    symlinks[candidate], follow_final=True,
                    stack=(*stack, candidate))
                parts = (linked.split("/") if linked else []) + parts[index:]
                index = 0
                current = []
                continue
            current.append(part)
        return "/".join(current)

    def _validate_virtual_target(self, workspace: Path,
                                 policy: WorkspacePolicy,
                                 resolved: str) -> None:
        root = workspace.resolve()
        if any(part == ".." for part in resolved.split("/")):
            raise BackendConfigurationError(
                f"export path {resolved!r} traverses outside the workspace")
        candidate = (workspace / resolved) if resolved else workspace
        try:
            relative = candidate.resolve().relative_to(root)
        except (ValueError, OSError) as exc:
            raise BackendConfigurationError(
                f"export path {resolved!r} escapes the workspace") from exc
        if resolved and policy.is_excluded(relative.as_posix()):
            raise BackendConfigurationError(
                f"export path {resolved!r} points into an excluded path")

    def _validate_hardlink_source(self, source: str,
                                  symlinks: dict[str, str],
                                  hardlinks: dict[str, str],
                                  files: set[str], workspace: Path,
                                  policy: WorkspacePolicy,
                                  stack: tuple[str, ...]) -> None:
        resolved = self._resolve_virtual(
            symlinks, hardlinks, files, "", source, follow_final=True,
            stack=())
        self._validate_virtual_target(workspace, policy, resolved)
        if resolved in files:
            if not policy.is_export_path(resolved) or policy.is_excluded(
                    resolved):
                raise BackendConfigurationError(
                    f"hard link source {source!r} is outside the write policy")
            return
        if resolved in hardlinks:
            if resolved in stack:
                raise BackendConfigurationError(
                    f"hard link cycle across {resolved!r}")
            self._validate_hardlink_source(
                hardlinks[resolved], symlinks, hardlinks, files, workspace,
                policy, stack=(*stack, resolved))
            return
        path = workspace / resolved
        if path.is_symlink():
            try:
                real = path.resolve()
                real_rel = real.relative_to(workspace.resolve()).as_posix()
            except (ValueError, OSError) as exc:
                raise BackendConfigurationError(
                    f"hard link source {source!r} escapes the workspace") from exc
            if real.is_dir():
                raise BackendExecutionError(
                    f"hard link {source!r} targets a directory")
            if not real.is_file():
                raise BackendExecutionError(
                    f"hard link source {source!r} is unavailable")
            if not policy.is_export_path(real_rel) or policy.is_excluded(
                    real_rel):
                raise BackendConfigurationError(
                    f"hard link source {source!r} resolves outside the write "
                    "policy")
            return
        if path.is_dir():
            raise BackendExecutionError(
                f"hard link {source!r} targets a directory")
        if not path.is_file():
            raise BackendExecutionError(
                f"hard link {source!r} is unavailable")
        if not policy.is_export_path(resolved) or policy.is_excluded(resolved):
            raise BackendConfigurationError(
                f"hard link source {source!r} is outside the write policy")

    @staticmethod
    def _ordered_hardlinks(
            operations: list[StagedEntry]) -> list[StagedEntry]:
        entries = {entry.rel: entry for entry in operations
                   if entry.kind == "hardlink"}
        order: list[StagedEntry] = []
        visited: set[str] = set()
        visiting: set[str] = set()

        def visit(rel: str) -> None:
            if rel in visited:
                return
            if rel in visiting:
                raise BackendConfigurationError(
                    f"hard link cycle across {rel!r}")
            visiting.add(rel)
            source = entries[rel].linkname or ""
            if source in entries:
                visit(source)
            visiting.discard(rel)
            visited.add(rel)
            order.append(entries[rel])

        for rel in entries:
            visit(rel)
        return order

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
            if entry.kind != "symlink":
                continue
            target, _ = _resolve_target(workspace, entry.rel, policy)
            _safe_link(target, entry.linkname, workspace, policy)
            changed |= self._apply_symlink(workspace, entry)
        for entry in self._ordered_hardlinks(operations):
            target, _ = _resolve_target(workspace, entry.rel, policy)
            _resolve_target(workspace, entry.linkname, policy)
            _safe_hardlink(entry.linkname, workspace, policy)
            changed |= self._apply_hardlink(workspace, entry)
        for entry in operations:
            if entry.kind != "file":
                continue
            target, _ = _resolve_target(workspace, entry.rel, policy)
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
        if source.is_symlink():
            source = source.resolve()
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

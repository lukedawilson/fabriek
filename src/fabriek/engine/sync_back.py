"""Sync-back: copy declared-rw export changes back to the real repo.

In-process shutil diff-copy (ID-5), git-aware: only declared-rw paths sync,
``.git`` and gitignored paths are never touched. The run worktree is
engine-owned (plan 073), so sync-back is conflict-free: sync-back itself is
the only writer to the real repo's working tree during a run. A path present
in one snapshot only is an agent addition or deletion; a differing path is a
modification.

A declared-rw entry of ``.`` (or a blank entry) names the whole tree - but the
bind-mounted caches and declared sync-excludes are excluded: caches are already
rw windows into the real workspace (BR-3.3/F2) and their contents never appear
in the export copy; sync-excludes are scratch (never copied, never synced -
028), so neither may ever classify as an addition or deletion here.
"""

from __future__ import annotations

import hashlib
import os
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping

from fabriek.core.paths import dir_excluded, path_allowed, path_excluded

# Never sync these components, whatever the declaration says (BR-2/BR-4).
# ``.venv`` and every other toolchain dir are now covered by gitignore-aware
# copy/sync-back (052) instead of a hardcoded engine name.
_FORBIDDEN = frozenset({".git"})


@dataclass(frozen=True)
class SyncPlan:
    """The pure sync plan (BR-4.2): declared-rw changes split into copies and
    deletions."""

    to_copy: tuple[str, ...]
    to_delete: tuple[str, ...]


@dataclass(frozen=True)
class SyncBackReport:
    """The audit record for one sync-back (BR-4/BR-11/SECURITY-03)."""

    synced_paths: tuple[str, ...]
    lane_violations: tuple[str, ...] = ()
    step_id: str | None = None
    timestamp: str = ""


def _parts(rel: str) -> tuple[str, ...]:
    """Normalise a repo-relative path into its non-empty, non-``.`` segments."""
    return tuple(seg for seg in rel.replace("\\", "/").split("/")
                 if seg not in ("", "."))


def _forbidden(parts: tuple[str, ...]) -> bool:
    return any(part in _FORBIDDEN for part in parts)


def _within_cache(parts: tuple[str, ...],
                  cache_parts: list[tuple[str, ...]]) -> bool:
    """True when ``parts`` is under (or equal to) any declared cache dir."""
    return any(c and parts[:len(c)] == c for c in cache_parts)


def _is_ignored(rel: str,
                 ignored: frozenset[str] | set[str]) -> bool:
    """True when ``rel`` or any ancestor directory is in the ignored set. The
    ignored set is computed host-side (git check-ignore) and passed in; it may
    contain both file and directory entries."""
    if not ignored:
        return False
    parts = rel.split("/")
    for i in range(1, len(parts) + 1):
        if "/".join(parts[:i]) in ignored:
            return True
    return False


def _declared(rel: str, declared_rw: list[str] | tuple[str, ...],
              cache_paths: list[str] | tuple[str, ...] = (),
              excludes: list[str] | tuple[str, ...] = (),
              ignored: frozenset[str] | set[str] = frozenset()) -> bool:
    parts = _parts(rel)
    if _forbidden(parts):
        return False
    if _is_ignored(rel, ignored):
        return False
    cache = [_parts(c) for c in cache_paths]
    if _within_cache(parts, cache):
        return False
    if path_excluded(rel, excludes):
        return False
    for d in declared_rw:
        d_parts = _parts(d)
        if not d_parts:
            # ``.`` (or a blank entry) declares the whole tree, minus the
            # forbidden, cache, and excluded components removed above.
            return True
        if parts[:len(d_parts)] == d_parts:
            return True
    return False


def plan_sync_back(export_changes: Mapping[str, str],
                   declared_rw: list[str] | tuple[str, ...],
                   cache_paths: list[str] | tuple[str, ...] = (),
                   excludes: list[str] | tuple[str, ...] = (),
                   ignored: frozenset[str] | set[str] = frozenset()) -> SyncPlan:
    """Pure plan (PBT-03): keep only declared-rw changes; split into copy and
    delete buckets. Non-declared, ``.git``/gitignored paths, declared caches,
    and sync-excludes never sync (BR-4.2/028/052)."""
    to_copy: list[str] = []
    to_delete: list[str] = []
    for rel, kind in export_changes.items():
        if not _declared(rel, declared_rw, cache_paths, excludes, ignored):
            continue
        if kind in ("added", "modified"):
            to_copy.append(rel)
        elif kind == "deleted":
            to_delete.append(rel)
    return SyncPlan(
        to_copy=tuple(sorted(to_copy)),
        to_delete=tuple(sorted(to_delete)),
    )


def _digest(path: Path) -> str:
    if path.is_symlink():
        # Track the link target, never the resolved content: the export can
        # legitimately hold dangling symlinks (host-darwin venv entries,
        # scratch links) and resolving them against the host would crash.
        return "link:" + hashlib.sha256(
            os.readlink(path).encode("utf-8")).hexdigest()
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _snapshot(root: Path,
              cache_paths: list[str] | tuple[str, ...] = (),
              excludes: list[str] | tuple[str, ...] = (),
              ignored: frozenset[str] | set[str] = frozenset()) -> dict[str, str]:
    """rel-path -> sha256 for every file under root, excluding ``.git``,
    gitignored paths (052), declared caches (BR-3: caches are bind-mounted,
    not copied, so their contents are never part of the export), and declared
    sync-excludes (028: scratch paths are never part of either snapshot).
    Symlinks are tracked by their link target (never resolved against the
    host), so dangling links snapshot fine."""
    cache = [_parts(c) for c in cache_paths]
    out: dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root)
        rel_parts = _parts(rel_dir.as_posix())
        dirnames[:] = [
            d for d in dirnames
            if d not in _FORBIDDEN
            and not _within_cache(rel_parts + (d,), cache)
            and not dir_excluded((rel_dir / d).as_posix(), excludes)
            and not _is_ignored((rel_dir / d).as_posix(), ignored)
        ]
        for name in filenames:
            parts = rel_parts + (name,)
            if _forbidden(parts) or _within_cache(parts, cache):
                continue
            rel = "/".join(parts)
            if path_excluded(rel, excludes):
                continue
            if _is_ignored(rel, ignored):
                continue
            out[rel] = _digest(Path(dirpath) / name)
    return out


def sync_back(export_root: str | Path, real_repo: str | Path,
              declared_rw: list[str] | tuple[str, ...],
              step_id: str | None = None,
              cache_paths: list[str] | tuple[str, ...] = (),
              excludes: list[str] | tuple[str, ...] = (),
              allowlist: list[str] | tuple[str, ...] | None = None,
              ignored: frozenset[str] | set[str] = frozenset()) -> SyncBackReport:
    """Diff-copy declared-rw export changes into the real repo (ID-5).

    Under the engine-owned-worktree invariant (plan 073) a conflict is
    impossible, so classification collapses to additions (real missing,
    export present), deletions (export missing, real present), and
    modifications (both present, differing). ``.git``, the bind-mounted
    caches, and declared sync-excludes are never touched."""
    export_root = Path(export_root)
    real_repo = Path(real_repo)
    export_files = _snapshot(export_root, cache_paths, excludes, ignored)
    real_files = _snapshot(real_repo, cache_paths, excludes, ignored)

    changes: dict[str, str] = {}
    all_rels = set(export_files) | set(real_files)
    for rel in sorted(all_rels):
        if not _declared(rel, declared_rw, cache_paths, excludes, ignored):
            continue
        exp = export_files.get(rel)
        real = real_files.get(rel)
        if exp is None and real is not None:
            changes[rel] = "deleted"
        elif real is None and exp is not None:
            changes[rel] = "added"
        elif exp != real:
            changes[rel] = "modified"

    plan = plan_sync_back(changes, declared_rw, cache_paths, excludes, ignored)

    # 036 lane boundary (v1): every path that would be synced must match the
    # unit allowlist. A violation fails before any copy/delete is applied -
    # the out-of-lane write is detection, not promotion into the real repo.
    # None = unrestricted (no allowlist file).
    if allowlist is not None:
        checked = tuple(sorted(set(plan.to_copy) | set(plan.to_delete)))
        lane_violations = tuple(p for p in checked
                                if not path_allowed(p, allowlist))
    else:
        lane_violations = ()

    if lane_violations:
        return SyncBackReport(
            synced_paths=(), lane_violations=lane_violations,
            step_id=step_id, timestamp=datetime.now(timezone.utc).isoformat())

    for rel in plan.to_copy:
        src = export_root / rel
        dst = real_repo / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst, follow_symlinks=False)
    for rel in plan.to_delete:
        (real_repo / rel).unlink(missing_ok=True)

    return SyncBackReport(
        synced_paths=plan.to_copy + plan.to_delete,
        lane_violations=(), step_id=step_id,
        timestamp=datetime.now(timezone.utc).isoformat())

"""Backend-neutral workspace policy builder (H11).

Core resolves the policy once at backend open from the loaded pipeline and the
workspace, then hands it to every backend as a JSON string in
``BackendOpenRequest.metadata["workspace_policy"]``. The plugin decodes it;
no backend parses ``pipeline.yaml`` or keeps a second filter list.

The policy is neutral: it carries no run-specific artifacts, ledger state,
cluster settings, or backend names. It is not a public ``fabriek.plugin``
type - only the JSON string crosses the boundary.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .config import PipelineConfig
from .execution.boundary import SandboxError
from .execution.command import CommandRunner
from .execution.gitignore import resolve_ignored_paths
from .execution.mounts import resolve_mount_set

POLICY_FORMAT = 1


def _collapse_ignored(paths: frozenset[str]) -> list[str]:
    """Collapse ignored-directory descendants to their directory prefix.

    ``resolve_ignored_paths`` returns every ignored path it walked, so an
    ignored ``node_modules`` tree arrives with thousands of descendants. The
    policy keeps the directory prefix and drops anything under it, keeping
    the serialized policy (stored in the plugin ledger) bounded.
    """
    kept: list[str] = []
    roots: set[str] = set()
    for path in sorted(set(paths)):
        parts = path.split("/")
        if any("/".join(parts[:index]) in roots
               for index in range(1, len(parts) + 1)):
            continue
        roots.add(path)
        kept.append(path)
    return kept


_GLOB_METACHARACTERS = "*?["


def _escape_glob(path: str) -> str:
    """Turn a literal Git path into an equivalent fnmatch pattern."""
    return "".join(f"[{ch}]" if ch in _GLOB_METACHARACTERS else ch
                   for ch in path)


def _ignored_excludes(workspace: Path, paths: frozenset[str]) -> list[str]:
    """Return ignored paths as literal excludes without losing subtrees.

    ``exclude_paths`` mixes literal component-prefix paths with fnmatch
    patterns from ``sync_excludes``. A Git filename containing ``*``, ``?`` or
    ``[`` must therefore be escaped before it enters the mixed list, and an
    escaped directory also needs a descendant pattern because its escaped
    name is no longer a literal prefix.
    """
    excludes: list[str] = []
    for path in _collapse_ignored(paths):
        if not any(ch in _GLOB_METACHARACTERS for ch in path):
            excludes.append(path)
            continue
        escaped = _escape_glob(path)
        excludes.append(escaped)
        if (workspace / path).is_dir():
            excludes.append(f"{escaped}/*")
    return excludes


def _dedupe(paths: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for path in paths:
        if path in seen:
            continue
        seen.add(path)
        result.append(path)
    return result


def build_workspace_policy(cfg: PipelineConfig, *, workspace: str | Path,
                           state_dir: str | Path,
                           runner: CommandRunner | None = None) -> dict[str, Any]:
    """Build the backend-neutral workspace policy mapping.

    ``state_dir`` is the same value passed to ``BackendOpenRequest.state_dir``,
    converted to ``str``. It is resolved only to compare against the workspace;
    the serialized value is unchanged. A strict descendant is an exclude
    prefix, an outside path is not an archive member, and equality raises
    ``SandboxError``.

    A non-git workspace yields an empty gitignored set (``strict=False``). A
    git worktree whose ignore scan fails raises ``SandboxError`` - the policy
    is never silently partial.
    """
    workspace_path = Path(workspace)
    workspace_resolved = workspace_path.resolve()
    state_path = Path(state_dir)
    state_prefix: str | None = None
    if state_path.is_absolute():
        state_resolved = state_path.resolve()
        if state_resolved == workspace_resolved:
            raise SandboxError(
                "the state directory must not be the workspace root")
        try:
            relative = state_resolved.relative_to(workspace_resolved)
        except ValueError:
            pass
        else:
            state_prefix = relative.as_posix()

    ignored = resolve_ignored_paths(workspace_path, runner=runner, strict=False)
    exclude_paths = _dedupe([
        ".git",
        *([state_prefix] if state_prefix else []),
        *[str(spec) for spec in cfg.sync_excludes],
        *_ignored_excludes(workspace_path, ignored),
    ])

    write_paths: list[str] = []
    steps: dict[str, dict[str, list[dict[str, str]]]] = {}
    for step in cfg.steps:
        mounts = resolve_mount_set(step.mounts)
        write_paths.extend(mounts.rw_paths())
        steps[step.name] = {"mounts": mounts.to_dict()}

    return {
        "format": POLICY_FORMAT,
        "state_dir": str(state_dir),
        "exclude_paths": exclude_paths,
        "cache_paths": [str(cache) for cache in cfg.caches],
        "write_paths": _dedupe(write_paths),
        "steps": steps,
    }


def workspace_policy_json(cfg: PipelineConfig, *, workspace: str | Path,
                          state_dir: str | Path,
                          runner: CommandRunner | None = None) -> str:
    """Serialize the policy deterministically (sorted keys, compact, ASCII)."""
    policy = build_workspace_policy(
        cfg, workspace=workspace, state_dir=state_dir, runner=runner)
    return json.dumps(policy, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True)

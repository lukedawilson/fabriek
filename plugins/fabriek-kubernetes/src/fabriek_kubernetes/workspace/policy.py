"""Decode the core-supplied workspace policy.

Fabriek core resolves the policy once from the loaded pipeline and passes it as
JSON in ``BackendOpenRequest.metadata["workspace_policy"]``. The plugin only
decodes it: it never parses ``pipeline.yaml``, runs ``git check-ignore``, or
keeps a second exclusion list.
"""

from __future__ import annotations

import fnmatch
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from fabriek.plugin import BackendConfigurationError

SUPPORTED_FORMAT = 1
_GLOB_CHARS = "*?["


@dataclass(frozen=True)
class MountDeclaration:
    path: str
    mode: str

    def __post_init__(self) -> None:
        if self.mode not in ("rw", "ro"):
            raise BackendConfigurationError(
                f"mount mode {self.mode!r} must be 'rw' or 'ro'")


@dataclass(frozen=True)
class StepWorkspacePolicy:
    mounts: tuple[MountDeclaration, ...] = ()


@dataclass(frozen=True)
class WorkspacePolicy:
    format: int
    state_dir: str
    exclude_paths: tuple[str, ...] = ()
    cache_paths: tuple[str, ...] = ()
    write_paths: tuple[str, ...] = ()
    steps: Mapping[str, StepWorkspacePolicy] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        object.__setattr__(self, "steps", dict(self.steps or {}))

    def mounts_for_step(self, step: str | None) -> tuple[MountDeclaration, ...]:
        if step is None:
            return ()
        declared = self.steps.get(step)
        return declared.mounts if declared else ()

    def is_excluded(self, relative_path: str) -> bool:
        rel = relative_path.strip("/")
        if rel == ".git" or rel.startswith(".git/"):
            return True
        if _matches_any(rel, self.exclude_paths):
            return True
        return _matches_any(rel, self.cache_paths)

    def is_export_path(self, relative_path: str) -> bool:
        rel = relative_path.strip("/")
        if rel == ".git" or rel.startswith(".git/"):
            return False
        if not self.write_paths:
            return False
        return _is_under_any(rel, self.write_paths)

    @property
    def empty(self) -> bool:
        return not (self.exclude_paths or self.cache_paths or self.write_paths
                    or self.steps)

    @classmethod
    def empty_policy(cls, state_dir: str) -> "WorkspacePolicy":
        return cls(format=SUPPORTED_FORMAT, state_dir=state_dir)


def _matches_any(rel: str, patterns: tuple[str, ...]) -> bool:
    for pattern in patterns:
        if not pattern:
            continue
        if any(ch in _GLOB_CHARS for ch in pattern):
            if fnmatch.fnmatchcase(rel, pattern):
                return True
        elif rel == pattern or rel.startswith(pattern + "/"):
            return True
    return False


def _is_under_any(rel: str, paths: tuple[str, ...]) -> bool:
    for path in paths:
        if path in ("", "."):
            return True
        if rel == path or rel.startswith(path + "/"):
            return True
    return False


def workspace_has_files(workspace: str) -> bool:
    """True when the workspace contains any entry other than ``.git``."""
    root = Path(workspace)
    if not root.is_dir():
        return False
    for entry in root.iterdir():
        if entry.name == ".git":
            continue
        return True
    return False


def _parse_mounts(raw: object, *, step: str) -> tuple[MountDeclaration, ...]:
    if not isinstance(raw, Mapping):
        raise BackendConfigurationError(
            f"workspace policy step {step!r} must be a mapping")
    mounts = raw.get("mounts", ())
    if not isinstance(mounts, (list, tuple)):
        raise BackendConfigurationError(
            f"workspace policy step {step!r} mounts must be a list")
    parsed: list[MountDeclaration] = []
    for item in mounts:
        if not isinstance(item, Mapping):
            raise BackendConfigurationError(
                f"workspace policy step {step!r} mount must be a mapping")
        path = item.get("path")
        mode = item.get("mode", "ro")
        if not isinstance(path, str) or not path:
            raise BackendConfigurationError(
                f"workspace policy step {step!r} mount path is required")
        parsed.append(MountDeclaration(path=path, mode=str(mode)))
    return tuple(parsed)


def _as_string_tuple(value: object, *, key: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    if isinstance(value, (list, tuple)):
        items: list[str] = []
        for item in value:
            if not isinstance(item, str):
                raise BackendConfigurationError(
                    f"workspace policy {key} must contain strings")
            items.append(item)
        return tuple(items)
    raise BackendConfigurationError(
        f"workspace policy {key} must be a list of strings")


class WorkspacePolicyDecoder:
    """Decode and validate the JSON policy handed over by Fabriek core."""

    def decode(self, metadata: Mapping[str, str], workspace: str) -> WorkspacePolicy:
        raw = metadata.get("workspace_policy")
        if not raw:
            if workspace_has_files(workspace):
                raise BackendConfigurationError(
                    "the workspace is non-empty but "
                    "BackendOpenRequest.metadata['workspace_policy'] is "
                    "absent; the installed Fabriek does not supply the "
                    "workspace policy handoff this plugin requires")
            return WorkspacePolicy.empty_policy(state_dir=workspace)
        try:
            data = json.loads(raw)
        except (TypeError, ValueError) as exc:
            raise BackendConfigurationError(
                "metadata['workspace_policy'] is not valid JSON") from exc
        if not isinstance(data, Mapping):
            raise BackendConfigurationError(
                "metadata['workspace_policy'] must be a JSON object")
        fmt = data.get("format")
        if fmt != SUPPORTED_FORMAT:
            raise BackendConfigurationError(
                f"workspace policy format {fmt!r} is not supported; "
                f"expected {SUPPORTED_FORMAT}")
        state_dir = data.get("state_dir")
        if not isinstance(state_dir, str) or not state_dir:
            raise BackendConfigurationError(
                "workspace policy state_dir is required")
        steps_raw = data.get("steps", {})
        if not isinstance(steps_raw, Mapping):
            raise BackendConfigurationError(
                "workspace policy steps must be a mapping")
        steps = {
            name: StepWorkspacePolicy(mounts=_parse_mounts(raw_step, step=name))
            for name, raw_step in steps_raw.items()
        }
        return WorkspacePolicy(
            format=SUPPORTED_FORMAT,
            state_dir=state_dir,
            exclude_paths=_as_string_tuple(
                data.get("exclude_paths"), key="exclude_paths"),
            cache_paths=_as_string_tuple(
                data.get("cache_paths"), key="cache_paths"),
            write_paths=_as_string_tuple(
                data.get("write_paths"), key="write_paths"),
            steps=steps,
        )

    def empty(self, state_dir: str) -> WorkspacePolicy:
        return WorkspacePolicy.empty_policy(state_dir=state_dir)

    def from_snapshot(self, data: Mapping) -> WorkspacePolicy:
        """Reconstruct a policy stored in the recovery ledger."""
        if not isinstance(data, Mapping):
            raise BackendConfigurationError(
                "the ledger workspace policy snapshot is not a mapping")
        steps_raw = data.get("steps", {}) or {}
        if not isinstance(steps_raw, Mapping):
            raise BackendConfigurationError(
                "workspace policy steps must be a mapping")
        steps = {
            name: StepWorkspacePolicy(mounts=_parse_mounts(raw_step, step=name))
            for name, raw_step in steps_raw.items()
        }
        return WorkspacePolicy(
            format=int(data.get("format", SUPPORTED_FORMAT)),
            state_dir=str(data.get("state_dir", "")),
            exclude_paths=_as_string_tuple(
                data.get("exclude_paths"), key="exclude_paths"),
            cache_paths=_as_string_tuple(
                data.get("cache_paths"), key="cache_paths"),
            write_paths=_as_string_tuple(
                data.get("write_paths"), key="write_paths"),
            steps=steps,
        )

"""Decode the core-supplied workspace policy.

Fabriek resolves the policy from the loaded pipeline and the shared gitignore
helper and passes it as JSON in ``BackendOpenRequest.metadata``. The plugin
only decodes and validates it; it never parses ``pipeline.yaml`` and never
runs its own ``git check-ignore``.
"""

from __future__ import annotations

import fnmatch
import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from fabriek.plugin import BackendConfigurationError

SUPPORTED_FORMAT = 1
_TOP_KEYS = frozenset(
    {"format", "state_dir", "exclude_paths", "cache_paths", "write_paths",
     "steps"})
_POLICY_KEY = "workspace_policy"
_TARBALL_KEY = "workspace_tarball"


@dataclass(frozen=True)
class MountDeclaration:
    path: str
    mode: str = "ro"


@dataclass(frozen=True)
class StepWorkspacePolicy:
    mounts: tuple[MountDeclaration, ...] = ()


def _strip_prefix(path: str) -> str:
    rel = path.replace(os.sep, "/")
    while rel.startswith("./"):
        rel = rel[2:]
    return rel


@dataclass(frozen=True)
class WorkspacePolicy:
    format: int = SUPPORTED_FORMAT
    state_dir: str = ""
    exclude_paths: tuple[str, ...] = ()
    cache_paths: tuple[str, ...] = ()
    write_paths: tuple[str, ...] = ()
    steps: Mapping[str, StepWorkspacePolicy] = MappingProxyType({})

    def mounts_for_step(self, step: str | None) -> tuple[MountDeclaration, ...]:
        if not step:
            return ()
        entry = self.steps.get(step)
        return entry.mounts if entry else ()

    def is_excluded(self, relative_path: str) -> bool:
        rel = _strip_prefix(relative_path)
        if rel == ".git" or rel.startswith(".git/"):
            return True
        for candidate in self.cache_paths:
            prefix = candidate.strip("/")
            if rel == prefix or rel.startswith(prefix + "/"):
                return True
        for candidate in self.exclude_paths:
            value = candidate.strip("/")
            if not value:
                continue
            if rel == value or rel.startswith(value + "/"):
                return True
            if fnmatch.fnmatch(rel, candidate) or fnmatch.fnmatch(
                    rel, value):
                return True
        return False

    def is_export_path(self, relative_path: str) -> bool:
        rel = _strip_prefix(relative_path)
        if rel == ".git" or rel.startswith(".git/"):
            return False
        if not self.write_paths:
            return False
        for candidate in self.write_paths:
            value = candidate.strip("/")
            if value in ("", "."):
                return True
            if rel == value or rel.startswith(value + "/"):
                return True
        return False


def state_dir_prefix(workspace: str, state_dir: str) -> str | None:
    """Return the POSIX-relative state directory when it sits in the workspace."""
    if not state_dir:
        return None
    root = os.path.realpath(workspace)
    target = os.path.realpath(state_dir)
    if os.path.commonpath([root, target]) != root:
        return None
    relative = os.path.relpath(target, root)
    if relative in ("", "."):
        return None
    return relative.replace(os.sep, "/")


def _empty(state_dir: str = "") -> WorkspacePolicy:
    return WorkspacePolicy(state_dir=state_dir)


def _workspace_is_empty(workspace: str, state_dir: str | None) -> bool:
    try:
        entries = list(os.scandir(workspace))
    except FileNotFoundError:
        return True
    except OSError as exc:
        raise BackendConfigurationError(
            f"workspace {workspace!r} is unreadable: {exc}") from exc
    for entry in entries:
        if state_dir and os.path.abspath(entry.path) == os.path.abspath(
                state_dir):
            continue
        return False
    return True


class WorkspacePolicyDecoder:
    def decode(self, metadata: Mapping[str, str],
               workspace: str) -> WorkspacePolicy:
        raw = metadata.get(_POLICY_KEY) if metadata else None
        if raw is None:
            if _workspace_is_empty(workspace, None):
                return _empty(workspace)
            raise BackendConfigurationError(
                "the pipeline did not supply a workspace policy for a "
                "non-empty workspace; the installed Fabriek must supply "
                "metadata['workspace_policy'] (supported: Fabriek 2.x)")
        if not isinstance(raw, str):
            raise BackendConfigurationError(
                "metadata['workspace_policy'] must be a JSON string")
        try:
            document = json.loads(raw)
        except (TypeError, ValueError) as exc:
            raise BackendConfigurationError(
                "metadata['workspace_policy'] is not valid JSON") from exc
        return self.from_document(document, workspace)

    def from_document(self, document: object,
                      workspace: str) -> WorkspacePolicy:
        if not isinstance(document, Mapping):
            raise BackendConfigurationError(
                "workspace policy must be a JSON object")
        unknown = sorted(set(document) - _TOP_KEYS)
        if unknown:
            raise BackendConfigurationError(
                "workspace policy has unknown key(s): " + ", ".join(unknown))
        if document.get("format") != SUPPORTED_FORMAT:
            raise BackendConfigurationError(
                f"workspace policy format must be {SUPPORTED_FORMAT}")
        state_dir = document.get("state_dir")
        if not isinstance(state_dir, str) or not state_dir:
            raise BackendConfigurationError(
                "workspace policy must declare 'state_dir'")
        exclude = self._paths(document.get("exclude_paths", []),
                             "exclude_paths")
        caches = self._paths(document.get("cache_paths", []), "cache_paths")
        write = self._paths(document.get("write_paths", []), "write_paths")
        steps_raw = document.get("steps", {})
        if not isinstance(steps_raw, Mapping):
            raise BackendConfigurationError(
                "workspace policy 'steps' must be an object")
        steps: dict[str, StepWorkspacePolicy] = {}
        for name, entry in steps_raw.items():
            if not isinstance(entry, Mapping):
                raise BackendConfigurationError(
                    f"workspace policy step {name!r} must be an object")
            mounts_raw = entry.get("mounts", [])
            if not isinstance(mounts_raw, list):
                raise BackendConfigurationError(
                    f"workspace policy step {name!r} mounts must be a list")
            mounts = []
            for item in mounts_raw:
                if not isinstance(item, Mapping):
                    raise BackendConfigurationError(
                        f"workspace policy step {name!r} mount must be an "
                        "object")
                path = item.get("path")
                mode = item.get("mode", "ro")
                if not isinstance(path, str) or not path:
                    raise BackendConfigurationError(
                        f"workspace policy step {name!r} mount path missing")
                if mode not in ("rw", "ro"):
                    raise BackendConfigurationError(
                        f"workspace policy step {name!r} mount mode must be "
                        "'rw' or 'ro'")
                self._validate_relative(path)
                mounts.append(MountDeclaration(path=path, mode=mode))
            steps[name] = StepWorkspacePolicy(mounts=tuple(mounts))
        return WorkspacePolicy(
            format=SUPPORTED_FORMAT,
            state_dir=state_dir,
            exclude_paths=exclude,
            cache_paths=caches,
            write_paths=write,
            steps=MappingProxyType(steps),
        )

    @staticmethod
    def _paths(value: object, key: str) -> tuple[str, ...]:
        if not isinstance(value, (list, tuple)):
            raise BackendConfigurationError(
                f"workspace policy {key!r} must be a list")
        out = []
        for item in value:
            if not isinstance(item, str) or not item:
                raise BackendConfigurationError(
                    f"workspace policy {key!r} entries must be strings")
            out.append(item)
        return tuple(out)

    @staticmethod
    def _validate_relative(path: str) -> None:
        if os.path.isabs(path):
            raise BackendConfigurationError(
                f"workspace policy path must be relative: {path!r}")
        normalized = path.replace("\\", "/")
        if any(part == ".." for part in normalized.split("/")):
            raise BackendConfigurationError(
                f"workspace policy path escapes the workspace: {path!r}")

"""Read-only sibling repository mounts ("companions").

A companion is a host directory bound read-only at ``/companions/<name>`` so
agent, command, and sandbox-action steps can read shared service code. It is
deliberately a separate value object from ``MountSet``: ``MountSet`` drives
export copying, sync-back, cache overlap checks, and state-dir validation; a
host path there would either be rejected by those rules or, worse, bypass
them. Companions are never part of the export and are never synced back.

Resolution happens at run start and dry run, never at load: ``load_config`` is
shared by ``run-status`` and ``doctor``, which must keep working when a
companion checkout is absent.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

COMPANIONS_CONTAINER_ROOT = "/companions"

_ENV_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


class CompanionError(ValueError):
    """A loud companion declaration or resolution failure."""


@dataclass(frozen=True)
class Companion:
    """One resolved read-only companion mount."""

    name: str
    host_path: Path
    container_path: str
    description: str = ""


@dataclass(frozen=True)
class CompanionSet:
    """An ordered set of resolved companions.

    Not a ``MountSet``: keeping the type separate makes "never synced back"
    structural rather than a flag someone can flip.
    """

    companions: tuple[Companion, ...] = ()

    def __bool__(self) -> bool:
        return bool(self.companions)

    def for_step(self, names: list[str]) -> "CompanionSet":
        """Filter to the named companions, preserving declaration order.

        An undeclared name is a loud error - the schema rejects unknown names
        at load, so reaching this means a programmatic caller skipped that
        validation.
        """
        by_name = {c.name: c for c in self.companions}
        chosen: list[Companion] = []
        for name in names:
            if name not in by_name:
                raise CompanionError(
                    f"companion {name!r} is not declared in the top-level "
                    f"'companions:' section (declared: "
                    f"{sorted(by_name)})")
            chosen.append(by_name[name])
        return CompanionSet(tuple(chosen))

    def to_dict(self) -> list[dict[str, str]]:
        """Container-profile-key form: identity only, never file contents."""
        return [
            {
                "name": c.name,
                "host_path": str(c.host_path),
                "container_path": c.container_path,
            }
            for c in self.companions
        ]


def _expand_env(name: str, raw: str, environ: Mapping[str, str]) -> str:
    """Expand ``${VAR}`` references from ``environ``.

    Only the brace form is a reference; every other ``$`` is literal. An
    unset or empty variable and a leftover ``${`` both fail loud, naming the
    companion.
    """
    if "${" not in raw:
        return raw

    def replace(match: re.Match[str]) -> str:
        var = match.group(1)
        value = environ.get(var)
        if not value:
            raise CompanionError(
                f"companion {name!r}: environment variable {var!r} for path "
                f"{raw!r} is not set or empty")
        return value

    expanded = _ENV_REF.sub(replace, raw)
    if "${" in expanded:
        raise CompanionError(
            f"companion {name!r}: malformed environment reference in path "
            f"{raw!r} (use ${{VAR}})")
    return expanded


def _within(path: Path, directory: Path) -> bool:
    try:
        path.relative_to(directory)
        return True
    except ValueError:
        return False


def _overlaps(a: Path, b: Path) -> bool:
    """Two-way containment: equal, one inside the other, either direction."""
    return a == b or _within(a, b) or _within(b, a)


def _resolve_path(name: str, raw: str, pipeline_dir: Path,
                  environ: Mapping[str, str]) -> Path:
    expanded = _expand_env(name, raw, environ)
    candidate = Path(expanded).expanduser()
    if not candidate.is_absolute():
        candidate = pipeline_dir / candidate
    return candidate.resolve()


def _validate_path(name: str, path: Path, workspace: Path,
                   state_dirs: list[Path]) -> None:
    text = str(path)
    if ":" in text:
        raise CompanionError(
            f"companion {name!r}: path {text!r} contains ':' - bind flags "
            "split on ':' and cannot address it")
    for ch in text:
        code = ord(ch)
        if ch in ("\n", "\r") or code < 0x20 or code == 0x7F:
            raise CompanionError(
                f"companion {name!r}: path {text!r} contains a control "
                "character")
    if path == Path(path.anchor):
        raise CompanionError(
            f"companion {name!r}: refusing the filesystem root {text!r}")
    home = Path.home().resolve()
    if path == home:
        raise CompanionError(
            f"companion {name!r}: refusing the home directory {text!r}")
    if not path.exists():
        raise CompanionError(
            f"companion {name!r}: path {text!r} does not exist")
    if not path.is_dir():
        raise CompanionError(
            f"companion {name!r}: path {text!r} is not a directory")
    if _overlaps(path, workspace):
        raise CompanionError(
            f"companion {name!r}: path {text!r} overlaps the run workspace "
            f"{str(workspace)!r}; companions must be outside the workspace")
    for state_dir in state_dirs:
        if _overlaps(path, state_dir):
            raise CompanionError(
                f"companion {name!r}: path {text!r} overlaps the host-only "
                f"state directory {str(state_dir)!r}")


def resolve_companions(cfg, pipeline_dir: Path | str, *,
                       workspace: Path | str,
                       state_dirs: list[Path | str],
                       environ: Mapping[str, str] | None = None
                       ) -> CompanionSet:
    """Resolve every declared companion, in declaration order.

    Called at run start and dry run - never at load. Every declared companion
    resolves, including one no step references, so a typo in the declaration
    is caught early.
    """
    env = os.environ if environ is None else environ
    pipeline_dir = Path(pipeline_dir).resolve()
    resolved_workspace = Path(workspace).resolve()
    resolved_state_dirs = [Path(d).expanduser().resolve() for d in state_dirs]
    companions: list[Companion] = []
    for name, spec in cfg.companions.items():
        host_path = _resolve_path(name, spec.path, pipeline_dir, env)
        _validate_path(name, host_path, resolved_workspace,
                       resolved_state_dirs)
        companions.append(Companion(
            name=name,
            host_path=host_path,
            container_path=f"{COMPANIONS_CONTAINER_ROOT}/{name}",
            description=spec.description,
        ))
    return CompanionSet(tuple(companions))


def companion_mount_flags(
        companions: CompanionSet | None = None) -> list[str]:
    """Read-only bind flags, one pair per companion.

    Empty for an empty set, so every existing call site is unchanged.
    """
    if not companions:
        return []
    flags: list[str] = []
    for companion in companions.companions:
        flags += ["-v", f"{companion.host_path}:{companion.container_path}:ro"]
    return flags


def companion_prompt_section(companions: CompanionSet | None = None) -> str:
    """The agent-message section naming every opted-in companion (or "")."""
    if not companions:
        return ""
    lines = [
        "## Companion repositories (read-only)",
        "",
        "These sibling repositories are mounted read-only for this step. "
        "Search them before implementing shared types, protocols, or "
        "helpers; reuse the existing definition rather than re-inventing it.",
        "",
    ]
    for companion in companions.companions:
        line = (f"- `{companion.name}` at `{companion.container_path}` "
                "(read-only)")
        if companion.description:
            line += f": {companion.description}."
        lines.append(line)
    lines += [
        "",
        "Do not modify these trees. Nothing under `/companions` is part of "
        "the task repository, its diff, or its commits.",
    ]
    return "\n".join(lines)

"""Shared execution boundary types and helpers.

These values and helpers are used by the engine's stage layer and by every
backend adapter. They live in ``fabriek.core`` so the engine never imports a
concrete backend, and a backend imports only the shared contract.
"""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from fabriek.core.config import IsolationConfig, PipelineConfig

from .companions import CompanionSet
from .egress_policy import EgressPolicy
from .mounts import MountSet
from .proc import needs_shell, split_command
from .seccomp import resolve_seccomp_profile

DEFAULT_DEV_IMAGE = "ghcr.io/lukedawilson/fabriek/dev"
DEFAULT_DEV_IMAGE_REF = "ghcr.io/lukedawilson/fabriek/dev@sha256:029ee8ba6dec2be26828e3a145e1b13068195f5fd0d32c21e133af16b17ecbfe"
IMAGE_ENV_OVERRIDE = "FABRIEK_DEV_IMAGE"

DEFAULT_EXEC_MEMORY = "4g"
DEFAULT_EXEC_CPUS = 2.0
DEFAULT_PROVISION_MEMORY = "8g"
DEFAULT_PROVISION_CPUS = 4.0

SANDBOX_ENV_BASE = {
    "PATH": "/usr/local/bin:/usr/bin:/bin",
    "HOME": "/tmp",
    "LANG": "C.UTF-8",
    "LC_ALL": "C.UTF-8",
    "TERM": "xterm",
}


class SandboxError(RuntimeError):
    """A loud fail-fast sandbox failure; the message names the problem and
    points at docs/setup.md."""


@dataclass(frozen=True)
class SandboxExecutionRequest:
    """One command to execute inside the boundary (SECURITY-05 invariants)."""

    argv: list[str]
    cwd: str
    env: dict[str, str]
    timeout: float | None = None
    network: bool = False
    mount_set: MountSet | None = None
    egress_policy: EgressPolicy | None = None
    companions: CompanionSet = field(default_factory=CompanionSet)
    pipeline: str | None = None
    step: str | None = None
    allowlist: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        if not self.argv:
            raise ValueError("SandboxExecutionRequest.argv must be non-empty")
        object.__setattr__(self, "cwd", os.fspath(self.cwd))
        if not (Path(self.cwd).is_absolute()
                or PurePosixPath(self.cwd).is_absolute()):
            raise ValueError(
                f"SandboxExecutionRequest.cwd must be absolute: {self.cwd!r}")
        if self.timeout is not None and self.timeout <= 0:
            raise ValueError(
                f"SandboxExecutionRequest.timeout must be > 0, got {self.timeout!r}")


@dataclass(frozen=True)
class SandboxExecutionResult:
    exit_code: int | None
    stdout: str
    stderr: str
    duration_seconds: float
    backend: str
    timed_out: bool = False
    wrote_workspace: bool = False

    @property
    def succeeded(self) -> bool:
        return self.exit_code == 0

    @property
    def is_timeout(self) -> bool:
        return self.timed_out


@dataclass(frozen=True)
class EffectiveProfile:
    """The resolved isolation profile (BR-5): opinionated defaults merged with
    author overrides. Pure data - no environment access."""

    network_off: bool
    read_only_rootfs: bool
    writes_only_on_mounts: bool
    drop_all_capabilities: bool
    git_mutations_blocked: bool
    image: str
    memory: str
    cpus: float


def resolve_effective_profile(isolation: IsolationConfig | None) -> EffectiveProfile:
    if isolation is None:
        image, memory, cpus = (DEFAULT_DEV_IMAGE_REF, DEFAULT_EXEC_MEMORY,
                               DEFAULT_EXEC_CPUS)
        allow_git = False
    else:
        image = isolation.image or DEFAULT_DEV_IMAGE_REF
        memory = isolation.memory or DEFAULT_EXEC_MEMORY
        cpus = isolation.cpus if isolation.cpus is not None else DEFAULT_EXEC_CPUS
        allow_git = isolation.allow_git_mutations
    return EffectiveProfile(
        network_off=True,
        read_only_rootfs=True,
        writes_only_on_mounts=True,
        drop_all_capabilities=True,
        git_mutations_blocked=not allow_git,
        image=image,
        memory=memory,
        cpus=cpus,
    )


def resolve_sandbox_env(step_env: dict[str, str | None] | None, *,
                        host_env: Mapping[str, str] | None = None,
                        secrets: Mapping[str, str] | None = None,
                        export_root: str | None = None) -> dict[str, str]:
    source = os.environ if host_env is None else host_env
    env = dict(SANDBOX_ENV_BASE)
    declared: set[str] = set()
    for name, value in (step_env or {}).items():
        declared.add(name)
        if value is None:
            if name in source:
                env[name] = source[name]
        else:
            env[name] = value
    for name, value in (secrets or {}).items():
        env[name] = value
    if export_root is not None:
        for name in declared:
            value = env.get(name)
            if isinstance(value, str) and "{export}" in value:
                env[name] = value.replace("{export}", export_root)
    return env


def command_argv(command: str) -> list[str]:
    if needs_shell(command):
        return ["/bin/sh", "-c", command]
    return split_command(command)


def isolation_state_dir(cfg: PipelineConfig) -> Path:
    iso = cfg.isolation or IsolationConfig()
    return Path(iso.state_dir).expanduser()


def resolved_seccomp_profile(cfg: PipelineConfig) -> str | None:
    return resolve_seccomp_profile(
        cfg.isolation.seccomp_profile if cfg.isolation else None)


def resolve_image_ref(image: str, environ: Mapping[str, str] | None = None) -> str:
    src = os.environ if environ is None else environ
    override = src.get(IMAGE_ENV_OVERRIDE)
    if override:
        return override
    if not image:
        raise SandboxError(
            f"AE-SBX-005: no pinned digest published and no "
            f"{IMAGE_ENV_OVERRIDE} override - set {IMAGE_ENV_OVERRIDE} to a "
            "dev image ref (docs/setup.md section 2)")
    return image


class Sandbox(ABC):
    @abstractmethod
    def run(self, request: SandboxExecutionRequest) -> SandboxExecutionResult: ...

    @abstractmethod
    def close(self) -> None: ...

    def cancel(self, reason: str = "cancelled") -> None:
        return None

    def provision(self, setup_cmd: str, *,
                  env: dict[str, str] | None = None) -> None:
        return None

    @property
    def infra_error(self) -> SandboxError | None:
        return None

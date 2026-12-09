"""Public backend plugin contract.

This module is the only import surface a backend plugin needs. It is
deliberately self-contained and imports the Python standard library only:
plugins never import ``fabriek.core``, ``fabriek.engine``, a concrete adapter,
or the view and reporting packages.

The values carry execution facts only. Pipeline traversal, stage routing,
retries, verdicts, run state, fanout grouping, and the view model stay in
Fabriek; a plugin supplies execution mechanics.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Protocol, runtime_checkable

#: The public plugin API version. A plugin declares the major it was built
#: against; Fabriek accepts the same major and rejects a mismatch at load.
API_VERSION = 1

#: The only supported public API major version.
SUPPORTED_API_MAJOR = 1

JsonValue = (
    str | int | float | bool | None
    | list["JsonValue"]
    | Mapping[str, "JsonValue"]
)


class BackendError(Exception):
    """Base class for the public backend error taxonomy.

    Expected conditions raise a subclass so callers can classify them without
    inspecting exception text. No subclass carries a credential value.
    """

    code = "backend-error"


class BackendConfigurationError(BackendError):
    code = "backend-configuration"


class BackendAuthenticationError(BackendError):
    code = "backend-authentication"


class BackendVersionError(BackendError):
    code = "backend-version"


class BackendCapabilityError(BackendError):
    code = "backend-capability"


class BackendExecutionError(BackendError):
    code = "backend-execution"


class BackendTimeoutError(BackendError):
    code = "backend-timeout"


class BackendCancelledError(BackendError):
    code = "backend-cancelled"


class BackendCleanupError(BackendError):
    code = "backend-cleanup"


@dataclass(frozen=True)
class BackendCapabilities:
    """Optional operations a provider advertises.

    Streaming logs are mandatory and are not a capability flag. Capabilities
    grant no authority over orchestration decisions.
    """

    cancellation: bool = True
    workspace_import: bool = False
    workspace_export: bool = True
    remote_durable_status: bool = False

    def supports(self, operation: str) -> bool:
        return bool(getattr(self, operation, False))


def _freeze_json(value: JsonValue) -> JsonValue:
    if isinstance(value, Mapping):
        return MappingProxyType({
            key: _freeze_json(item) for key, item in value.items()
        })
    if isinstance(value, list):
        return tuple(_freeze_json(item) for item in value)
    return value


def _thaw_json(value: JsonValue) -> JsonValue:
    if isinstance(value, Mapping):
        return {key: _thaw_json(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw_json(item) for item in value]
    return value


@dataclass(frozen=True)
class PluginConfig(Mapping[str, JsonValue]):
    """Immutable string-keyed mapping supplied by the operator or pipeline.

    Fabriek checks only that the value is a mapping and passes it to the
    plugin. The plugin defines and validates its own keys, including any
    credential material. Fabriek never merges ``os.environ`` into it.
    """

    _data: Mapping[str, JsonValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        frozen = {
            key: _freeze_json(value) for key, value in self._data.items()
        }
        object.__setattr__(self, "_data", MappingProxyType(frozen))

    def __getitem__(self, key: str) -> JsonValue:
        return self._data[key]

    def __iter__(self):
        return iter(self._data)

    def __len__(self) -> int:
        return len(self._data)

    def as_dict(self) -> dict[str, JsonValue]:
        return {
            key: _thaw_json(value) for key, value in self._data.items()
        }


@dataclass(frozen=True)
class BackendOpenRequest:
    """Open inputs for a run session.

    ``run_id`` is the stable identity of the run: the checkpoint thread ID for
    real pipeline runs. The engine generates it once for a fresh run and
    reuses it unchanged on ``--resume``, and may open a session for the same
    ``run_id`` more than once over the life of the run. A backend must not use
    ``run_id`` alone as a unique lifecycle resource name: include a per-open
    component in every name, or adopt an existing resource, and never delete a
    resource the session does not own. Sessions are never shared across runs
    or fanout entries.
    """

    run_id: str
    workspace: str
    state_dir: str
    config: PluginConfig = field(default_factory=PluginConfig)
    metadata: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class PrepareRequest:
    """Run-scoped workspace preparation inputs."""

    workspace: str
    state_dir: str


@dataclass(frozen=True)
class PreparedWorkspace:
    """Handle to the prepared run workspace."""

    root: str

    def __str__(self) -> str:
        return self.root


@dataclass(frozen=True)
class ExecutionRequest:
    """One prepared operation to execute.

    Carries no inherited environment and no control-plane secret.
    """

    command: str
    cwd: str | None = None
    env: Mapping[str, str] = field(default_factory=dict)
    mounts: tuple[str, ...] = ()
    timeout: float | None = None
    egress: str | None = None
    companions: tuple[str, ...] = ()
    pipeline: str | None = None
    step: str | None = None
    allowlist: tuple[str, ...] = ()
    network: bool = False
    payload: object | None = None


@dataclass(frozen=True)
class BackendResult:
    """Immutable execution facts returned by a session."""

    exit_code: int | None
    stdout: str = ""
    stderr: str = ""
    duration_seconds: float = 0.0
    timed_out: bool = False
    wrote_workspace: bool = False
    backend_name: str = ""

    def succeeded(self) -> bool:
        return self.exit_code == 0 and not self.timed_out


@dataclass(frozen=True)
class ExportRequest:
    """Request to export workspace changes or artifacts for the run."""

    destination: str | None = None


@dataclass(frozen=True)
class ExportReport:
    """Result of an export."""

    exported: bool = False
    detail: str = ""


@dataclass(frozen=True)
class LogEvent:
    """One ordered execution event emitted by a session.

    ``sequence`` is monotonic per session. ``payload`` carries structured data
    when a plain message is not enough. Logs are mandatory.
    """

    sequence: int
    message: str = ""
    timestamp: str = ""
    level: str = "info"
    step: str | None = None
    payload: Mapping[str, JsonValue] | None = None


@dataclass(frozen=True)
class BackendSelection:
    """One backend selection for a run or a whole fanout invocation."""

    name: str
    source: str = "default"

    @classmethod
    def resolve(cls, *, cli: str | None = None,
                pipeline: str | None = None,
                default: str = "docker") -> "BackendSelection":
        if cli:
            return cls(name=cli, source="cli")
        if pipeline:
            return cls(name=pipeline, source="pipeline")
        return cls(name=default, source="default")


@dataclass(frozen=True)
class PluginDescriptor:
    """Immutable metadata for one registered backend plugin."""

    name: str
    api_version: int
    capabilities: BackendCapabilities
    provider_factory: Callable[[], object]
    module_ref: str = ""
    source: str = ""

    @classmethod
    def from_provider(cls, provider: object, *, source: str = "") -> "PluginDescriptor":
        return cls(
            name=str(getattr(provider, "name", "")),
            api_version=int(getattr(provider, "api_version", 0) or 0),
            capabilities=getattr(provider, "capabilities",
                                 BackendCapabilities()),
            provider_factory=lambda p=provider: p,
            module_ref=type(provider).__module__,
            source=source,
        )


@dataclass(frozen=True)
class ConformanceCheck:
    """One named assertion made by the conformance seam."""

    name: str
    passed: bool
    detail: str = ""


@dataclass(frozen=True)
class ConformanceResult:
    """Structured result of :func:`fabriek.plugin.run_conformance`."""

    plugin: str
    api_version: int
    checks: tuple[ConformanceCheck, ...] = ()
    failures: tuple[str, ...] = ()

    @property
    def passed(self) -> bool:
        return not self.failures and all(c.passed for c in self.checks)


ConformanceReport = ConformanceResult


@runtime_checkable
class BackendSession(Protocol):
    """A run-scoped execution handle.

    One per run. It is never reused by another run or another fanout entry.
    ``logs`` is mandatory: a backend that cannot stream ordered events fails
    loudly rather than producing a silent run.
    """

    backend_name: str
    status: str

    def logs(self) -> AsyncIterator[LogEvent]: ...

    async def prepare(self, request: PrepareRequest) -> PreparedWorkspace: ...

    async def provision(self, command: str, env: Mapping[str, str]) -> None: ...

    async def execute(self, request: ExecutionRequest) -> BackendResult: ...

    async def export(self, request: ExportRequest) -> ExportReport: ...

    async def cancel(self, reason: str) -> None: ...

    async def close(self) -> None: ...


@runtime_checkable
class BackendProvider(Protocol):
    """A named factory for one backend family."""

    name: str
    api_version: int
    capabilities: BackendCapabilities

    def open(self, request: BackendOpenRequest) -> BackendSession: ...


@runtime_checkable
class PluginRegistry(Protocol):
    """The public registration surface a backend extension receives.

    A backend extension submits providers through ``add_backend``. A document
    loader uses ``DocumentLoaderRegistry`` from ``fabriek.plugin.loaders``
    instead, because it registers loaders with ``add_document_loader`` rather
    than providers with ``add_backend``.
    """

    def add_backend(self, provider: BackendProvider, *,
                    source: str | None = None) -> None: ...


def check_api_version(api_version: object, *, name: str = "") -> int:
    """Validate a declared public API major version."""
    if not isinstance(api_version, int) or isinstance(api_version, bool):
        raise BackendVersionError(
            f"backend {name or '<unnamed>'!r} must declare an integer "
            f"api_version; Fabriek supports major {SUPPORTED_API_MAJOR}")
    if api_version != SUPPORTED_API_MAJOR:
        raise BackendVersionError(
            f"backend {name or '<unnamed>'!r} declares public API version "
            f"{api_version}, but Fabriek supports major {SUPPORTED_API_MAJOR}")
    return api_version

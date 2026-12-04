"""Pipeline YAML schema and loader. Strict: unknown keys fail at every level."""

from __future__ import annotations

import hashlib
import importlib.metadata
import re
import warnings
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import (BaseModel, ConfigDict, Field, field_validator,
                      model_serializer, model_validator)

from fabriek.core.paths import _has_wildcards, path_excluded, relative_parts

TERMINALS = frozenset({"success", "failure"})
KNOWN_SECRET_PROVIDERS = frozenset({"env", "file", "kubernetes"})
MOUNT_MODES = frozenset({"rw", "ro"})
# Companion names are the stable step-reference and container path key.
COMPANION_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
# The egress preset names the engine ships (BR-9). Config validates the
# name here; the target data lives in engine/presets.py (preset data,
# never mechanism - D-2).
KNOWN_EGRESS_PRESETS = frozenset({"package-registries"})
EGRESS_CLASSES = frozenset({"allowlist", "browser"})
# A cluster egress profile name is an operator-published DNS label. It is
# validated syntactically at load; a custom operator name is deliberately not
# resolved against the local built-in presets here (084 cluster trust model).
EGRESS_PROFILE_NAME_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")

# The neutral default section headings a brief step must emit (046). A
# consumer overrides them via `brief_inputs.sections`; the coverage gate
# and the embedded brief prompt both render from this list.
DEFAULT_BRIEF_SECTIONS = [
    "Repo rules digest",
    "Unit scope digest",
    "Environment facts",
    "Open risks",
]

# 049: a brief step is engine-owned end to end - the capture file and the
# iteration cap are fixed, not configurable. Downstream consumers (capture
# write, hygiene, context, retry classification) keep reading `produces` and
# `max_iterations`; parse-time normalization applies these after validation.
BRIEF_PRODUCES = ["attempt-brief.md"]
BRIEF_MAX_ITERATIONS = 12

# 047: the full SDK reasoning_effort literal, passed through verbatim. The
# engine is provider-generic, so it validates shape only - whether a given
# provider accepts every value (notably "none") is operator risk (D3).
ReasoningEffort = Literal["low", "medium", "high", "xhigh", "none"]


def _validate_mount_path(path: str) -> str:
    """Validate one repo-relative mount path (BR-1.3).

    Rejects (loudly) an empty path, an absolute path, ``..`` traversal,
    and any ``.git`` component. The path is normalised to forward-slash
    form and returned.
    """
    if not isinstance(path, str) or not path.strip():
        raise ValueError("mount path must be a non-empty string")
    p = path.strip()
    if p.startswith(("/", "\\")) or (len(p) > 1 and p[1] == ":"):
        raise ValueError(
            f"mount path {path!r} must be repo-relative (no absolute paths)")
    parts = [seg for seg in p.replace("\\", "/").split("/")
             if seg not in ("", ".")]
    for seg in parts:
        if seg == "..":
            raise ValueError(
                f"mount path {path!r} escapes the repo (no '..' traversal)")
        if seg == ".git":
            raise ValueError(
                f"mount path {path!r} must never name '.git'")
    return "/".join(parts) if parts else "."


def _validate_declared_path(path: str, *, allow_wildcards: bool) -> str:
    """Validate one declared ``caches:``/``sync_excludes:`` entry (028).

    Same repo-relative contract as mount paths: non-empty, no absolute paths,
    no ``..`` traversal, no ``.git`` component. Wildcard
    entries (``sync_excludes:`` only) skip wildcard segments in the literal
    checks; the literal segments still obey the same rules. The normalised
    forward-slash form is returned.
    """
    if not isinstance(path, str) or not path.strip():
        raise ValueError("declared path must be a non-empty string")
    p = path.strip()
    if p.startswith(("/", "\\")) or (len(p) > 1 and p[1] == ":"):
        raise ValueError(
            f"declared path {path!r} must be repo-relative (no absolute paths)")
    parts = [seg for seg in p.replace("\\", "/").split("/")
             if seg not in ("", ".")]
    for seg in parts:
        if allow_wildcards and any(ch in seg for ch in "*?["):
            continue
        if seg == "..":
            raise ValueError(
                f"declared path {path!r} escapes the repo (no '..' traversal)")
        if seg == ".git":
            raise ValueError(
                f"declared path {path!r} must never name '.git'")
    return "/".join(parts) if parts else "."


def parse_egress_target(spec: str) -> tuple[str, int | None]:
    """Parse ``host``, ``host:port``, or ``scheme://host[:port]`` into
    ``(host, port)``. Malformed entries that can never match fail loud
    (BR-6.3)."""
    value = spec.strip()
    if "://" in value:
        value = value.split("://", 1)[1]
    if "/" in value or value == "":
        raise ValueError(
            f"malformed egress target {spec!r}: expected host or host:port")
    # IPv6 literal: [::1]:443
    if value.startswith("["):
        end = value.find("]")
        if end == -1:
            raise ValueError(f"malformed egress target {spec!r}: bad IPv6 literal")
        host = value[1:end]
        rest = value[end + 1:]
        if rest.startswith(":"):
            return host, parse_egress_port(spec, rest[1:])
        if rest:
            raise ValueError(f"malformed egress target {spec!r}")
        return host, None
    if value.count(":") == 1:
        host, port = value.rsplit(":", 1)
        return host, parse_egress_port(spec, port)
    if value.count(":") > 1:
        raise ValueError(f"malformed egress target {spec!r}: ambiguous port")
    return value, None


def parse_egress_port(spec: str, port: str) -> int | None:
    """Validate a target port: numeric and within 1-65535 (BR-6.3)."""
    if port == "":
        raise ValueError(f"malformed egress target {spec!r}: empty port")
    if not port.isdigit():
        raise ValueError(f"malformed egress target {spec!r}: port {port!r} not numeric")
    n = int(port)
    if not 1 <= n <= 65535:
        raise ValueError(f"malformed egress target {spec!r}: port {n} out of range")
    return n


def _validate_egress_target(target: str) -> str:
    """Validate and canonicalise one egress target (BR-6.3/BR-8.4): non-empty,
    scheme stripped, host or host:port shape, port 1-65535. Malformed entries
    fail loud at load, so ``--dry-run`` is a true load-and-validate pass."""
    if not isinstance(target, str) or not target.strip():
        raise ValueError("egress target must be a non-empty string")
    host, port = parse_egress_target(target)
    if port is None:
        return host
    if ":" in host:  # IPv6 literal needs brackets before a port
        return f"[{host}]:{port}"
    return f"{host}:{port}"


class VerdictSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    pass_: str = Field(alias="pass")
    fail: str = Field(alias="fail")
    unverifiable: str | None = None
    env: str | None = None


class Route(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goto: str
    retry: bool = False  # True consumes an attempt; exhaustion routes to failure


RouteTarget = str | Route


def route_target(route: RouteTarget | None) -> str | None:
    if route is None:
        return None
    return route.goto if isinstance(route, Route) else route


class SecretSpec(BaseModel):
    """One ``secrets:`` ref - the locator only, never a value. ``from`` names
    the provider (``env``, ``file``, or ``kubernetes``); ``key`` is that
    provider's locator (for ``env``, the host environment variable and the
    step env name; for ``file``, the JSON file path; for ``kubernetes``, the
    ``<secret-name>/<data-key>`` locator, while the ref name becomes the step
    env name). ``json_key`` selects a key inside the JSON file and is
    file-provider-only. Unknown keys fail at load (extra="forbid")."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    from_: str = Field(alias="from")
    key: str
    json_key: str | None = None

    @field_validator("from_")
    @classmethod
    def _known_provider(cls, v: str) -> str:
        if v not in KNOWN_SECRET_PROVIDERS:
            raise ValueError(
                f"unknown secret provider {v!r} (known: "
                f"{sorted(KNOWN_SECRET_PROVIDERS)})")
        return v

    @field_validator("key")
    @classmethod
    def _nonempty_key(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("secret key must be a non-empty string")
        return v

    @field_validator("json_key")
    @classmethod
    def _nonempty_json_key(cls, v: str | None) -> str | None:
        if v is not None and not v.strip():
            raise ValueError("secret json_key must be a non-empty string")
        return v

    @model_validator(mode="after")
    def _json_key_only_for_file(self) -> "SecretSpec":
        if self.json_key is not None and self.from_ != "file":
            raise ValueError(
                "secret json_key is only valid with the 'file' provider")
        return self

    @model_serializer(mode="wrap")
    def _omit_absent_json_key(self, handler):
        """Keep the pre-058 env-provider dump shape byte-identical."""
        data = handler(self)
        if data.get("json_key") is None:
            data.pop("json_key", None)
        return data


class IsolationConfig(BaseModel):
    """Optional `isolation:` section - configures the always-on sandbox (BR-2).
    Absence means opinionated defaults, never unsandboxed behaviour. Unknown
    keys fail at load (BR-5). `state_dir` is HOST-ONLY (host-side caches +
    audit) and is never mounted into the sandbox (Q1)."""

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def _reject_removed_keys(cls, data: Any) -> Any:
        """052: removed isolation keys fail loud with a migration message."""
        if isinstance(data, dict):
            if "sandbox_venv_dir" in data:
                raise ValueError(
                    "isolation.sandbox_venv_dir was removed: venvs are "
                    "per-run, built by a setup hook into the export; remove "
                    "this key")
            if "refresh" in data:
                raise ValueError(
                    "isolation.refresh was removed: setup now runs fresh at "
                    "every step entry with no stamping; remove this key")
        return data

    image: str | None = None            # per-pipeline override (KD-2 ref rules)
    memory: str | None = None           # override exec container memory
    cpus: float | None = None           # override exec container cpus
    allow_git_mutations: bool = False   # BR-6 knob
    state_dir: str = "~/.fabriek/state"  # host-side caches + audit
    # 023/025: optional host path to a Docker seccomp profile JSON, or a
    # ``bundled:<name>`` sentinel resolved at load to a packaged profile
    # (e.g. ``bundled:chromium-userns``). When set, the exec container runs
    # with ``--security-opt seccomp=<path>`` in place of Docker's default
    # profile, plus ``--cap-add SYS_CHROOT`` (the profile gates chroot(2) on
    # exactly that capability). Used to allow Chromium's namespace sandbox
    # (userns syscalls) under --cap-drop ALL. An unknown sentinel name fails
    # at load naming the known bundled profiles; a raw path is validated by
    # Docker at container-create time, not at load.
    seccomp_profile: str | None = None

    @field_validator("memory")
    @classmethod
    def _check_memory(cls, v: str | None) -> str | None:
        if v is not None and re.fullmatch(r"\d+[kmg]", v) is None:
            raise ValueError(f"memory {v!r} must match ^\\d+[kmg]$")
        return v

    @field_validator("cpus")
    @classmethod
    def _check_cpus(cls, v: float | None) -> float | None:
        if v is not None and v <= 0:
            raise ValueError("cpus must be > 0")
        return v


class MountSpec(BaseModel):
    """One declared mount entry (unit-5): a repo-relative path plus its
    mode. ``ro`` is the default (BR-1.2: only declared outputs and caches
    are ``rw``); validation at construction rejects traversal, ``.git``,
    and host-only dirs (BR-1.3)."""
    model_config = ConfigDict(extra="forbid")

    path: str
    mode: str = "ro"

    @field_validator("path")
    @classmethod
    def _valid_path(cls, v: str) -> str:
        return _validate_mount_path(v)

    @field_validator("mode")
    @classmethod
    def _valid_mode(cls, v: str) -> str:
        if v not in MOUNT_MODES:
            raise ValueError(
                f"mount mode must be 'rw' or 'ro', got {v!r}")
        return v



class CompanionSpec(BaseModel):
    """One declared sibling repository (076): a host path plus an optional
    one-line description. Read-only by construction - there is no ``mode``
    field, and the strict schema rejects one."""

    model_config = ConfigDict(extra="forbid")

    path: str
    description: str = ""

    @field_validator("path")
    @classmethod
    def _nonempty_path(cls, v: str) -> str:
        if not isinstance(v, str) or not v.strip():
            raise ValueError("companion path must be a non-empty string")
        return v.strip()

    @field_validator("description")
    @classmethod
    def _one_line_description(cls, v: str) -> str:
        if not isinstance(v, str):
            raise ValueError("companion description must be a string")
        if "\n" in v or "\r" in v:
            raise ValueError(
                "companion description must be a single line (no newlines)")
        return v.strip()


class EgressSpec(BaseModel):
    """One declared egress policy (unit-5): an explicit class plus preset
    references and/or explicit targets. ``class: browser`` is the explicit
    broad-but-logged browser class (BR-7); the default is a strict
    allowlist (BR-8). Unknown preset names fail at load (BR-8.4)."""
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    class_: str | None = Field(default=None, alias="class")
    presets: list[str] = []
    targets: list[str] = []
    # A run-scoped cluster operator profile. Mutually exclusive with the local
    # class/presets/targets shape; local execution resolves a built-in name.
    profile: str | None = None

    @model_validator(mode="after")
    def _profile_exclusive(self) -> "EgressSpec":
        has_local = bool(self.class_ is not None or self.presets
                         or self.targets)
        if self.profile is not None and has_local:
            raise ValueError(
                "egress profile is mutually exclusive with class, presets, "
                "and targets")
        return self

    @field_validator("profile")
    @classmethod
    def _valid_profile(cls, v: str | None) -> str | None:
        if v is None:
            return None
        if not isinstance(v, str) or not EGRESS_PROFILE_NAME_RE.fullmatch(v):
            raise ValueError(
                f"egress profile must be a lowercase DNS label, got {v!r}")
        return v

    @field_validator("presets", "targets", mode="before")
    @classmethod
    def _coerce_list(cls, v: Any) -> Any:
        return [v] if isinstance(v, str) else v

    @field_validator("class_")
    @classmethod
    def _known_class(cls, v: str | None) -> str | None:
        if v is not None and v not in EGRESS_CLASSES:
            raise ValueError(
                f"egress class must be 'allowlist' or 'browser', got {v!r}")
        return v

    @field_validator("presets")
    @classmethod
    def _known_presets(cls, v: list[str]) -> list[str]:
        for name in v:
            if name not in KNOWN_EGRESS_PRESETS:
                raise ValueError(
                    f"unknown egress preset {name!r} (known: "
                    f"{sorted(KNOWN_EGRESS_PRESETS)})")
        return v

    @field_validator("targets")
    @classmethod
    def _valid_targets(cls, v: list[str]) -> list[str]:
        return [_validate_egress_target(t) for t in v]


class BriefInputsSpec(BaseModel):
    """Optional ``brief_inputs:`` on an agent step (033): the closed input
    list a brief agent digests once per run. ``include`` is repo-relative
    paths/globs (wildcards allowed); ``env_facts`` are the stable environment
    facts handed to the agent verbatim so it never discovers them by running
    commands. Both accept a single string or a list; unknown keys fail at
    load."""

    model_config = ConfigDict(extra="forbid")

    include: list[str] = []
    env_facts: list[str] = []
    sections: list[str] = DEFAULT_BRIEF_SECTIONS

    @field_validator("include", "env_facts", "sections", mode="before")
    @classmethod
    def _coerce_list(cls, v: Any) -> Any:
        return [v] if isinstance(v, str) else v

    @field_validator("include")
    @classmethod
    def _valid_include(cls, v: list[str]) -> list[str]:
        return [_validate_declared_path(p, allow_wildcards=True) for p in v]

    @field_validator("env_facts")
    @classmethod
    def _valid_env_facts(cls, v: list[str]) -> list[str]:
        for fact in v:
            if not isinstance(fact, str) or not fact.strip():
                raise ValueError(
                    "brief_inputs.env_facts entries must be non-empty strings")
        return v

    @field_validator("sections")
    @classmethod
    def _valid_sections(cls, v: list[str]) -> list[str]:
        for section in v:
            if not isinstance(section, str) or not section.strip():
                raise ValueError(
                    "brief_inputs.sections entries must be non-empty strings")
        if not v:
            raise ValueError(
                "brief_inputs.sections must be a non-empty list of headings")
        if len(set(v)) != len(v):
            raise ValueError(
                "brief_inputs.sections entries must be unique")
        return v


class StepConfig(BaseModel):
    """One pipeline step. Its type IS the key it carries: exactly one of
    `agent`, `action`, `command`, or `brief_inputs` - empty values do not
    count, anything else fails to load. See the `kind` property (the single
    discriminator graph-building dispatches on)."""
    model_config = ConfigDict(extra="forbid")

    name: str
    agent: str | None = None
    action: str | None = None
    command: str | None = None  # mechanical step: exit code is the verdict
    params: dict[str, Any] = {}
    produces: list[str] = []  # hygiene-tracked, no verdict parsing
    artifact: str | None = None  # hygiene-tracked AND verdict-parsed
    verdicts: VerdictSpec | None = None
    max_iterations: int | None = None
    timeout: float | None = Field(default=None, gt=0)  # seconds, command steps only
    terminal_timeout: float | None = Field(default=None, gt=0)  # seconds, agent steps only (032)
    finalize_nudge_turns: int | None = Field(default=None, gt=0)  # agent steps only (035)
    brief_inputs: BriefInputsSpec | None = None  # agent steps only (033)
    # 047 (D7) / 054 (D6): per-step opt-in override; unset falls back to the
    # effective profile's value (the named `llms:` profile, else the `llm:`
    # block), else reasoning is off. Full SDK literal, passthrough semantics.
    reasoning_effort: ReasoningEffort | None = None
    # 054 (D3): names a top-level `llms:` profile; the whole profile moves
    # together (model, endpoint, key, effort default). None = the `llm:` block.
    llm: str | None = None
    custom_prompt: str | None = None  # agent steps only (040); file path resolved at load
    env: dict[str, str | None] | None = None  # NFR-1: null = inherit host value
    setup: str | None = None  # command or agent steps; runs fresh at each step entry (052)
    forbidden_commands: list[str] = []  # banned-command regex deny-list (036 D1)
    network: bool = False  # per-stage egress (command/agent + sandbox actions; host-side actions reject at registry time)
    # Re-execute this command step on a resumed run, before re-entering the
    # interrupted/hard-failed step, so gitignored build output is rebuilt.
    rerun_on_resume: bool = False
    # unit-5: per-step mount granularity + egress policy. Empty mounts =
    # strict-by-default (BR-1.1); egress None = strict empty allowlist
    # (BR-8.3). Host-side built-in actions are refused these at registry
    # time (the schema cannot tell host-side from sandbox actions).
    mounts: list[MountSpec] = []
    # 076: named read-only sibling repositories this step may read at
    # /companions/<name>. Agent, command, and sandbox-action steps only.
    companions: list[str] = []
    egress: EgressSpec | None = None
    secrets: list[str] = []  # declared ref names; action steps reject
    on_pass: RouteTarget | None = None
    on_fail: RouteTarget | None = None
    on_unverifiable: RouteTarget | None = None
    on_env: RouteTarget | None = None

    @property
    def kind(self) -> str:
        """The step's type: 'brief', 'agent', 'command', or 'action'. Which
        of the four keys is set is the ONLY signal; validation has already
        guaranteed exactly one is set and non-empty by the time any instance
        exists."""
        if self.brief_inputs is not None:
            return "brief"
        if self.agent is not None:
            return "agent"
        if self.command is not None:
            return "command"
        return "action"

    @model_validator(mode="before")
    @classmethod
    def _reject_removed_keys(cls, data: Any) -> Any:
        """052: removed step keys fail loud with a migration message."""
        if isinstance(data, dict) and "setup_probe" in data:
            raise ValueError(
                "step setup_probe was removed: setup now runs fresh at every "
                "step entry with no stamping; remove this key")
        return data

    @field_validator("produces", mode="before")
    @classmethod
    def _coerce_produces(cls, v: Any) -> Any:
        return [v] if isinstance(v, str) else v

    @field_validator("forbidden_commands", mode="before")
    @classmethod
    def _coerce_forbidden_commands(cls, v: Any) -> Any:
        return [v] if isinstance(v, str) else v

    @field_validator("companions", mode="before")
    @classmethod
    def _coerce_companions(cls, v: Any) -> Any:
        return [v] if isinstance(v, str) else v

    @field_validator("forbidden_commands")
    @classmethod
    def _valid_forbidden_commands(cls, v: list[str]) -> list[str]:
        for pattern in v:
            if not isinstance(pattern, str) or not pattern.strip():
                raise ValueError(
                    "forbidden_commands entries must be non-empty strings")
            try:
                re.compile(pattern)
            except re.error as e:
                raise ValueError(
                    f"forbidden_commands entry {pattern!r} is not a valid "
                    f"regex: {e}") from e
        return v

    @field_validator("custom_prompt")
    @classmethod
    def _nonempty_custom_prompt(cls, v: str | None) -> str | None:
        if v is not None and not v.strip():
            raise ValueError("custom_prompt must be a non-empty string")
        return v

    @model_validator(mode="after")
    def _check_shape(self) -> "StepConfig":
        for key in ("agent", "action", "command"):
            value = getattr(self, key)
            if value is not None and not value.strip():
                raise ValueError(
                    f"step {self.name!r}: {key!r} must be a non-empty string"
                )
        if sum(k is not None for k in
               (self.agent, self.action, self.command, self.brief_inputs)) != 1:
            raise ValueError(
                f"step {self.name!r}: exactly one of 'agent', 'action', "
                "'command', or 'brief_inputs' is required"
            )
        if self.llm is not None:
            if not self.llm.strip():
                raise ValueError(
                    f"step {self.name!r}: 'llm' must be a non-empty profile name"
                )
            if self.kind not in ("agent", "brief"):
                raise ValueError(
                    f"step {self.name!r}: 'llm' names an LLM profile and is "
                    "only allowed on 'agent' or 'brief_inputs' steps"
                )
        if self.brief_inputs is not None:
            if self.produces:
                raise ValueError(
                    f"step {self.name!r}: 'brief_inputs' steps write "
                    f"{BRIEF_PRODUCES[0]!r}; drop 'produces'")
            if self.artifact is not None:
                raise ValueError(
                    f"step {self.name!r}: 'brief_inputs' steps have no "
                    "verdicts; drop 'artifact'")
            if self.verdicts is not None:
                raise ValueError(
                    f"step {self.name!r}: 'brief_inputs' steps have no "
                    "verdicts; drop 'verdicts'")
            if self.params:
                raise ValueError(
                    f"step {self.name!r}: 'brief_inputs' steps take no "
                    "'params'")
            if self.max_iterations is not None:
                raise ValueError(
                    f"step {self.name!r}: 'brief_inputs' steps use the "
                    f"engine cap ({BRIEF_MAX_ITERATIONS}); drop "
                    "'max_iterations'")
            if self.timeout is not None:
                raise ValueError(
                    f"step {self.name!r}: 'timeout' is command-only; drop it "
                    "from a 'brief_inputs' step")
            if self.custom_prompt is not None:
                raise ValueError(
                    f"step {self.name!r}: the brief prompt is engine-owned; "
                    "drop 'custom_prompt'")
            if self.finalize_nudge_turns is not None:
                raise ValueError(
                    f"step {self.name!r}: 'brief_inputs' steps have no "
                    "verdicts; drop 'finalize_nudge_turns'")
            self.produces = list(BRIEF_PRODUCES)
            self.max_iterations = BRIEF_MAX_ITERATIONS
        if self.command is not None:
            for field, empty in (("artifact", None), ("verdicts", None),
                                 ("produces", []), ("params", {}),
                                 ("max_iterations", None)):
                if getattr(self, field) != empty:
                    raise ValueError(
                        f"step {self.name!r}: 'command' steps cannot set {field!r}"
                    )
        if (self.artifact is None) != (self.verdicts is None):
            raise ValueError(
                f"step {self.name!r}: 'artifact' and 'verdicts' must appear together"
            )
        if self.artifact is not None and self.produces:
            raise ValueError(
                f"step {self.name!r}: 'produces' and 'artifact' are mutually exclusive"
            )
        if self.timeout is not None and self.command is None:
            raise ValueError(
                f"step {self.name!r}: 'timeout' requires 'command'"
            )
        if (self.terminal_timeout is not None
                and self.agent is None and self.brief_inputs is None):
            raise ValueError(
                f"step {self.name!r}: 'terminal_timeout' requires 'agent' or "
                "'brief_inputs'"
            )
        if self.finalize_nudge_turns is not None and self.agent is None:
            raise ValueError(
                f"step {self.name!r}: 'finalize_nudge_turns' requires 'agent'"
            )
        if self.finalize_nudge_turns is not None and self.max_iterations is None:
            raise ValueError(
                f"step {self.name!r}: 'finalize_nudge_turns' requires "
                "'max_iterations'"
            )
        if (self.finalize_nudge_turns is not None
                and self.finalize_nudge_turns >= self.max_iterations):
            raise ValueError(
                f"step {self.name!r}: 'finalize_nudge_turns' must be less "
                "than 'max_iterations'"
            )
        if self.custom_prompt is not None and self.agent is None:
            raise ValueError(
                f"step {self.name!r}: 'custom_prompt' requires 'agent'"
            )
        if self.setup is not None and self.command is None and self.agent is None:
            raise ValueError(
                f"step {self.name!r}: 'setup' is only allowed on 'command' or "
                "'agent' steps (052)"
            )
        if self.rerun_on_resume and self.command is None:
            raise ValueError(
                f"step {self.name!r}: 'rerun_on_resume' is only allowed on "
                "'command' steps"
            )
        if self.secrets and self.action is not None:
            raise ValueError(
                f"step {self.name!r}: 'secrets' is only allowed on 'agent' or "
                "'command' steps"
            )
        if self.companions:
            if self.kind not in ("agent", "command", "action"):
                raise ValueError(
                    f"step {self.name!r}: 'companions' is only allowed on "
                    "'agent', 'command', or 'action' steps, not "
                    f"'{self.kind}' steps")
            dupes = sorted(
                {n for n in self.companions
                 if self.companions.count(n) > 1})
            if dupes:
                raise ValueError(
                    f"step {self.name!r}: duplicate companion references "
                    f"{dupes}")
        return self


class LlmConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str
    base_url: str | None = None
    # 058 (D3) / 081: a host-side key mechanism - an environment variable (the
    # existing shape), a secret spec, or both (local env wins, cluster uses
    # the authorized Secret).
    api_key_env: str | None = None
    api_key_secret: SecretSpec | None = None
    # 058 (D2): extra HTTP headers forwarded verbatim to the SDK LLM
    # (``extra_headers``). Empty = no change for every existing pipeline.
    headers: dict[str, str] = Field(default_factory=dict)
    timeout: float | None = None  # omitted → opinionated no-timeout default
    # 047 (D1) / 054 (D6): opt-in passthrough; unset means reasoning is off
    # (the engine forwards none and strips reasoning passback). The SDK
    # "high" default never engages because build_llm always passes the value.
    reasoning_effort: ReasoningEffort | None = None

    @model_validator(mode="after")
    def _at_least_one_api_key_mechanism(self) -> "LlmConfig":
        # 081: a dual reference lets one pipeline serve local execution (env
        # wins) and cluster execution (the authorized Kubernetes Secret wins).
        # At least one must be present; both is valid during that migration.
        if self.api_key_env is None and self.api_key_secret is None:
            raise ValueError(
                "set at least one of 'api_key_env' or 'api_key_secret' on the "
                "llm block")
        return self


class PipelineConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    extensions: list[str] = []
    additional_files: list[str] = []
    # Where consumer `extensions:` modules resolve (work item 020). Must live
    # OUTSIDE the workspace - the host refuses workspace-resident extension and
    # tool-handler modules, so agent-writable files are never imported by the
    # host process.
    extensions_dir: str = "~/.fabriek/extensions"
    env_allowlist: list[str] = []
    llm: LlmConfig
    # 054 (D1): named LLM profiles, each a strict LlmConfig. Optional and
    # purely additive - the `llm:` block above remains the default.
    llms: dict[str, LlmConfig] = {}
    isolation: IsolationConfig | None = None  # None = always-on defaults
    # 076: named read-only sibling checkouts, referenced by step. Resolved
    # at run start / dry run only, never at load.
    companions: dict[str, CompanionSpec] = {}
    state_dir: str = ".pr"  # default relocated to ~/.fabriek/runs/<hash>/ at load
    secrets: dict[str, SecretSpec] = {}  # ref name -> locator; values never appear here
    max_attempts: int = 3
    agents_dir: str
    steps: list[StepConfig] = Field(min_length=1)
    # 021 supply-chain dependency dial: `locked` (default) = the human-owned
    # lockfile is the source of truth and the agent may not add dependencies;
    # `open` = the bootstrap protocol (the agent may add exact-pinned manifest
    # entries for the restore step to fetch). `lockfiles` names the pipeline's
    # declared lockfile(s) - injected into agent context and named by the
    # missing-dependency fail-fast.
    deps_policy: str = "locked"
    lockfiles: list[str] = []
    # 028/052: pipeline-declared toolchain caches (rw bind-mounts from the
    # host-side cache dir ``{isolation.state_dir}/caches/<name>``) and
    # run-wide sync-back excludes (scratch semantics: skipped from both the
    # export copy and sync-back). Both default to [].
    caches: list[str] = []
    sync_excludes: list[str] = []
    # 055: the toolchain profile resolved at load time. Kept on the validated
    # config so the run records which profile supplied its defaults.
    profile: str | None = None

    @field_validator("deps_policy")
    @classmethod
    def _known_deps_policy(cls, v: str) -> str:
        if v not in ("locked", "open"):
            raise ValueError(
                f"deps_policy must be 'locked' or 'open', got {v!r}")
        return v

    @field_validator("lockfiles", mode="before")
    @classmethod
    def _coerce_lockfiles(cls, v: Any) -> Any:
        return [v] if isinstance(v, str) else v

    @field_validator("companions")
    @classmethod
    def _valid_companion_names(
            cls, v: dict[str, CompanionSpec]) -> dict[str, CompanionSpec]:
        for name in v:
            if COMPANION_NAME_RE.fullmatch(name) is None:
                raise ValueError(
                    f"companion name {name!r} must match "
                    "^[a-z0-9][a-z0-9_-]{0,63}$")
        return v

    @field_validator("caches", "sync_excludes", mode="before")
    @classmethod
    def _coerce_declared_paths(cls, v: Any) -> Any:
        return [v] if isinstance(v, str) else v

    @field_validator("caches")
    @classmethod
    def _valid_caches(cls, v: list[str]) -> list[str]:
        return [_validate_declared_path(c, allow_wildcards=False) for c in v]

    @field_validator("sync_excludes")
    @classmethod
    def _valid_sync_excludes(cls, v: list[str]) -> list[str]:
        return [_validate_declared_path(c, allow_wildcards=True) for c in v]

    @field_validator("secrets", mode="before")
    @classmethod
    def _reject_value_shaped_refs(cls, v: Any) -> Any:
        if v is None:
            return {}
        if not isinstance(v, dict):
            raise ValueError(
                "'secrets' must be a mapping of ref name to "
                "{from: ..., key: ...}")
        for name, spec in v.items():
            if not isinstance(spec, dict):
                raise ValueError(
                    f"secret ref {name!r} must be a mapping "
                    "{from: ..., key: ...}, not a literal value - secret "
                    "values never belong in the pipeline yaml")
        return v

    @model_validator(mode="after")
    def _locked_requires_lockfiles(self) -> "PipelineConfig":
        if self.deps_policy == "locked" and not self.lockfiles:
            raise ValueError(
                "deps_policy 'locked' requires at least one entry in "
                "'lockfiles:' - name the lockfile(s) the locked boundary "
                "enforces, or set 'deps_policy: open'")
        return self

    @model_validator(mode="after")
    def _check_llm_profiles(self) -> "PipelineConfig":
        """054 (D5): the registry is additive and referential. A profile
        literally named 'default' is rejected (the `llm:` block already is the
        default), and any step naming an undeclared profile fails at load,
        never mid-run."""
        if "default" in self.llms:
            raise ValueError(
                "'llms' cannot declare a profile named 'default' - the "
                "top-level 'llm:' block is already the default")
        for step in self.steps:
            if step.llm is not None and step.llm not in self.llms:
                raise ValueError(
                    f"step {step.name!r}: unknown LLM profile {step.llm!r} - "
                    f"declared profiles: {sorted(self.llms)}")
        return self

    @model_validator(mode="after")
    def _mounts_avoid_state_dir(self) -> "PipelineConfig":
        """BR-1.3: the host-only run-state dir is never a mount path.
        A relative ``state_dir`` (e.g. ``.pr``) lives inside the
        workspace and must be refused as a mount; the default relocated
        state_dir is absolute/outside the workspace, so relative mount
        paths can never collide with it.
        """
        sd = self.state_dir.strip().rstrip("/\\")
        if not sd or sd in ("/", "."):
            return self
        for step in self.steps:
            for m in step.mounts:
                mp = m.path.rstrip("/")
                if mp == sd or mp.startswith(sd + "/"):
                    raise ValueError(
                        f"step {step.name!r}: mount path {m.path!r} names "
                        f"the host-only state_dir {self.state_dir!r}")
        return self

    @model_validator(mode="after")
    def _mounts_avoid_caches(self) -> "PipelineConfig":
        """028/BR-1.3: a step mount equal to or under a declared cache is
        rejected - the rw cache submount would silently defeat a declared
        ``ro`` mount there. A whole-tree ``.`` mount stays fine (the cache
        submount layers on top)."""
        cache_parts = [relative_parts(c) for c in self.caches if relative_parts(c)]
        if not cache_parts:
            return self
        for step in self.steps:
            for m in step.mounts:
                mp = relative_parts(m.path)
                for cp in cache_parts:
                    if mp[:len(cp)] == cp:
                        raise ValueError(
                            f"step {step.name!r}: mount path {m.path!r} names "
                            f"declared cache {('/'.join(cp))!r}")
        return self

    @model_validator(mode="after")
    def _excludes_avoid_caches(self) -> "PipelineConfig":
        """028: a literal sync-exclude equal to or under a declared cache is
        redundant (caches already behave as scratch) and fails loud. Wildcard
        excludes are skipped - their overlap is fuzzy, not a contradiction."""
        cache_parts = [relative_parts(c) for c in self.caches if relative_parts(c)]
        if not cache_parts:
            return self
        for exclude in self.sync_excludes:
            if _has_wildcards(exclude):
                continue
            ep = relative_parts(exclude)
            for cp in cache_parts:
                if ep[:len(cp)] == cp:
                    raise ValueError(
                        f"sync_excludes entry {exclude!r} is redundant: it is "
                        f"already excluded as declared cache "
                        f"{('/'.join(cp))!r}")
        return self

    @model_validator(mode="after")
    def _warn_shadowed_artifacts(self) -> "PipelineConfig":
        """028: an artifact/produces path matching a sync-exclude would never
        sync back. Non-fatal warning (wildcard overlap is fuzzy, so a hard
        failure would false-positive)."""
        if not self.sync_excludes:
            return self
        for step in self.steps:
            for artifact in list(step.produces) + (
                    [step.artifact] if step.artifact is not None else []):
                if path_excluded(artifact, self.sync_excludes):
                    warnings.warn(
                        f"step {step.name!r}: {artifact!r} matches a "
                        "sync_excludes entry and will never sync back",
                        stacklevel=2)
        return self

    @model_validator(mode="after")
    def _check_graph(self) -> "PipelineConfig":
        names = [s.name for s in self.steps]
        dupes = sorted({n for n in names if names.count(n) > 1})
        if dupes:
            raise ValueError(f"duplicate step names: {dupes}")
        for n in names:
            if n in TERMINALS:
                raise ValueError(f"step name {n!r} collides with a reserved terminal")
        valid = set(names) | TERMINALS
        for step in self.steps:
            for route in (step.on_pass, step.on_fail, step.on_unverifiable,
                          step.on_env):
                target = route_target(route)
                if target is not None and target not in valid:
                    raise ValueError(
                        f"step {step.name!r}: unknown route target {target!r}"
                    )
        for step in self.steps:
            for ref in step.secrets:
                if ref not in self.secrets:
                    raise ValueError(
                        f"step {step.name!r}: secret ref {ref!r} is not "
                        "declared in the top-level 'secrets:' section")
        for step in self.steps:
            for ref in step.companions:
                if ref not in self.companions:
                    raise ValueError(
                        f"step {step.name!r}: companion {ref!r} is not "
                        "declared in the top-level 'companions:' section")
        return self


def _custom_prompt_looks_like_path(value: str) -> bool:
    """040/D2: a value counts as path-shaped when it carries a path
    separator or a file extension (a dot). A path-shaped value that names no
    existing file is a hard error, never silent text."""
    return "/" in value or "\\" in value or Path(value.rstrip(".")).suffix != ""


def _require_inside_clone(path: Path, clone_root: Path, *,
                          label: str) -> None:
    """Refuse a resolved path that escapes the cluster's worker clone.

    A symlink retargeted after the initial read is caught by resolving the
    final target, not the lexical path.
    """
    root = Path(clone_root).resolve()
    try:
        Path(path).resolve().relative_to(root)
    except ValueError as exc:
        raise ValueError(
            f"{label} {path!s} escapes the cluster clone {root}") from exc


def resolve_custom_prompt(value: str, pipeline_dir: Path, step_name: str, *,
                          clone_root: Path | None = None) -> str:
    """Resolve a ``custom_prompt`` value (040/D2): an existing file
    (relative to the pipeline's directory, or absolute) is read as the
    prompt; any other value is literal text. A path-shaped value that names
    no file fails loud, naming the path.

    With ``clone_root`` (cluster execution) an absolute or escaping value is
    refused before ``is_file`` or ``read_text`` runs, so no host file can
    reach ``build_context``.
    """
    candidate = Path(value)
    if clone_root is not None and candidate.is_absolute():
        raise ValueError(
            f"step {step_name!r}: 'custom_prompt' {value!r} is absolute; "
            "cluster runs read prompts only from the worker clone")
    path = candidate if candidate.is_absolute() else pipeline_dir / candidate
    if clone_root is not None:
        _require_inside_clone(path, Path(clone_root),
                              label=f"step {step_name!r} custom_prompt")
    if path.is_file():
        return path.read_text(encoding="utf-8")
    if _custom_prompt_looks_like_path(value):
        raise ValueError(
            f"step {step_name!r}: 'custom_prompt' file not found: {value}")
    return value


def default_state_dir(pipeline_path: Path) -> str:
    """The new run-state default (Q1): checkpoint DB + last-error.md live OUTSIDE
    the workspace mount, under ~/.fabriek/runs/<pipeline-hash>/ where
    pipeline-hash is the first 12 chars of the sha256 of the absolute
    pipeline-file path. Explicit `state_dir:` configs keep working unchanged."""
    digest = hashlib.sha256(
        str(Path(pipeline_path).resolve()).encode("utf-8")).hexdigest()[:12]
    return str(Path("~/.fabriek/runs").expanduser() / digest)


def load_config(path: Path, *, clone_root: Path | None = None) -> PipelineConfig:
    path = Path(path)
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(
            f"pipeline config must be a mapping, got {type(data).__name__}: {path}"
        )
    profile_ref = data.pop("profile", None)
    if profile_ref is not None:
        from fabriek.core.profiles import (
            ProfileError,
            load_profile,
            merge_profile,
            resolve_profile_ref,
        )

        try:
            from fabriek.core.profiles import _is_path_shaped

            if clone_root is not None and _is_path_shaped(str(profile_ref)):
                raise ProfileError(
                    f"profile {profile_ref!r} is a filesystem path; cluster "
                    "runs may use only a packaged profile name")
            installed = importlib.metadata.version("fabriek")
            reference = resolve_profile_ref(path.parent, str(profile_ref))
            profile = load_profile(reference, installed)
            data = merge_profile(data, profile)
        except ProfileError as exc:
            raise ValueError(f"pipeline {path}: {exc}") from exc
        data["profile"] = profile_ref
    if "state_dir" not in data:
        data["state_dir"] = default_state_dir(path)
    cfg = PipelineConfig.model_validate(data)
    pipeline_dir = path.resolve().parent
    for step in cfg.steps:
        if step.custom_prompt is not None:
            step.custom_prompt = resolve_custom_prompt(
                step.custom_prompt, pipeline_dir, step.name,
                clone_root=clone_root)
    return cfg

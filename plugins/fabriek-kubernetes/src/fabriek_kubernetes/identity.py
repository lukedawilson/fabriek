"""Deterministic Kubernetes names, labels, and selectors.

The run identity is the checkpoint thread ID from ``BackendOpenRequest.run_id``.
Every resource carries run, session, and role labels; a cleanup or reaper
selector always includes the run and session labels.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from fabriek.plugin import BackendOpenRequest
from fabriek.plugin import BackendConfigurationError

from .settings import KubernetesSettings

_INVALID = re.compile(r"[^a-z0-9-]+")
_MAX = 63
_PREFIX = "fk-"


def normalize(value: str, *, limit: int = _MAX) -> str:
    """Lower-case, DNS-safe, deterministic, at most ``limit`` characters."""
    raw = str(value).strip().lower()
    slug = _INVALID.sub("-", raw).strip("-") or "x"
    if len(slug) <= limit:
        return slug
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8]
    head = slug[: max(1, limit - 9)].rstrip("-")
    return f"{head}-{digest}"


def validate_run_id(run_id: str) -> str:
    if not isinstance(run_id, str) or not run_id:
        raise BackendConfigurationError("run_id must be a non-empty string")
    if "/" in run_id or "\\" in run_id or any(ord(c) < 32 for c in run_id):
        raise BackendConfigurationError(
            "run_id must not contain path separators or control characters")
    return run_id


@dataclass(frozen=True)
class ResourceIdentity:
    run: str
    session: str
    entry: str
    namespace: str

    @classmethod
    def create(cls, request: BackendOpenRequest,
               settings: KubernetesSettings,
               *, session_id: str | None = None) -> "ResourceIdentity":
        run = validate_run_id(request.run_id)
        entry = str(request.metadata.get("entry", "") or request.run_id)
        session = session_id or hashlib.sha256(
            f"{run}:{id(request)}".encode("utf-8")).hexdigest()[:16]
        return cls(
            run=run,
            session=session,
            entry=entry,
            namespace=settings.namespace,
        )

    def name(self, role: str, *, step: str = "", execution: int = 0) -> str:
        parts = [role, self.run, self.session]
        if step:
            parts.append(step)
        if execution:
            parts.append(str(execution))
        return normalize(_PREFIX + "-".join(parts))

    def labels(self, role: str, *, step: str = "",
               execution: int = 0,
               extra: Mapping[str, str] | None = None) -> Mapping[str, str]:
        labels = {
            "app.kubernetes.io/name": "fabriek-kubernetes",
            "app.kubernetes.io/managed-by": "fabriek-kubernetes",
            "fabriek.io/run": normalize(self.run),
            "fabriek.io/session": normalize(self.session),
            "fabriek.io/entry": normalize(self.entry),
            "fabriek.io/role": normalize(role),
        }
        if step:
            labels["fabriek.io/step"] = normalize(step)
        if execution:
            labels["fabriek.io/execution"] = str(execution)
        if extra:
            for key, value in extra.items():
                labels[key] = normalize(value)
        return MappingProxyType(labels)

    def run_selector(self) -> str:
        """A run-only selector for ledger-less orphan discovery.

        It intentionally omits the session label so resources left by an
        earlier process for the same run are discovered and preserved.
        """
        return ",".join([
            "app.kubernetes.io/managed-by=fabriek-kubernetes",
            f"fabriek.io/run={normalize(self.run)}",
        ])

    def selector(self, *, role: str | None = None,
                 session: str | None = None,
                 run: str | None = None) -> str:
        parts = [
            "app.kubernetes.io/managed-by=fabriek-kubernetes",
            f"fabriek.io/run={normalize(run or self.run)}",
            f"fabriek.io/session={normalize(session or self.session)}",
        ]
        if role:
            parts.append(f"fabriek.io/role={normalize(role)}")
        return ",".join(parts)

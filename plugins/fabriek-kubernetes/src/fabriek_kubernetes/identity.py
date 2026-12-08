"""Deterministic names, labels, and selectors for Kubernetes resources.

Every resource the plugin creates carries the full identity labels. A cleanup
or reaper selector always includes the managed-by, scope, run, and session
labels so a scope-only selector can never delete another run's resources.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

from fabriek.plugin import BackendOpenRequest

from .settings import KubernetesSettings

MANAGED_BY = "fabriek-kubernetes"
APP_NAME = "fabriek"

_DNS_SAFE_RE = re.compile(r"[^a-z0-9-]+")


def _normalise(value: str, *, fallback: str = "x") -> str:
    lowered = _DNS_SAFE_RE.sub("-", value.lower()).strip("-")
    return lowered or fallback


def _truncate_label(value: str, limit: int, *, fallback: str = "x") -> str:
    return _normalise(value, fallback=fallback)[:limit].rstrip("-") or fallback


def compute_scope(*, workspace: str, pipeline_path: str | None,
                  namespace: str, run_scope: str | None) -> str:
    """Stable scope hash so a resumed attempt finds the prior resources."""
    resolved = str(Path(workspace).resolve())
    material = "\x00".join([
        resolved,
        pipeline_path or "",
        namespace,
        run_scope or "",
    ])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]


def workspace_hash(workspace: str) -> str:
    return hashlib.sha256(
        str(Path(workspace).resolve()).encode("utf-8")).hexdigest()[:12]


@dataclass(frozen=True)
class ResourceIdentity:
    scope: str
    run: str
    session: str
    entry: str
    namespace: str

    @classmethod
    def create(cls, request: BackendOpenRequest,
               settings: KubernetesSettings) -> "ResourceIdentity":
        pipeline_path = request.metadata.get("pipeline_path")
        scope = compute_scope(
            workspace=request.workspace, pipeline_path=pipeline_path,
            namespace=settings.namespace, run_scope=settings.run_scope)
        return cls(
            scope=scope,
            run=_truncate_label(request.run_id or "run", 16),
            session=uuid.uuid4().hex,
            entry=workspace_hash(request.workspace),
            namespace=settings.namespace,
        )

    @classmethod
    def from_ledger(cls, entry, namespace: str) -> "ResourceIdentity":
        return cls(
            scope=entry.scope,
            run=entry.run,
            session=entry.session,
            entry=entry.entry,
            namespace=namespace,
        )

    def name(self, role: str, *, step: str = "", execution: int = 0) -> str:
        parts = ["fk", _normalise(role)[:10], self.scope[:8],
                 self.run[:6], self.session[:6]]
        if step:
            parts.append(_normalise(step)[:8])
        if execution:
            parts.append(str(execution))
        name = "-".join(parts)
        return name[:63].rstrip("-")

    def labels(self, role: str, *, step: str = "",
               execution: int = 0) -> dict[str, str]:
        labels = {
            "app.kubernetes.io/name": APP_NAME,
            "app.kubernetes.io/managed-by": MANAGED_BY,
            "fabriek.io/scope": self.scope,
            "fabriek.io/run": self.run,
            "fabriek.io/session": self.session,
            "fabriek.io/entry": self.entry,
            "fabriek.io/role": role,
        }
        if step:
            labels["fabriek.io/step"] = _truncate_label(step, 63)
        if execution:
            labels["fabriek.io/execution"] = str(execution)
        return labels

    def selector(self, *, role: str | None = None,
                 step: str | None = None) -> str:
        parts = [
            f"app.kubernetes.io/managed-by={MANAGED_BY}",
            f"fabriek.io/scope={self.scope}",
            f"fabriek.io/run={self.run}",
            f"fabriek.io/session={self.session}",
        ]
        if role is not None:
            parts.append(f"fabriek.io/role={role}")
        if step is not None:
            parts.append(f"fabriek.io/step={_truncate_label(step, 63)}")
        return ",".join(parts)

"""Deterministic cluster, run, and profile keys.

The run id is the checkpoint thread ID. There is no workspace scope hash and
no per-workspace scope label. Long values are hashed and every name is
normalized to at most 63 characters.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass


def normalize_name(value: str, *, limit: int = 63) -> str:
    import re
    slug = re.sub(r"[^a-z0-9-]+", "-", str(value).lower()).strip("-") or "x"
    if len(slug) <= limit:
        return slug
    digest = hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:8]
    return f"{slug[: limit - 9].rstrip('-')}-{digest}"


@dataclass(frozen=True)
class ClusterIdentity:
    value: str

    @classmethod
    def compute(cls, api_server_url: str, ca_data: str,
                cluster_name: str) -> "ClusterIdentity":
        digest = hashlib.sha256(
            f"{api_server_url}|{ca_data}|{cluster_name}".encode("utf-8")
        ).hexdigest()[:16]
        return cls(digest)


@dataclass(frozen=True)
class RunKey:
    cluster_id: str
    namespace: str
    run_id: str

    def lease_name(self) -> str:
        return normalize_name(f"fk-lock-run-{self.run_id}")

    def reference_name(self, session_id: str) -> str:
        return normalize_name(f"fk-runref-{self.run_id}-{session_id}")

    def ledger_token(self) -> str:
        return hashlib.sha256(self.run_id.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ProfileKey:
    cluster_id: str
    namespace: str
    profile_label: str

    def lease_name(self) -> str:
        return normalize_name(f"fk-lock-profile-{self.profile_label}")


def validate_run_id(run_id: str) -> str:
    from fabriek.plugin import BackendConfigurationError
    if not run_id:
        raise BackendConfigurationError("run_id must not be empty")
    if "/" in run_id or "\\" in run_id or any(ord(c) < 32 for c in run_id):
        raise BackendConfigurationError(
            "run_id must not contain path separators or control characters")
    return run_id

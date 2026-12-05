"""Bearer-token authentication for the cluster control plane (plan 074).

The API merges two token maps: viewer entries from ``FABRIEK_API_TOKENS`` and
worker/retention entries from ``FABRIEK_SYSTEM_TOKENS``. A token is the
identity: every route derives the tenant, owner, and role from it instead of
trusting request bodies or headers. Workers and retention hold one token in
``FABRIEK_API_TOKEN``; the viz only ever sees the viewer map.
"""

from __future__ import annotations

import hmac
import json
import os
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Iterable, Mapping

ROLES = ("viewer", "worker", "retention")
SCOPES = ("tenant", "all")
API_TOKENS_ENV = "FABRIEK_API_TOKENS"
SYSTEM_TOKENS_ENV = "FABRIEK_SYSTEM_TOKENS"
SINGLE_TOKEN_ENV = "FABRIEK_API_TOKEN"

SESSION_TTL_SECONDS = 12 * 60 * 60
MAX_SESSIONS_PER_IDENTITY = 8

_ROLES_BY_VAR = {API_TOKENS_ENV: ("viewer",),
                 SYSTEM_TOKENS_ENV: ("worker", "retention")}
_DEFAULT_ROLE_BY_VAR = {API_TOKENS_ENV: "viewer", SYSTEM_TOKENS_ENV: "worker"}


class TokenConfigError(RuntimeError):
    """A missing or malformed token map."""


@dataclass(frozen=True)
class Identity:
    """The tenant, owner, and role a token stands for."""

    token: str
    tenant_id: str
    owner_id: str = ""
    role: str = "viewer"
    scope: str = "tenant"

    def tenant_matches(self, tenant_id: str) -> bool:
        return self.scope == "all" or self.tenant_id == tenant_id

    def owner_matches(self, tenant_id: str, owner_id: str) -> bool:
        return (self.tenant_matches(tenant_id)
                and self.owner_id == owner_id)

    def may_view(self, *, tenant_id: str, owner_id: str) -> bool:
        if not self.tenant_matches(tenant_id):
            return False
        if self.role == "viewer":
            return self.owner_id == owner_id
        return True

    def may_cancel(self, *, tenant_id: str, owner_id: str) -> bool:
        return self.may_view(tenant_id=tenant_id, owner_id=owner_id)

    def may_mutate(self, *, tenant_id: str) -> bool:
        """Worker-only mutations, scoped to the token's tenant."""
        return self.role == "worker" and self.tenant_matches(tenant_id)

    def may_delete(self, *, tenant_id: str) -> bool:
        if self.role == "retention":
            return self.tenant_matches(tenant_id)
        return self.role == "worker" and self.tenant_matches(tenant_id)


class SessionMap:
    """Opaque server-side viewer sessions with an absolute TTL.

    The browser holds only a random session id, never the bearer token. The
    map is process-local (a viz restart logs everyone out) and bounds each
    identity key ``(tenant_id, owner_id, role, scope)`` to
    ``max_sessions_per_identity`` live sessions, evicting that identity's
    oldest only. One viewer can therefore never evict another viewer's
    sessions.
    """

    def __init__(self, *, ttl_seconds: int = SESSION_TTL_SECONDS,
                 max_sessions_per_identity: int = MAX_SESSIONS_PER_IDENTITY,
                 clock=time.monotonic):
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive")
        if max_sessions_per_identity <= 0:
            raise ValueError("max_sessions_per_identity must be positive")
        self._ttl = ttl_seconds
        self._cap = max_sessions_per_identity
        self._clock = clock
        self._lock = threading.Lock()
        self._sessions: dict[str, tuple[Identity, float, int]] = {}
        self._order = 0

    @staticmethod
    def _identity_key(identity: Identity) -> tuple[str, str, str, str]:
        return (identity.tenant_id, identity.owner_id, identity.role,
                identity.scope)

    def _purge_expired(self, now: float) -> None:
        expired = [session_id
                   for session_id, (_identity, expires_at, _order)
                   in self._sessions.items()
                   if expires_at <= now]
        for session_id in expired:
            del self._sessions[session_id]

    def create(self, identity: Identity) -> str:
        now = self._clock()
        with self._lock:
            self._purge_expired(now)
            key = self._identity_key(identity)
            mine = [(session_id, order)
                    for session_id, (held, _expires, order)
                    in self._sessions.items()
                    if self._identity_key(held) == key]
            if len(mine) >= self._cap:
                oldest = min(mine, key=lambda item: item[1])[0]
                del self._sessions[oldest]
            while True:
                session_id = secrets.token_urlsafe(32)
                if session_id not in self._sessions:
                    break
            self._order += 1
            self._sessions[session_id] = (identity, now + self._ttl,
                                          self._order)
            return session_id

    def identity(self, session_id: str | None) -> Identity | None:
        if not session_id:
            return None
        now = self._clock()
        with self._lock:
            entry = self._sessions.get(session_id)
            if entry is None:
                return None
            identity, expires_at, _order = entry
            if expires_at <= now:
                del self._sessions[session_id]
                return None
            return identity

    def delete(self, session_id: str | None) -> None:
        if not session_id:
            return
        with self._lock:
            self._sessions.pop(session_id, None)


class TokenMap:
    """An immutable token-to-identity lookup with constant-time comparison."""

    def __init__(self, entries: Mapping[str, Identity]):
        self._entries = dict(entries)

    def __len__(self) -> int:
        return len(self._entries)

    def identities(self) -> Iterable[Identity]:
        return tuple(self._entries.values())

    def identity_for_token(self, token: str | None) -> Identity | None:
        if not token:
            return None
        candidate_bytes = token.encode("utf-8", "surrogatepass")
        matched: Identity | None = None
        # Compare against every entry so the timing does not reveal which
        # token matched (or how close an attacker's guess was). Compare bytes:
        # hmac.compare_digest raises TypeError for non-ASCII str values, which
        # would crash the request instead of returning a clean 401.
        for candidate, identity in self._entries.items():
            if hmac.compare_digest(
                    candidate.encode("utf-8", "surrogatepass"),
                    candidate_bytes):
                matched = identity
        return matched

    def authenticate(self, authorization: str | None) -> Identity | None:
        return self.identity_for_token(bearer_token(authorization))


def bearer_token(authorization: str | None) -> str:
    if not authorization:
        return ""
    parts = authorization.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return ""
    return parts[1].strip()


def _parse_var(var: str, raw: str,
               existing: Mapping[str, Identity]) -> dict[str, Identity]:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise TokenConfigError(f"{var}: invalid JSON: {exc}") from exc
    if not isinstance(data, dict) or not data:
        raise TokenConfigError(
            f"{var}: expected a non-empty JSON object of token entries")
    allowed_roles = _ROLES_BY_VAR[var]
    default_role = _DEFAULT_ROLE_BY_VAR[var]
    parsed: dict[str, Identity] = {}
    for position, (token, spec) in enumerate(data.items(), start=1):
        if not isinstance(token, str) or not token:
            raise TokenConfigError(f"{var}: token keys must be non-empty strings")
        if token in existing or token in parsed:
            raise TokenConfigError(
                f"{var}: entry {position} is defined more than once")
        if not isinstance(spec, dict):
            raise TokenConfigError(
                f"{var}: entry {position} must be an object")
        tenant_id = str(spec.get("tenant_id") or "").strip()
        if not tenant_id:
            raise TokenConfigError(
                f"{var}: entry {position} is missing tenant_id")
        role = str(spec.get("role") or default_role)
        if role not in ROLES:
            raise TokenConfigError(f"{var}: unknown role {role!r}")
        if role not in allowed_roles:
            raise TokenConfigError(
                f"{var}: role {role!r} is not allowed in this map "
                f"(allowed: {', '.join(allowed_roles)})")
        owner_id = str(spec.get("owner_id") or "").strip()
        if role == "viewer" and not owner_id:
            raise TokenConfigError(
                f"{var}: entry {position} viewer token requires owner_id")
        scope = str(spec.get("scope") or "tenant")
        if scope not in SCOPES:
            raise TokenConfigError(f"{var}: unknown scope {scope!r}")
        if role == "viewer" and scope != "tenant":
            raise TokenConfigError(
                f"{var}: entry {position} viewer token cannot use "
                f"scope {scope!r}")
        parsed[token] = Identity(token=token, tenant_id=tenant_id,
                                 owner_id=owner_id, role=role, scope=scope)
    return parsed


def load_token_map(environ: Mapping[str, str] | None = None) -> TokenMap:
    """Build the merged viewer + system map, failing fast when empty."""
    env = os.environ if environ is None else environ
    entries: dict[str, Identity] = {}
    for var in (API_TOKENS_ENV, SYSTEM_TOKENS_ENV):
        raw = env.get(var)
        if not raw:
            continue
        entries.update(_parse_var(var, raw, entries))
    if not entries:
        raise TokenConfigError(
            f"set {API_TOKENS_ENV} and/or {SYSTEM_TOKENS_ENV}")
    return TokenMap(entries)


def viewer_token_map_from_env(environ: Mapping[str, str] | None = None
                              ) -> TokenMap:
    """The viz only ever gets the viewer map; it never sees system tokens."""
    env = os.environ if environ is None else environ
    raw = env.get(API_TOKENS_ENV)
    if not raw:
        raise TokenConfigError(f"{API_TOKENS_ENV} is not set")
    return TokenMap(_parse_var(API_TOKENS_ENV, raw, {}))


def api_token_from_env(environ: Mapping[str, str] | None = None, *,
                       var: str = SINGLE_TOKEN_ENV) -> str:
    env = os.environ if environ is None else environ
    token = (env.get(var) or "").strip()
    if not token:
        raise TokenConfigError(f"{var} is not set")
    return token

"""Submission API: a stdlib ThreadingHTTPServer over the run store.

The API is the only writer of the run store (NFR-Q4). It accepts run
requests, hands workers claimable runs, records state transitions and step
results, and applies cancellations. JSON in, JSON out; no web framework.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import uuid
from http import HTTPStatus
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

from .auth import Identity, TokenMap, load_token_map
from .run_store import (CURRENT_SUBMISSION_VERSION, Run, RunState, RunStore,
                        StaleLeaseError, StepRecord, StepState, StoreError,
                        is_current_run, legacy_resources_retired,
                        validate_git_ref, validate_repo_url)

MAX_BODY_BYTES = 1_000_000


def run_payload(run: Run) -> dict[str, Any]:
    return {
        "run_id": run.run_id,
        "tenant_id": run.tenant_id,
        "owner_id": run.owner_id,
        "repo_url": run.repo_url,
        "git_ref": run.git_ref,
        "pipeline_path": run.pipeline_path,
        "state": run.state.value,
        "branch": run.branch,
        "worker_id": run.worker_id,
        "lease_heartbeat": run.lease_heartbeat,
        "created_at": run.created_at,
        "completed_at": run.completed_at,
        "secret_refs": list(run.secret_refs),
        "overrides": run.overrides,
        "commit_sha": run.commit_sha,
        "fencing_token": run.fencing_token,
    }


def step_payload(step: StepRecord) -> dict[str, Any]:
    return {
        "run_id": step.run_id,
        "step_name": step.step_name,
        "state": step.state.value,
        "pod_name": step.pod_name,
        "pod_namespace": step.pod_namespace,
        "image_digest": step.image_digest,
        "attempt": step.attempt,
        "started_at": step.started_at,
        "finished_at": step.finished_at,
        "exit_code": step.exit_code,
        "log_ref": step.log_ref,
        "gate_verdict": step.gate_verdict,
    }


PRIVILEGED_OVERRIDE_KEYS = ("state_dir", "workspace", "pod_workspace",
                            "manage_namespace")
CLUSTER_SECRET_FROM = "kubernetes"
TENANT_LOCATOR_PREFIX = "tenant/"


def _validate_tenant_locator(key: Any, *, label: str) -> None:
    text = str(key or "")
    if not text.startswith(TENANT_LOCATOR_PREFIX) or text == TENANT_LOCATOR_PREFIX:
        raise ValueError(
            f"{label} must use the logical 'tenant/<key>' locator; got "
            f"{key!r}")


def _validate_llm_auth_entry(entry: Any, *, label: str) -> None:
    if not isinstance(entry, dict):
        raise ValueError(f"{label} credential map must be an object")
    env = entry.get("api_key_env")
    secret = entry.get("api_key_secret")
    if env is not None and secret is None:
        raise ValueError(
            f"{label} sets api_key_env without an api_key_secret; cluster "
            "execution never reads the worker environment")
    if secret is None:
        return
    if not isinstance(secret, dict) or secret.get("from") != CLUSTER_SECRET_FROM:
        raise ValueError(
            f"{label} api_key_secret must use 'from: kubernetes'")
    _validate_tenant_locator(secret.get("key"),
                             label=f"{label} api_key_secret")


def _uses_tenant_locator(overrides: dict[str, Any]) -> bool:
    secrets = overrides.get("secrets") or {}
    for spec in secrets.values():
        if (isinstance(spec, dict)
                and str(spec.get("key") or "").startswith(TENANT_LOCATOR_PREFIX)):
            return True
    auth = overrides.get("llm_auth") or {}
    entries = [auth.get("default") or {}]
    entries.extend((auth.get("profiles") or {}).values())
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        secret = entry.get("api_key_secret")
        if (isinstance(secret, dict)
                and str(secret.get("key") or "").startswith(
                    TENANT_LOCATOR_PREFIX)):
            return True
    for ref_key in ("git_token_ref", "github_token_ref", "teams_webhook_ref"):
        ref = overrides.get(ref_key)
        if ref and str(ref).startswith(TENANT_LOCATOR_PREFIX):
            return True
    return False


def extract_run_profile(overrides: dict[str, Any]) -> str | None:
    """Resolve the single run-scoped profile every declaring step names.

    A cluster submission cannot supply raw egress authority (class, presets,
    targets, CIDRs, or raw hostnames). Every step that declares ``egress``
    must name the same profile; a step with no egress inherits it.
    """
    profiles: set[str] = set()
    for entry in overrides.get("steps") or []:
        if not isinstance(entry, dict):
            continue
        if entry.get("egress") is not None:
            raise ValueError(
                "a cluster submission may not carry raw egress; select one "
                "operator profile with egress.profile")
        profile = entry.get("egress_profile")
        if profile is None:
            continue
        if not isinstance(profile, str) or not profile:
            raise ValueError("egress_profile must be a non-empty string")
        profiles.add(profile)
    if len(profiles) > 1:
        raise ValueError(
            "a run may select exactly one egress profile; got "
            f"{sorted(profiles)}")
    return next(iter(profiles)) if profiles else None


def validate_submission(body: dict[str, Any], *,
                        tenant_map: Any = None,
                        allowed_profiles: Any = None) -> None:
    """Authorize one submission before anything is persisted.

    The API is authoritative: a direct caller cannot persist a legacy or
    hand-crafted row, a worker-path override, an env/file secret, a physical
    Secret name, or an env-only LLM credential.
    """
    overrides = body.get("overrides") or {}
    if not isinstance(overrides, dict):
        raise ValueError("overrides must be a JSON object")
    if overrides.get("submission_version") != CURRENT_SUBMISSION_VERSION:
        raise ValueError(
            f"submission_version {CURRENT_SUBMISSION_VERSION} is required; a "
            "legacy or unsupported row is read-only history - submit new "
            f"work as a version-{CURRENT_SUBMISSION_VERSION} run")
    if "legacy_resources_retired" in overrides:
        raise ValueError(
            "legacy_resources_retired is an operator-only marker and is never "
            "accepted from a submission")
    if overrides.get("companions"):
        raise ValueError(
            "cluster runs do not support companion repositories: companions "
            "are host-directory mounts with environment expansion - remove "
            "companions or run locally")
    for key in PRIVILEGED_OVERRIDE_KEYS:
        if key in overrides:
            raise ValueError(
                f"override {key!r} is not accepted: cluster paths are derived "
                "by the worker")
    pipeline_path = body.get("pipeline_path")
    if pipeline_path is not None and Path(str(pipeline_path)).is_absolute():
        raise ValueError(
            "pipeline_path must be repo-relative; an absolute host path is "
            "never read by a cluster worker")
    pipeline_relpath = overrides.get("pipeline_relpath")
    if not pipeline_relpath or Path(str(pipeline_relpath)).is_absolute():
        raise ValueError(
            "a version-2 submission must carry a repo-relative "
            "pipeline_relpath so the worker can verify the committed pipeline")
    profile = extract_run_profile(overrides)
    if profile is not None and allowed_profiles is not None:
        if profile not in set(allowed_profiles):
            raise ValueError(
                f"egress profile {profile!r} is not in the operator allowlist "
                f"FABRIEK_EGRESS_PROFILES")
    secrets = overrides.get("secrets") or {}
    if not isinstance(secrets, dict):
        raise ValueError("overrides.secrets must be a JSON object")
    for ref, spec in secrets.items():
        if not isinstance(spec, dict):
            raise ValueError(f"secret {ref!r} must be an object")
        if spec.get("from") != CLUSTER_SECRET_FROM:
            raise ValueError(
                f"secret {ref!r} must use 'from: kubernetes'; a cluster "
                "worker has no local env/file provider")
        _validate_tenant_locator(spec.get("key"),
                                 label=f"secret {ref!r}")
    for ref_key in ("git_token_ref", "github_token_ref", "teams_webhook_ref"):
        ref = overrides.get(ref_key)
        if ref and ref not in secrets and not str(ref).startswith(
                TENANT_LOCATOR_PREFIX):
            raise ValueError(
                f"{ref_key} {ref!r} must name a declared cluster secret or a "
                "'tenant/<key>' alias")
    auth = overrides.get("llm_auth") or {}
    if not isinstance(auth, dict):
        raise ValueError("overrides.llm_auth must be a JSON object")
    if auth:
        _validate_llm_auth_entry(auth.get("default") or {}, label="llm")
        profiles = auth.get("profiles") or {}
        if not isinstance(profiles, dict):
            raise ValueError("overrides.llm_auth.profiles must be an object")
        for name, entry in profiles.items():
            _validate_llm_auth_entry(entry, label=f"llm profile {name!r}")
    if tenant_map is not None and _uses_tenant_locator(overrides):
        from fabriek.engine.secrets import SecretResolutionError

        tenant = str(body.get("tenant_id") or "")
        try:
            tenant_map.secret_for(tenant)
        except SecretResolutionError as exc:
            raise ValueError(
                f"tenant {tenant!r} has no mapped Kubernetes Secret; the "
                "operator must map it with cluster apply --tenant-secret") from exc


class SubmissionApi:
    """Route table over one :class:`RunStore`."""

    def __init__(self, store: RunStore,
                 autoscale: Callable[[int], None] | None = None,
                 tenant_map: Any = None,
                 egress: Any = None,
                 egress_profiles: Any = None,
                 maintenance: bool = False):
        self.store = store
        self.autoscale = autoscale or (lambda _depth: None)
        self.tenant_map = tenant_map
        self.egress = egress
        self.egress_profiles = frozenset(egress_profiles or ())
        self.maintenance = maintenance

    def submit(self, body: dict[str, Any]) -> dict[str, Any]:
        if self.maintenance:
            raise ApiError(
                HTTPStatus.SERVICE_UNAVAILABLE,
                "the API is in maintenance mode: new submissions are frozen "
                "while existing runs drain")
        if body.get("run_id") is not None:
            raise ApiError(
                HTTPStatus.BAD_REQUEST,
                "a caller-supplied run_id is not accepted; the API generates "
                "the run id so a duplicate id can never replace another run's "
                "egress policy")
        try:
            validate_submission(body, tenant_map=self.tenant_map,
                                allowed_profiles=self.egress_profiles)
            profile = extract_run_profile(body.get("overrides") or {})
            repo_url = validate_repo_url(str(body.get("repo_url") or ""))
            git_ref = validate_git_ref(str(body.get("git_ref") or ""))
        except (StoreError, ValueError) as exc:
            raise ApiError(HTTPStatus.BAD_REQUEST, str(exc)) from exc
        if profile is not None and self.egress is None:
            raise ApiError(
                HTTPStatus.SERVICE_UNAVAILABLE,
                "no egress backend is configured; a profile submission cannot "
                "be stored without its per-run NetworkPolicy")
        run_id = uuid.uuid4().hex
        created = False
        if self.egress is not None:
            try:
                self.egress.ensure_run(run_id, profile)
                created = True
            except Exception as exc:  # noqa: BLE001 - no row on policy failure
                raise ApiError(
                    HTTPStatus.SERVICE_UNAVAILABLE,
                    f"could not create the run egress policy: {exc}") from exc
        try:
            run = self.store.submit_run(
                tenant_id=str(body.get("tenant_id") or ""),
                owner_id=str(body.get("owner_id") or ""),
                repo_url=repo_url,
                git_ref=git_ref,
                pipeline_path=body.get("pipeline_path"),
                secret_refs=body.get("secret_refs") or (),
                overrides=body.get("overrides") or {},
                run_id=run_id)
        except Exception as exc:
            if created:
                try:
                    self.egress.delete_run(run_id)
                except Exception:  # noqa: BLE001 - retried by retention/startup
                    pass
            if isinstance(exc, (StoreError, ValueError)):
                raise ApiError(HTTPStatus.BAD_REQUEST, str(exc)) from exc
            raise
        self.autoscale(self.store.pending_depth())
        return run_payload(run)

    def claim(self, worker_id: str,
              tenant_id: str | None = None) -> dict[str, Any] | None:
        if not worker_id:
            raise ApiError(HTTPStatus.BAD_REQUEST, "worker_id is required")
        run = self.store.claim_run(worker_id, tenant_id=tenant_id)
        return run_payload(run) if run else None

    def transition(self, run_id: str, state: str, detail: str | None,
                   fencing_token: str | None = None) -> dict[str, Any]:
        try:
            parsed = RunState(state)
        except ValueError as exc:
            raise ApiError(HTTPStatus.BAD_REQUEST,
                           f"unknown run state: {state}") from exc
        try:
            run = self.store.transition(run_id, parsed, detail, fencing_token)
        except StaleLeaseError as exc:
            raise ApiError(HTTPStatus.CONFLICT, str(exc)) from exc
        except StoreError as exc:
            raise ApiError(HTTPStatus.NOT_FOUND, str(exc)) from exc
        self.autoscale(self.store.pending_depth())
        return run_payload(run)

    def record_step(self, run_id: str, body: dict[str, Any]) -> dict[str, Any]:
        try:
            state = StepState(str(body.get("state") or ""))
        except ValueError as exc:
            raise ApiError(HTTPStatus.BAD_REQUEST,
                           f"unknown step state: {body.get('state')}") from exc
        try:
            step = self.store.record_step(
                run_id=run_id,
                step_name=str(body.get("step_name") or ""),
                state=state,
                attempt=int(body.get("attempt") or 0),
                pod_name=body.get("pod_name"),
                pod_namespace=body.get("pod_namespace"),
                image_digest=body.get("image_digest"),
                started_at=body.get("started_at"),
                finished_at=body.get("finished_at"),
                exit_code=body.get("exit_code"),
                log_ref=body.get("log_ref"),
                gate_verdict=body.get("gate_verdict"),
                fencing_token=body.get("fencing_token"))
        except StaleLeaseError as exc:
            raise ApiError(HTTPStatus.CONFLICT, str(exc)) from exc
        except (ValueError, TypeError) as exc:
            raise ApiError(HTTPStatus.BAD_REQUEST, str(exc)) from exc
        return step_payload(step)


class ApiError(Exception):
    def __init__(self, status: HTTPStatus, message: str,
                 headers: dict[str, str] | None = None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.headers = headers or {}


def _handler_class(api: SubmissionApi,
                   token_map: TokenMap) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "fabriek-submission/1"

        def log_message(self, *_args) -> None:
            pass

        def _send(self, status: int, payload: Any,
                  headers: dict[str, str] | None = None) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def _body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY_BYTES:
                raise ApiError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                               "request body too large")
            raw = self.rfile.read(length) if length else b"{}"
            try:
                data = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ApiError(HTTPStatus.BAD_REQUEST,
                               f"invalid JSON: {exc}") from exc
            if not isinstance(data, dict):
                raise ApiError(HTTPStatus.BAD_REQUEST,
                               "request body must be a JSON object")
            return data

        def _dispatch(self, method: str) -> None:
            try:
                self._route(method)
            except ApiError as exc:
                self._send(exc.status, {"error": exc.message}, exc.headers)

        def _identity(self) -> Identity:
            identity = token_map.authenticate(self.headers.get("Authorization"))
            if identity is None:
                raise ApiError(
                    HTTPStatus.UNAUTHORIZED, "missing or invalid bearer token",
                    {"WWW-Authenticate": "Bearer"})
            return identity

        @staticmethod
        def _require_role(identity: Identity, *roles: str) -> None:
            if identity.role not in roles:
                raise ApiError(
                    HTTPStatus.FORBIDDEN,
                    f"role {identity.role!r} may not perform this operation")

        @staticmethod
        def _require_view(identity: Identity, run: Run) -> None:
            if not identity.may_view(tenant_id=run.tenant_id,
                                     owner_id=run.owner_id):
                raise ApiError(HTTPStatus.FORBIDDEN,
                               "token cannot read this run")

        @staticmethod
        def _require_worker_on(identity: Identity, run: Run) -> None:
            Handler._require_role(identity, "worker")
            if not identity.may_mutate(tenant_id=run.tenant_id):
                raise ApiError(HTTPStatus.FORBIDDEN,
                               "worker token is scoped to another tenant")

        def _submit_body(self, identity: Identity) -> dict[str, Any]:
            Handler._require_role(identity, "viewer", "worker")
            body = self._body()
            tenant = str(body.get("tenant_id") or "").strip()
            owner = str(body.get("owner_id") or "").strip()
            if tenant and tenant != identity.tenant_id:
                raise ApiError(HTTPStatus.FORBIDDEN,
                               "body tenant_id does not match the token")
            if owner and identity.owner_id and owner != identity.owner_id:
                raise ApiError(HTTPStatus.FORBIDDEN,
                               "body owner_id does not match the token")
            resolved_owner = owner or identity.owner_id
            if not resolved_owner:
                raise ApiError(HTTPStatus.BAD_REQUEST, "owner_id is required")
            body = dict(body)
            body["tenant_id"] = identity.tenant_id
            body["owner_id"] = resolved_owner
            return body

        def _run(self, run_id: str) -> Run:
            current = api.store.get_run(run_id)
            if current is None:
                raise ApiError(HTTPStatus.NOT_FOUND, f"unknown run: {run_id}")
            return current

        @staticmethod
        def _require_current(run: Run) -> None:
            if not is_current_run(run.overrides):
                raise ApiError(
                    HTTPStatus.CONFLICT,
                    "run is not a current version-2 submission; non-current "
                    "rows are read-only history")

        def _route(self, method: str) -> None:
            parsed = urlsplit(self.path)
            path = parsed.path.rstrip("/") or "/"
            query = parse_qs(parsed.query)
            if method == "GET" and path == "/health":
                self._send(HTTPStatus.OK, {"status": "ok"})
                return
            identity = self._identity()
            if method == "POST" and path == "/runs":
                self._send(HTTPStatus.CREATED,
                           api.submit(self._submit_body(identity)))
                return
            if method == "POST" and path == "/runs/claim":
                self._require_role(identity, "worker")
                worker_id = str(self._body().get("worker_id") or "")
                tenant = (None if identity.scope == "all"
                          else identity.tenant_id)
                claimed = api.claim(worker_id, tenant_id=tenant)
                self._send(HTTPStatus.OK, {"run": claimed})
                return
            if method == "GET" and path == "/runs":
                if identity.role == "viewer":
                    requested = (query.get("owner_id") or [None])[0]
                    if requested and requested != identity.owner_id:
                        raise ApiError(HTTPStatus.FORBIDDEN,
                                       "token cannot list another owner")
                    owner = identity.owner_id
                    tenant = identity.tenant_id
                else:
                    owner = None
                    tenant = (None if identity.scope == "all"
                              else identity.tenant_id)
                states: list[RunState] = []
                for value in (query.get("state") or []):
                    try:
                        states.append(RunState(value))
                    except ValueError as exc:
                        raise ApiError(
                            HTTPStatus.BAD_REQUEST,
                            f"unknown run state: {value}") from exc
                runs = api.store.list_runs(tenant_id=tenant, owner_id=owner,
                                           states=states or None)
                self._send(HTTPStatus.OK,
                           {"runs": [run_payload(run) for run in runs]})
                return
            parts = path.strip("/").split("/")
            if len(parts) >= 2 and parts[0] == "runs":
                run_id = parts[1]
                suffix = parts[2] if len(parts) > 2 else None
                action = parts[3] if len(parts) > 3 else None
                if method == "DELETE" and suffix is None:
                    self._delete(identity, run_id)
                    return
                current = self._run(run_id)
                if method == "GET" and suffix is None:
                    self._require_view(identity, current)
                    self._send(HTTPStatus.OK, self._detail(api, run_id))
                    return
                if suffix == "steps" and method == "POST" and action is None:
                    self._require_worker_on(identity, current)
                    self._require_current(current)
                    self._send(HTTPStatus.CREATED,
                               api.record_step(run_id, self._body()))
                    return
                if (suffix == "steps" and method == "POST"
                        and action == "clear"):
                    self._require_worker_on(identity, current)
                    self._require_current(current)
                    names = [str(name) for name in
                             (self._body().get("step_names") or ())]
                    removed = api.store.clear_steps(run_id, names)
                    self._send(HTTPStatus.OK, {"cleared": removed})
                    return
                if suffix == "steps" and method == "DELETE":
                    self._require_worker_on(identity, current)
                    self._require_current(current)
                    names = [str(name) for name in
                             (self._body().get("step_names") or ())]
                    removed = api.store.clear_steps(run_id, names)
                    self._send(HTTPStatus.OK, {"cleared": removed})
                    return
                if suffix == "steps" and method == "GET":
                    self._require_role(identity, "worker")
                    if not identity.may_mutate(tenant_id=current.tenant_id):
                        raise ApiError(HTTPStatus.FORBIDDEN,
                                       "worker token is scoped to another tenant")
                    steps = [step_payload(step)
                             for step in api.store.steps_for_run(run_id)]
                    self._send(HTTPStatus.OK, {"steps": steps})
                    return
                if suffix == "heartbeat" and method == "POST":
                    self._require_worker_on(identity, current)
                    self._require_current(current)
                    body = self._body()
                    worker_id = str(body.get("worker_id") or "")
                    try:
                        ok = api.store.heartbeat(
                            run_id, worker_id,
                            fencing_token=body.get("fencing_token"))
                    except StaleLeaseError as exc:
                        raise ApiError(HTTPStatus.CONFLICT, str(exc)) from exc
                    self._send(HTTPStatus.OK if ok else HTTPStatus.CONFLICT,
                               {"ok": ok})
                    return
                if suffix == "state" and method == "POST":
                    self._require_worker_on(identity, current)
                    self._require_current(current)
                    body = self._body()
                    self._send(HTTPStatus.OK, api.transition(
                        run_id, str(body.get("state") or ""),
                        body.get("detail"), body.get("fencing_token")))
                    return
                if suffix == "commit_sha" and method == "POST":
                    self._require_worker_on(identity, current)
                    self._require_current(current)
                    commit_sha = str(self._body().get("commit_sha") or "")
                    self._send(HTTPStatus.OK, run_payload(
                        api.store.set_commit_sha(run_id, commit_sha)))
                    return
                if suffix == "cancel" and method == "POST":
                    if not identity.may_cancel(tenant_id=current.tenant_id,
                                               owner_id=current.owner_id):
                        raise ApiError(HTTPStatus.FORBIDDEN,
                                       "token cannot cancel this run")
                    if not is_current_run(current.overrides) and not api.maintenance:
                        raise ApiError(
                            HTTPStatus.CONFLICT,
                            "a non-current run can be cancelled only while "
                            "the API is in maintenance mode for the drain")
                    self._send(HTTPStatus.OK,
                               run_payload(api.store.cancel_run(run_id)))
                    return
                if suffix == "branch" and method == "POST":
                    self._require_worker_on(identity, current)
                    self._require_current(current)
                    branch = str(self._body().get("branch") or "")
                    self._send(HTTPStatus.OK,
                               run_payload(api.store.set_branch(run_id, branch)))
                    return
            raise ApiError(HTTPStatus.NOT_FOUND, f"no route: {method} {path}")

        def _delete(self, identity: Identity, run_id: str) -> None:
            if identity.role not in ("retention", "worker"):
                raise ApiError(HTTPStatus.FORBIDDEN,
                               "token may not delete runs")
            current = api.store.get_run(run_id)
            if current is not None and not identity.may_delete(
                    tenant_id=current.tenant_id):
                raise ApiError(HTTPStatus.FORBIDDEN,
                               "token is scoped to another tenant")
            if (current is not None and not is_current_run(current.overrides)
                    and not legacy_resources_retired(current.overrides)):
                raise ApiError(
                    HTTPStatus.CONFLICT,
                    "a non-current run cannot be deleted until the operator "
                    "retirement marker proves its resources retired")
            if api.egress is not None:
                try:
                    api.egress.delete_run(run_id)
                except Exception as exc:  # noqa: BLE001 - keep the row
                    raise ApiError(
                        HTTPStatus.SERVICE_UNAVAILABLE,
                        "could not delete the run egress policy; the row is "
                        f"kept for the next retention pass: {exc}") from exc
            removed = api.store.delete_run(run_id)
            self._send(HTTPStatus.OK if removed else HTTPStatus.NOT_FOUND,
                       {"deleted": removed})

        @staticmethod
        def _detail(api: SubmissionApi, run_id: str) -> dict[str, Any]:
            run = api.store.get_run(run_id)
            return {
                "run": run_payload(run) if run else None,
                "steps": [step_payload(step)
                          for step in api.store.steps_for_run(run_id)],
                "events": api.store.events_for_run(run_id),
            }

        def do_GET(self) -> None:
            self._dispatch("GET")

        def do_POST(self) -> None:
            self._dispatch("POST")

        def do_DELETE(self) -> None:
            self._dispatch("DELETE")

        def do_PUT(self) -> None:
            self._dispatch("PUT")

        def do_PATCH(self) -> None:
            self._dispatch("PATCH")

    return Handler


class _ReuseSafeServer(ThreadingHTTPServer):
    allow_reuse_address = True


DEFAULT_WORKER_NAMESPACE = "fabriek-system"
DEFAULT_WORKER_DEPLOYMENT = "fabriek-workers"
DEFAULT_MIN_WORKERS = 1
DEFAULT_MAX_WORKERS = 30


def replica_count(pending_depth: int, *, min_replicas: int = DEFAULT_MIN_WORKERS,
                  max_replicas: int = DEFAULT_MAX_WORKERS) -> int:
    """Workers wanted for a queue depth: an idle floor plus one per pending run,
    clamped to the cap (infra ID-7, min 1, cap 30)."""
    desired = min_replicas + max(0, pending_depth)
    return max(min_replicas, min(max_replicas, desired))


def _patch_deployment_replicas(namespace: str, deployment: str,
                               replicas: int) -> None:
    from kubernetes import client as k8s_client
    from kubernetes import config as k8s_config

    try:
        k8s_config.load_incluster_config()
    except Exception:  # noqa: BLE001 - outside a cluster, fall back to kubeconfig
        k8s_config.load_kube_config()
    k8s_client.AppsV1Api().patch_namespaced_deployment_scale(
        deployment, namespace, {"spec": {"replicas": replicas}})


def deployment_autoscaler(*, namespace: str, deployment: str,
                          min_replicas: int = DEFAULT_MIN_WORKERS,
                          max_replicas: int = DEFAULT_MAX_WORKERS,
                          patcher: Callable[[str, str, int], None] | None = None
                          ) -> Callable[[int], None]:
    """An autoscale hook that patches the worker Deployment replica count.

    A failed patch is loud-logged but never fails the submission: the run is
    already recorded and a worker can still claim it once replicas recover.
    """
    patch = patcher or _patch_deployment_replicas

    def apply(pending_depth: int) -> None:
        replicas = replica_count(pending_depth, min_replicas=min_replicas,
                                 max_replicas=max_replicas)
        try:
            patch(namespace, deployment, replicas)
        except Exception as exc:  # noqa: BLE001 - autoscale is best effort
            print(f"fabriek: worker autoscale patch failed for "
                  f"{namespace}/{deployment}: {exc}", file=sys.stderr)

    return apply


def autoscaler_from_env() -> Callable[[int], None] | None:
    """Build the worker autoscaler when the deployment name is configured.

    Local runs set no deployment, so the hook stays None; the shipped
    manifest sets FABRIEK_WORKER_DEPLOYMENT so the deployed API autoscales.
    """
    deployment = os.environ.get("FABRIEK_WORKER_DEPLOYMENT")
    if not deployment:
        return None
    return deployment_autoscaler(
        namespace=os.environ.get("FABRIEK_WORKER_NAMESPACE",
                                 DEFAULT_WORKER_NAMESPACE),
        deployment=deployment,
        min_replicas=int(os.environ.get("FABRIEK_WORKER_MIN_REPLICAS",
                                        str(DEFAULT_MIN_WORKERS))),
        max_replicas=int(os.environ.get("FABRIEK_WORKER_MAX_REPLICAS",
                                        str(DEFAULT_MAX_WORKERS))))


def serve_api(store: RunStore, port: int = 0,
              autoscale: Callable[[int], None] | None = None,
              host: str = "127.0.0.1",
              token_map: TokenMap | None = None,
              tenant_map: Any = None,
              egress: Any = None,
              egress_profiles: Any = None,
              maintenance: bool = False
              ) -> tuple[_ReuseSafeServer, threading.Thread]:
    """Bind the submission API and serve it on a daemon thread.

    ``host`` defaults to loopback for local use; the in-cluster Deployment
    binds ``0.0.0.0`` so the ClusterIP Service can reach the pod. ``token_map``
    defaults to the merged env map and fails fast when it is absent.
    """
    api = SubmissionApi(store, autoscale=autoscale, tenant_map=tenant_map,
                        egress=egress, egress_profiles=egress_profiles,
                        maintenance=maintenance)
    tokens = token_map if token_map is not None else load_token_map()
    httpd = _ReuseSafeServer((host, port), _handler_class(api, tokens))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, thread


def _main() -> int:
    store_path = os.environ.get("FABRIEK_RUN_STORE")
    if not store_path:
        raise SystemExit("FABRIEK_RUN_STORE is not set")
    port = int(os.environ.get("FABRIEK_API_PORT", "8080"))
    host = os.environ.get("FABRIEK_BIND_HOST", "0.0.0.0")
    store = RunStore(store_path)
    tenant_map = None
    raw_map = os.environ.get("FABRIEK_TENANT_MAP")
    if raw_map:
        from .secret_provider import TenantSecretMap

        tenant_map = TenantSecretMap.from_json(raw_map)
    raw_profiles = os.environ.get("FABRIEK_EGRESS_PROFILES", "")
    profiles = [name for name in raw_profiles.split(",") if name]
    maintenance = os.environ.get("FABRIEK_MAINTENANCE_MODE", "").strip().lower(
        ) in {"1", "true", "yes", "on"}
    egress = None
    if os.environ.get("FABRIEK_EGRESS_NAMESPACE"):
        from .egress import RunEgress

        egress = RunEgress(
            egress_namespace=os.environ["FABRIEK_EGRESS_NAMESPACE"])
        try:
            egress.reconcile(store.all_run_ids())
        except Exception as exc:  # noqa: BLE001 - startup fails loud
            raise SystemExit(
                "could not reconcile API-owned egress policies at startup: "
                f"{exc}")
    httpd, _thread = serve_api(store, port, autoscale=autoscaler_from_env(),
                               host=host, tenant_map=tenant_map,
                               egress=egress, egress_profiles=profiles,
                               maintenance=maintenance)
    print(f"submission API on {host}:{httpd.server_address[1]}", flush=True)
    try:
        import time
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        httpd.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())

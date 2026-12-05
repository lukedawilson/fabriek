"""Workers: adopt a run, drive its step graph, resume after failure.

A worker is stateless except for the lease it holds. It claims a run through
the submission API, heartbeats while it works, and on re-adoption resumes from
the last PASSED step (NFR-6.4). LLM calls belong to the worker process, never
to a step pod; the step pod only runs the rendered command.

The step graph is carried in the run payload (serialized from the consumer
pipeline at submission), so a worker never turns a submitted run into a
zero-step success. The worker applies the same fixed policies local mode does:
a gate is the command exit code or a parsed verdict, stale attempts are
append-only, retries are bounded, and the commit runs only after every gate
passed. Cluster-only PR, report, and notification steps run after the commit.
"""

from __future__ import annotations

import http.client
import json
import logging
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

from fabriek.engine.isolation import Sandbox, SandboxExecutionRequest

from .run_store import HEARTBEAT_INTERVAL, RunState, StepState

logger = logging.getLogger("fabriek.cluster.workers")


class ApiClientError(RuntimeError):
    """The submission API answered with an error status.

    ``status`` carries the real HTTP status code when the failure was an HTTP
    answer (None for a transport failure) so callers classify by structure
    instead of searching rendered text.
    """

    def __init__(self, message: str, *, status: int | None = None):
        super().__init__(message)
        self.status = status


class ApiClientTransportError(ApiClientError):
    """A transport failure (not an HTTP status).

    ``maybe_sent`` is True when the request may have reached the server (a
    connection reset), so a mutating caller must reconcile by re-reading
    instead of blindly retrying.
    """

    def __init__(self, message: str, *, maybe_sent: bool):
        super().__init__(message)
        self.maybe_sent = maybe_sent


_RETRY_ATTEMPTS = 8
_RETRY_BASE_DELAY = 0.5
_RETRY_MAX_DELAY = 4.0
_READ_METHODS = frozenset({"GET"})


def _never_sent(exc: BaseException) -> bool:
    return (isinstance(exc, urllib.error.URLError)
            and isinstance(exc.reason,
                           (ConnectionRefusedError, socket.gaierror)))


def _maybe_sent(exc: BaseException) -> bool:
    reset_types = (ConnectionResetError, http.client.RemoteDisconnected)
    if isinstance(exc, reset_types):
        return True
    return isinstance(getattr(exc, "reason", None), reset_types)


class StepExecutionError(RuntimeError):
    """A run cannot complete: a step failed or the payload is incomplete."""


@dataclass(frozen=True)
class StepSpec:
    name: str
    argv: tuple[str, ...] = ()
    cwd: str = "/workspace"
    env: dict[str, str] | None = None
    gate_verdict: str | None = None
    max_attempts: int = 1
    kind: str = "command"
    artifact: str | None = None
    secrets: tuple[str, ...] = ()
    setup: str | None = None
    on_pass: str | None = None
    on_fail: str | None = None
    retry: bool = False
    verdicts: dict[str, str] | None = None
    mounts: tuple[dict[str, str], ...] = ()
    egress_profile: str | None = None
    action: str | None = None
    command: str | None = None
    shell: bool = False
    timeout: float | None = None
    on_unverifiable: str | None = None


_SUCCESS = "success"
_FAILURE = "failure"


def require_submission_version(run: dict[str, Any]) -> None:
    """Fail a legacy/hand-crafted row before any path, secret, or state work.

    The exact current predicate is shared with the API and store. It runs
    before execution and before failure handling: an absent, v1, or unknown
    version is never claimed, mutated, marked FAILED, or notified.
    """
    from .run_store import CURRENT_SUBMISSION_VERSION, is_current_run

    overrides = run.get("overrides") or {}
    if not is_current_run(overrides):
        raise StepExecutionError(
            f"run {run.get('run_id')} is not a version-"
            f"{CURRENT_SUBMISSION_VERSION} submission "
            f"(got {overrides.get('submission_version')!r}); non-current runs "
            "are read-only history - preserve them and submit new work")


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _validate_max_attempts(raw: Any) -> None:
    """A submitted retry budget must be a positive integer (the local graph
    treats --max-attempts as an execution override, not pipeline content)."""
    if raw is None:
        return
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise StepExecutionError(
            f"submitted max_attempts {raw!r} is not an integer") from exc
    if isinstance(raw, bool) or value < 1:
        raise StepExecutionError(
            f"submitted max_attempts {raw!r} must be a positive integer")


def verify_committed_overrides(run: dict[str, Any],
                               workspace: Path) -> Any:
    """Prove the submitted executable overrides match the committed pipeline.

    The worker loads the pipeline from its own clone and rebuilds the
    executable payload (steps, routing, retry, verdicts, mounts, egress,
    isolation, secret declarations, LLM credentials). Any byte-level
    difference means a direct API caller paired a valid committed pipeline
    with forged executable fields; refuse before a step pod is created.
    """
    from fabriek.core.config import load_config

    from .step_runner import _contained_clone_path
    from .submit import executable_overrides

    overrides = run.get("overrides") or {}
    relative = overrides.get("pipeline_relpath")
    if not relative:
        raise StepExecutionError(
            f"run {run.get('run_id')} carries no repo-relative "
            "pipeline_relpath; cannot verify the committed pipeline")
    root = Path(workspace).resolve()
    candidate = _contained_clone_path(relative, root)
    if not candidate.is_file():
        raise StepExecutionError(
            f"run {run.get('run_id')} pipeline {relative!r} is not present "
            f"at {candidate}")
    cfg = load_config(candidate, clone_root=root)
    if cfg.companions or any(step.companions for step in cfg.steps):
        raise StepExecutionError(
            f"run {run.get('run_id')}: the committed pipeline declares "
            "companions; cluster execution does not mount host companion "
            "directories - remove companions or run locally")
    _validate_max_attempts(overrides.get("max_attempts"))
    expected = executable_overrides(cfg)
    for key, value in expected.items():
        if key == "max_attempts":
            # A CLI --max-attempts is a permitted execution parameter that
            # may legitimately differ from the committed pipeline value.
            continue
        if _canonical(overrides.get(key)) != _canonical(value):
            raise StepExecutionError(
                f"run {run.get('run_id')}: submitted {key} differs from the "
                "committed pipeline; cluster runs execute only the pipeline "
                "at git_sha")
    # The loaded config is the authority for the effective retry budget: a
    # direct API caller may omit max_attempts, and the committed pipeline's
    # value must still apply (never a silent default of one attempt).
    return cfg


def _coerce_argv(raw: Any) -> tuple[str, ...]:
    if isinstance(raw, str):
        from fabriek.engine.proc import split_command

        return tuple(split_command(raw))
    return tuple(str(part) for part in (raw or ()))


def step_specs_from_overrides(overrides: dict[str, Any]) -> list[StepSpec]:
    raw = overrides.get("steps") or []
    specs: list[StepSpec] = []
    for entry in raw:
        if not isinstance(entry, dict) or not entry.get("name"):
            raise ValueError(f"invalid step entry in run overrides: {entry!r}")
        argv = _coerce_argv(entry.get("argv") or entry.get("command") or [])
        verdicts = entry.get("verdicts")
        mounts = tuple(
            {"path": str(mount["path"]), "mode": str(mount.get("mode") or "ro")}
            for mount in (entry.get("mounts") or ())
            if isinstance(mount, dict) and mount.get("path"))
        if "egress" in entry:
            raise ValueError(
                f"step {entry.get('name')!r} carries raw egress; a cluster "
                "submission selects a run-scoped operator profile only")
        profile = entry.get("egress_profile")
        if profile is not None and not isinstance(profile, str):
            raise ValueError(
                f"step {entry.get('name')!r} egress_profile must be a string")
        specs.append(StepSpec(
            name=str(entry["name"]),
            argv=argv,
            cwd=str(entry.get("cwd") or "/workspace"),
            env={str(k): str(v) for k, v in (entry.get("env") or {}).items()},
            gate_verdict=entry.get("gate_verdict"),
            max_attempts=int(entry.get("max_attempts") or 1),
            kind=str(entry.get("kind") or "command"),
            artifact=entry.get("artifact"),
            secrets=tuple(str(ref) for ref in (entry.get("secrets") or ())),
            setup=entry.get("setup"),
            on_pass=entry.get("on_pass"),
            on_fail=entry.get("on_fail"),
            retry=bool(entry.get("retry")),
            verdicts=({str(k): str(v) for k, v in verdicts.items()}
                      if isinstance(verdicts, dict) else None),
            mounts=mounts,
            egress_profile=profile,
            action=(str(entry["action"]) if entry.get("action") else None),
            command=(str(entry["command"]) if entry.get("command") else None),
            shell=bool(entry.get("shell")),
            timeout=(float(entry["timeout"]) if entry.get("timeout") else None),
            on_unverifiable=entry.get("on_unverifiable")))
    return specs


def run_egress_profile(overrides: dict[str, Any] | None) -> str | None:
    """The run-scoped profile carried by any step (steps that declare none
    inherit it; a run with none has no step egress)."""
    for entry in (overrides or {}).get("steps", []) or []:
        if isinstance(entry, dict) and entry.get("egress_profile"):
            return str(entry["egress_profile"])
    return None


def pending_steps(specs: Iterable[StepSpec],
                  completed: Iterable[str]) -> list[StepSpec]:
    done = set(completed)
    return [spec for spec in specs if spec.name not in done]


def _mount_set_from_spec(spec: StepSpec):
    from fabriek.engine.mounts import Mount, MountSet

    return MountSet(mounts=tuple(
        Mount(path=mount["path"], mode=mount["mode"]) for mount in spec.mounts))


def step_request(spec: StepSpec, run_id: str, *,
                 env: dict[str, str] | None = None
                 ) -> SandboxExecutionRequest:
    if spec.shell:
        if not spec.command:
            raise ValueError(f"step {spec.name!r} has no command")
        argv = ["sh", "-c", spec.command]
    else:
        if not spec.argv:
            raise ValueError(f"step {spec.name!r} has no command")
        argv = list(spec.argv)
    return SandboxExecutionRequest(
        argv=argv, cwd=spec.cwd,
        env=dict(env if env is not None else (spec.env or {})),
        timeout=spec.timeout,
        step=spec.name, pipeline=run_id,
        mount_set=_mount_set_from_spec(spec),
        egress_profile=spec.egress_profile)


class InvalidRunIdError(ValueError):
    """A run id that cannot be a single safe URL path segment."""


_RUN_PATH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def run_path_segment(run_id: str) -> str:
    """Validate and percent-encode one run id for an API path (plan 082).

    Rejects path separators, query/fragment markers, CR/LF, and dot-segments
    before any ``urllib`` request is built, so a caller-provided id can never
    escape the ``/runs/`` segment it belongs to.
    """
    text = str(run_id)
    if not _RUN_PATH_RE.fullmatch(text) or text in {".", ".."}:
        raise InvalidRunIdError(
            f"invalid run id for an API path: {text!r}")
    return urllib.parse.quote(text, safe="")


class ApiClient:
    """Thin JSON client for the submission API (real HTTP, stdlib only)."""

    def __init__(self, base_url: str, *, timeout: float = 30.0,
                 token: str | None = None):

        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self.token = token

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _request(self, method: str, path: str,
                 body: dict[str, Any] | None = None) -> Any:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        attempt = 0
        delay = _RETRY_BASE_DELAY
        while True:
            attempt += 1
            request = urllib.request.Request(
                self.base_url + path, data=data, method=method,
                headers=self._headers())
            try:
                with urllib.request.urlopen(request,
                                            timeout=self.timeout) as resp:
                    payload = resp.read()
                    return (json.loads(payload.decode("utf-8"))
                            if payload else None)
            except urllib.error.HTTPError as exc:
                # A 4xx/5xx answer is not a transport blip.
                detail = exc.read().decode("utf-8", errors="replace")
                raise ApiClientError(
                    f"{method} {path} failed with {exc.code}: {detail}",
                    status=int(exc.code)) from exc
            except (urllib.error.URLError, ConnectionResetError) as exc:
                never_sent = _never_sent(exc)
                reset = _maybe_sent(exc)
                # A never-sent failure is safe to retry for any method. A
                # reset may have committed server-side, so only reads retry;
                # mutating callers reconcile instead (never duplicate).
                retry = never_sent or (reset
                                       and method.upper() in _READ_METHODS)
                if not retry or attempt >= _RETRY_ATTEMPTS:
                    raise ApiClientTransportError(
                        f"{method} {path} transport failed: {exc}",
                        maybe_sent=reset) from exc
                time.sleep(delay)
                delay = min(delay * 2, _RETRY_MAX_DELAY)

    def submit(self, **fields: Any) -> dict[str, Any]:
        return self._request("POST", "/runs", fields)

    def claim(self, worker_id: str) -> dict[str, Any] | None:
        payload = self._request("POST", "/runs/claim",
                                {"worker_id": worker_id})
        return payload.get("run") if payload else None

    def get_run(self, run_id: str) -> dict[str, Any]:
        return self._request("GET", f"/runs/{run_path_segment(run_id)}")

    def heartbeat(self, run_id: str, worker_id: str, *,
                  fencing_token: str | None = None) -> bool:
        payload = self._request(
            "POST", f"/runs/{run_path_segment(run_id)}/heartbeat",
                                {"worker_id": worker_id,
                                 "fencing_token": fencing_token})
        return bool(payload.get("ok"))

    def transition(self, run_id: str, state: RunState,
                   detail: str | None = None, *,
                   fencing_token: str | None = None) -> dict[str, Any]:
        return self._request(
            "POST", f"/runs/{run_path_segment(run_id)}/state",
                             {"state": state.value, "detail": detail,
                              "fencing_token": fencing_token})

    def record_step(self, run_id: str, **fields: Any) -> dict[str, Any]:
        return self._request(
            "POST", f"/runs/{run_path_segment(run_id)}/steps", fields)

    def clear_steps(self, run_id: str, step_names: Iterable[str]) -> int:
        payload = self._request(
            "POST", f"/runs/{run_path_segment(run_id)}/steps/clear",
            {"step_names": list(step_names)})
        return int((payload or {}).get("cleared") or 0)

    def set_branch(self, run_id: str, branch: str) -> dict[str, Any]:
        return self._request(
            "POST", f"/runs/{run_path_segment(run_id)}/branch",
                             {"branch": branch})

    def set_commit_sha(self, run_id: str, commit_sha: str) -> dict[str, Any]:
        return self._request(
            "POST", f"/runs/{run_path_segment(run_id)}/commit_sha",
                             {"commit_sha": commit_sha})

    def cancel(self, run_id: str) -> dict[str, Any]:
        return self._request(
            "POST", f"/runs/{run_path_segment(run_id)}/cancel", {})

    def delete_run(self, run_id: str) -> bool:
        payload = self._request(
            "DELETE", f"/runs/{run_path_segment(run_id)}")
        return bool(payload and payload.get("deleted"))

    def list_runs(self, *, owner_id: str | None = None,
                  states: Iterable[RunState] = ()) -> list[dict[str, Any]]:
        query = []
        if owner_id is not None:
            query.append(f"owner_id={urllib.parse.quote(owner_id)}")
        query.extend(f"state={state.value}" for state in states)
        suffix = ("?" + "&".join(query)) if query else ""
        payload = self._request("GET", "/runs" + suffix)
        return payload.get("runs", [])


POD_DELETION_COST = 1000
POD_DELETION_COST_ANNOTATION = "controller.kubernetes.io/pod-deletion-cost"


def pod_deletion_cost_patch(cost: int) -> dict[str, Any]:
    return {"metadata": {"annotations": {
        POD_DELETION_COST_ANNOTATION: str(cost)}}}


def annotate_pod_deletion_cost(*, pod_name: str | None, namespace: str | None,
                               cost: int, api: Any | None = None) -> bool:
    """Mark our own pod with a pod-deletion-cost (advisory scale-down hint).

    A failure is loud in the log but never fails the run: lease fencing and
    re-adoption keep a wrongly deleted worker recoverable.
    """
    if not pod_name or not namespace:
        return False
    try:
        if api is None:
            from kubernetes import client as k8s_client

            from .k8s_backend import load_k8s_config

            load_k8s_config()
            api = k8s_client.CoreV1Api()
        api.patch_namespaced_pod(pod_name, namespace,
                                 pod_deletion_cost_patch(cost))
        return True
    except Exception as exc:  # noqa: BLE001 - advisory, never fatal
        logger.warning("could not set pod-deletion-cost on pod %s/%s: %s",
                       namespace, pod_name, exc)
        return False


class Worker:
    """Drive one adopted run through the cluster lifecycle."""

    def __init__(self, client: ApiClient, *, worker_id: str,
                 backend_factory: Callable[[dict[str, Any]], Sandbox] | None = None,
                 secret_provider_factory: Callable[[dict[str, Any]], Any] | None = None,
                 committer: Callable[[dict[str, Any], str], Any] | None = None,
                 github_factory: Callable[[dict[str, Any]], Any] | None = None,
                 notifier_factory: Callable[[dict[str, Any]], Any] | None = None,
                 report_renderer: Callable[[dict[str, Any]], str] | None = None,
                 viz_url_for: Callable[[dict[str, Any]], str | None] | None = None,
                 step_runner: Callable[[StepSpec, str, dict[str, str]], Any]
                 | None = None,
                 workspace_factory: Callable[[dict[str, Any]], Any] | None = None,
                 syncer: Callable[[dict[str, Any], str], Any] | None = None,
                 poll_interval: float = 1.0,
                 heartbeat_interval: float = HEARTBEAT_INTERVAL):
        self.client = client
        self.worker_id = worker_id
        self.backend_factory = backend_factory
        self.secret_provider_factory = secret_provider_factory
        self.workspace_factory = workspace_factory
        self.syncer = syncer
        self.committer = committer
        self.github_factory = github_factory
        self.notifier_factory = notifier_factory
        self.report_renderer = report_renderer
        self.viz_url_for = viz_url_for
        self.step_runner = step_runner
        self.poll_interval = poll_interval
        self.heartbeat_interval = heartbeat_interval
        self._fencing_token: str | None = None
        self._runner_cache: dict[str, Any] = {}
        self._runner_resets: dict[str, list[str]] = {}

    def _fencing(self) -> str | None:
        return self._fencing_token

    def _record_step(self, run_id: str, **fields: Any) -> dict[str, Any]:
        try:
            return self.client.record_step(
                run_id, fencing_token=self._fencing(), **fields)
        except ApiClientError as exc:
            if getattr(exc, "maybe_sent", False):
                applied = self._reconcile_step(run_id, fields)
                if applied is not None:
                    return applied
            raise

    def _reconcile_step(self, run_id: str,
                        fields: dict[str, Any]) -> dict[str, Any] | None:
        detail = self.client.get_run(run_id)
        target = fields.get("state")
        target = getattr(target, "value", target)
        attempt = int(fields.get("attempt", 0) or 0)
        for step in detail.get("steps") or []:
            if (step.get("step_name") == fields.get("step_name")
                    and int(step.get("attempt", 0) or 0) == attempt
                    and step.get("state") == target):
                return step
        return None

    def _transition(self, run_id: str, state: RunState,
                    detail: str | None = None, *,
                    fencing_token: str | None = None) -> dict[str, Any]:
        try:
            return self.client.transition(run_id, state, detail,
                                          fencing_token=fencing_token)
        except ApiClientError as exc:
            if getattr(exc, "maybe_sent", False):
                current = (self.client.get_run(run_id) or {}).get("run") or {}
                if current.get("state") == state.value:
                    return current
            raise

    def _claim(self) -> dict[str, Any] | None:
        try:
            return self.client.claim(self.worker_id)
        except ApiClientError as exc:
            if getattr(exc, "maybe_sent", False):
                held = self._reconcile_claim()
                if held is not None:
                    return held
            raise

    def _reconcile_claim(self) -> dict[str, Any] | None:
        terminal = {state.value for state in _TERMINAL}
        for run in self.client.list_runs():
            if (run.get("worker_id") == self.worker_id
                    and run.get("state") not in terminal):
                return run
        return None

    def run_once(self) -> dict[str, Any] | None:
        run = self._claim()
        if run is None:
            return None
        return self.process(run)

    # -- lifecycle ------------------------------------------------------

    _PRE_RUN_STATES = (None, RunState.SUBMITTED.value,
                       RunState.CLONING.value, RunState.PROVISIONING.value,
                       RunState.READY.value, RunState.RUNNING.value)
    _POST_COMMIT_STATES = (RunState.PR_OPEN.value, RunState.PR_COMMENT.value)

    def process(self, run: dict[str, Any]) -> dict[str, Any]:
        run_id = run["run_id"]
        detail = self.client.get_run(run_id)
        record = detail.get("run") or run
        # Version gate runs before any failure handling: a non-current row is
        # never mutated or notified by the v2 worker.
        require_submission_version({
            "run_id": run_id,
            "overrides": (record.get("overrides") or run.get("overrides") or {}),
        })
        self._fencing_token = record.get("fencing_token")
        current = record.get("state")
        if current in {state.value for state in _TERMINAL}:
            return record
        specs = step_specs_from_overrides(run.get("overrides") or {})
        previous_worker = record.get("worker_id")
        # A run already past SUBMITTED (or previously claimed by another
        # worker) is a re-adoption: resume rather than replay the lifecycle.
        re_adopted = (
            current not in (None, RunState.SUBMITTED.value)
            or (previous_worker is not None
                and previous_worker != self.worker_id))
        branch = record.get("branch")
        try:
            with self._lease_keeper(run_id):
                if not specs:
                    raise StepExecutionError(
                        f"run {run_id} has no steps: the submission did not "
                        "carry a pipeline step graph")
                # Resume from the state the run reached, never backwards. A run
                # re-adopted in SYNC_BACK/COMMIT/PR_* must not replay CLONING.
                if current in self._PRE_RUN_STATES:
                    self._advance_to_running(run_id, current, re_adopted)
                    self._run_steps(run, specs, re_adopted=re_adopted)
                    self._transition(run_id, RunState.SYNC_BACK, "sync-back",
                                       fencing_token=self._fencing())
                    branch = self._sync_back(run, branch)
                    self.client.set_branch(run_id, branch)
                    self._transition(run_id, RunState.COMMIT, "commit",
                                           fencing_token=self._fencing())
                    self._commit(run, branch)
                elif current == RunState.SYNC_BACK.value:
                    branch = self._sync_back(run, branch)
                    self.client.set_branch(run_id, branch)
                    self._transition(run_id, RunState.COMMIT,
                                           "re-adopted; committing",
                                           fencing_token=self._fencing())
                    self._commit(run, branch)
                elif current == RunState.COMMIT.value:
                    if not branch:
                        branch = self._sync_back(run, branch)
                        self.client.set_branch(run_id, branch)
                    self._commit(run, branch)
                elif current in self._POST_COMMIT_STATES:
                    if not branch:
                        raise StepExecutionError(
                            f"re-adopted run {run_id} has no sync-back branch")
                else:
                    raise StepExecutionError(
                        f"cannot resume run {run_id} from state {current}")
                if self.github_factory is not None:
                    github_client = self.github_factory(run)
                    if github_client is not None:
                        if current not in self._POST_COMMIT_STATES:
                            self._transition(
                                run_id, RunState.PR_OPEN, "pr-open",
                                fencing_token=self._fencing())
                        self._publish(run, branch, client=github_client)
                        if current != RunState.PR_COMMENT.value:
                            self._transition(
                                run_id, RunState.PR_COMMENT, "pr-comment",
                                fencing_token=self._fencing())
                completed = self._transition(run_id, RunState.COMPLETED,
                                                   "completed",
                                                   fencing_token=self._fencing())
                # Notify from the completed record so the card carries the final
                # outcome, repo, and branch rather than the claimed snapshot
                # (FR-6.13). Delivery failure never changes the outcome.
                self._notify(completed, "run_completed",
                             outcome=RunState.COMPLETED.value)
                return completed
        except Exception as exc:  # noqa: BLE001 - the run fails loud
            # Keep the full stack in worker logs; the store records only the
            # class and message so a later retry can be triaged.
            logger.exception("run %s failed", run_id)
            self._notify(run, "run_failed", outcome=RunState.FAILED.value)
            try:
                return self._transition(
                    run_id, RunState.FAILED, f"{type(exc).__name__}: {exc}",
                    fencing_token=self._fencing())
            except ApiClientError as stale:
                if "409" not in str(stale):
                    raise
                logger.warning(
                    "run %s was re-adopted; stale worker %s does not mark it "
                    "FAILED", run_id, self.worker_id)
                return self.client.get_run(run_id).get("run") or record

    @contextmanager
    def _lease_keeper(self, run_id: str):
        """Heartbeat on an interval while the worker holds the run.

        A step pod can run far longer than the 30s lease, so a heartbeat only
        at step boundaries would let another worker re-adopt a live run
        (NFR-6.4).
        """
        pod_name = os.environ.get("FABRIEK_WORKER_ID") or self.worker_id
        namespace = os.environ.get("FABRIEK_POD_NAMESPACE")
        if namespace:
            annotate_pod_deletion_cost(pod_name=pod_name,
                                       namespace=namespace,
                                       cost=POD_DELETION_COST)
        stop = threading.Event()

        def beat() -> None:
            while not stop.wait(self.heartbeat_interval):
                try:
                    self.client.heartbeat(
                        run_id, self.worker_id,
                        fencing_token=self._fencing())
                except Exception as exc:  # noqa: BLE001 - lease logic decides
                    logger.warning("heartbeat failed for run %s: %s",
                                   run_id, exc)

        thread = threading.Thread(target=beat, name=f"lease-{run_id[:8]}",
                                  daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join(timeout=max(1.0, self.heartbeat_interval * 2))
            if namespace:
                annotate_pod_deletion_cost(pod_name=pod_name,
                                           namespace=namespace, cost=0)

    def _advance_to_running(self, run_id: str, current: str | None,
                            re_adopted: bool) -> None:
        order = [RunState.CLONING, RunState.PROVISIONING, RunState.READY,
                 RunState.RUNNING]
        reached = {state.value for state in order}
        if current in reached:
            start = [state.value for state in order].index(current) + 1
        else:
            start = 0
        for state in order[start:]:
            if state is RunState.RUNNING:
                detail = ("re-adopted; resuming" if re_adopted
                          else "steps started")
                self._transition(run_id, state, detail,
                                       fencing_token=self._fencing())
                continue
            self._transition(run_id, state, state.value.lower(),
                                   fencing_token=self._fencing())
        if re_adopted and current == RunState.RUNNING.value:
            # Re-adopted mid-run: record the resume note without re-running the
            # completed lifecycle states (the event stream stays append-only).
            self._transition(run_id, RunState.RUNNING,
                                   "re-adopted; resuming",
                                   fencing_token=self._fencing())

    def _run_steps(self, run: dict[str, Any], specs: list[StepSpec],
                   *, re_adopted: bool = False) -> None:
        run_id = run["run_id"]
        detail = self.client.get_run(run_id)
        passed = {step["step_name"] for step in detail.get("steps", [])
                  if step.get("state") == StepState.PASSED.value}
        # Prove the submitted executable payload matches the committed
        # pipeline before ANY step bookkeeping - including the commit-action
        # shortcut below - so a forged action cannot be recorded PASSED
        # without running its pod. A submitted run always carries
        # pipeline_relpath (the API requires it), so a missing clone is a loud
        # failure, never a silent pass that runs forged specs.
        pending = any(spec.name not in passed for spec in specs)
        relative = (run.get("overrides") or {}).get("pipeline_relpath")
        committed_max_attempts: int | None = None
        workspace = None
        if pending:
            workspace = (self.workspace_factory(run)
                         if self.workspace_factory is not None else None)
        if relative and pending:
            if workspace is None or not Path(workspace).is_dir():
                raise StepExecutionError(
                    f"run {run_id} cannot verify its committed pipeline "
                    f"{relative!r}: the worker clone is absent; cluster "
                    "execution never runs unverified submitted specs")
            committed = verify_committed_overrides(run, Path(workspace))
            committed_max_attempts = int(committed.max_attempts)
        # The host-side commit action is executed by the worker's commit
        # phase, not as a step pod; record it as satisfied here.
        for spec in specs:
            if spec.action == "commit" and spec.name not in passed:
                self._record_step(run_id, step_name=spec.name,
                                  state=StepState.PASSED.value, attempt=0)
                passed.add(spec.name)
        if re_adopted:
            self._reset_readopted(run_id, specs, passed)
        if not any(spec.name not in passed for spec in specs):
            return
        if self.backend_factory is None:
            raise StepExecutionError(
                "a run with pending steps requires a sandbox backend")
        backend = self.backend_factory(run)
        try:
            for prepare in ("ensure_workspace_pvc",):
                hook = getattr(backend, prepare, None)
                if callable(hook):
                    hook()
            provider = (self.secret_provider_factory(run)
                        if self.secret_provider_factory is not None else None)
            # Re-adoption keeps the existing PVC: re-exporting the clone would
            # overwrite the step edits already written by the dead worker.
            if not re_adopted:
                self._export_workspace(backend, workspace)
            self._execute_graph(run, specs, backend, provider, passed,
                                workspace, re_adopted=re_adopted,
                                committed_max_attempts=committed_max_attempts)
            self._import_workspace(backend, workspace)
        finally:
            backend.destroy()

    def _execute_graph(self, run: dict[str, Any], specs: list[StepSpec],
                       backend: Sandbox, provider: Any,
                       passed: set[str], workspace: Any = None,
                       *, re_adopted: bool = False,
                       committed_max_attempts: int | None = None) -> None:
        run_id = run["run_id"]
        overrides = run.get("overrides") or {}
        secret_specs = overrides.get("secrets") or {}
        raw_budget = overrides.get("max_attempts")
        if raw_budget is not None:
            max_attempts = int(raw_budget)
        elif committed_max_attempts is not None:
            max_attempts = int(committed_max_attempts)
        else:
            max_attempts = 1
        index_of = {spec.name: index for index, spec in enumerate(specs)}
        attempts: dict[str, int] = {}
        budget = sum(max_attempts for _ in specs) + len(specs) + 10
        guard = 0
        index = 0
        while index < len(specs):
            guard += 1
            if guard > budget:
                raise StepExecutionError(
                    "step routing exceeded its retry budget (livelock guard)")
            spec = specs[index]
            if spec.name in passed:
                index += 1
                continue
            if spec.setup:
                backend.provision(spec.setup,
                                  egress_profile=spec.egress_profile)
            attempt = attempts.get(spec.name, 0)
            self.client.heartbeat(run_id, self.worker_id,
                                  fencing_token=self._fencing())
            log_path = self._run_log_path(run_id, spec.name)
            self._record_step(run_id, step_name=spec.name,
                              state=StepState.POD_PENDING.value,
                              attempt=attempt)
            self._record_step(run_id, step_name=spec.name,
                              state=StepState.POD_RUNNING.value,
                              attempt=attempt,
                              log_ref=str(log_path))
            env = self._step_env(spec, provider, secret_specs)
            result = self._execute(backend, spec, run, workspace, env,
                                   log_path, provider=provider,
                                   resumed=re_adopted)
            pod_name, log_ref = self._step_identity(backend, spec.name)
            log_ref = log_ref or str(log_path)
            if spec.verdicts:
                self._record_step(
                    run_id, step_name=spec.name,
                    state=StepState.GATE_REVIEW.value, attempt=attempt)
                self._notify(run, "gate_waiting_review",
                             outcome=RunState.RUNNING.value)
            ok, gate, decision = self._evaluate(spec, result)
            self._record_step(
                run_id, step_name=spec.name,
                state=(StepState.PASSED.value if ok
                       else StepState.FAILED.value),
                attempt=attempt, exit_code=result.exit_code, gate_verdict=gate,
                pod_name=pod_name, log_ref=log_ref)
            if ok:
                passed.add(spec.name)
                attempts.pop(spec.name, None)
                target = spec.on_pass
                if decision == "unverifiable" and spec.on_unverifiable:
                    target = spec.on_unverifiable
                index = self._next_index(specs, index_of, index, target)
                continue
            engine_retry = getattr(result, "retry_target", None)
            retry_requested = engine_retry is not None or spec.retry
            target = engine_retry or spec.on_fail
            if retry_requested and target:
                if target not in index_of:
                    raise StepExecutionError(
                        f"step {spec.name!r}: retry targets unknown step "
                        f"{target!r}")
                if attempt + 1 < max_attempts:
                    attempts[spec.name] = attempt + 1
                    self._reset_retry(run_id, specs, index_of, target, passed)
                    index = index_of[target]
                    continue
                raise StepExecutionError(
                    f"step {spec.name!r} exhausted its {max_attempts} "
                    f"attempt(s) retrying to {target!r}")
            raise StepExecutionError(
                f"step {spec.name!r} failed (exit {result.exit_code})")

    def _reset_readopted(self, run_id: str, specs: list[StepSpec],
                         passed: set[str]) -> None:
        """Apply the retry reset to a re-adopted run before resuming.

        A dead worker can leave PASSED rows for steps after the one that was
        in flight; clearing the first non-passed step and everything later
        makes the resumed worker re-run exactly that suffix.
        """
        index = next((position for position, spec in enumerate(specs)
                      if spec.name not in passed), None)
        if index is None:
            return
        names = [spec.name for spec in specs[index:]
                 if spec.action != "commit"]
        if not names:
            return
        self.client.clear_steps(run_id, names)
        passed.difference_update(names)
        runner = self._runner_cache.get(run_id)
        reset = getattr(runner, "reset_steps", None)
        if callable(reset):
            reset(names)
        else:
            # The runner is created lazily after the reset; drop its persisted
            # LoopState artifacts when it is built.
            self._runner_resets[run_id] = names

    def _reset_retry(self, run_id: str, specs: list[StepSpec],
                     index_of: dict[str, int], target: str,
                     passed: set[str]) -> None:
        """Retry reset: the target and every later PASSED step re-run.

        The store rows are cleared through the API (the worker holds no
        store), the in-memory passed set is pruned, and the persisted
        ``LoopState`` drops the same artifacts.
        """
        names = [spec.name for spec in specs[index_of[target]:]]
        self.client.clear_steps(run_id, names)
        passed.difference_update(names)
        runner = self._runner_cache.get(run_id)
        reset = getattr(runner, "reset_steps", None)
        if callable(reset):
            reset(names)

    @staticmethod
    def _run_log_path(run_id: str, step_name: str) -> Path:
        from .git_ops import run_workspace_dir

        return run_workspace_dir(run_id) / "logs" / f"{step_name}.log"

    @staticmethod
    def _step_identity(backend: Sandbox, step_name: str
                       ) -> tuple[str | None, str | None]:
        pod_getter = getattr(backend, "pod_name_for", None)
        log_getter = getattr(backend, "log_ref_for", None)
        pod = pod_getter(step_name) if callable(pod_getter) else None
        log = log_getter(step_name) if callable(log_getter) else None
        return pod, log

    @staticmethod
    def _next_index(specs: list[StepSpec], index_of: dict[str, int],
                    index: int, target: str | None) -> int:
        if target is None:
            return index + 1
        if target == _SUCCESS:
            return len(specs)
        if target == _FAILURE:
            raise StepExecutionError("step routed to the failure terminal")
        if target not in index_of:
            raise StepExecutionError(f"on_pass targets unknown step {target!r}")
        return index_of[target]

    @staticmethod
    def _export_workspace(backend: Sandbox, workspace: Any) -> None:
        hook = getattr(backend, "export_workspace", None)
        if callable(hook) and workspace is not None:
            hook(workspace)

    @staticmethod
    def _import_workspace(backend: Sandbox, workspace: Any) -> None:
        hook = getattr(backend, "import_workspace", None)
        if callable(hook) and workspace is not None:
            hook(workspace)

    def _step_env(self, spec: StepSpec, provider: Any,
                  secret_specs: dict[str, Any] | None = None) -> dict[str, str]:
        env = dict(spec.env or {})
        if spec.secrets:
            from .secret_provider import resolve_step_secrets

            env.update(resolve_step_secrets(
                secret_specs or {}, list(spec.secrets),
                kubernetes=provider, cluster_only=True))
        return env

    def _execute(self, backend: Sandbox, spec: StepSpec,
                 run: dict[str, Any], workspace: Any,
                 env: dict[str, str], log_path: Path | None = None,
                 *, provider: Any = None, resumed: bool = False) -> Any:
        run_id = run["run_id"]
        if spec.kind == "command" and (spec.argv or spec.command):
            return self._run_command(
                step_request(spec, run_id, env=env), backend, spec.name,
                log_path)
        if spec.action == "commit":
            # The fixed commit point runs control-plane side after sync-back;
            # the pipeline's commit step itself must not run in the worker.
            from .step_runner import EngineStepResult

            return EngineStepResult(exit_code=0, stdout="")
        if self.step_runner is not None:
            return self.step_runner(spec, run_id, env)
        runner = self._engine_runner(run, backend, workspace,
                                     provider=provider, resumed=resumed)
        return runner.run_step(spec, env)

    def _run_command(self, request: Any, backend: Sandbox, step_name: str,
                     log_path: Path | None) -> Any:
        """Run a command step, streaming pod output into the run log file.

        The pod's verdict still comes from the terminal result; the file is a
        growing record the viz/SSE feed reads while the step runs.
        """
        stop = threading.Event()
        streamed: list[str] = []

        def pump() -> None:
            try:
                for chunk in backend.stream_logs(step_name):
                    text = chunk if str(chunk).endswith("\n") else f"{chunk}\n"
                    streamed.append(text)
                    if log_path is not None:
                        log_path.parent.mkdir(parents=True, exist_ok=True)
                        with log_path.open("a", encoding="utf-8") as handle:
                            handle.write(text)
                    if stop.is_set():
                        break
            except Exception as exc:  # noqa: BLE001 - logging never fails a run
                logger.warning("log stream failed for %s: %s", step_name, exc)

        thread = threading.Thread(target=pump,
                                  name=f"log-{step_name}", daemon=True)
        thread.start()
        try:
            result = backend.run_step(request)
        finally:
            stop.set()
            thread.join(timeout=2.0)
        if log_path is not None and not "".join(streamed):
            text = getattr(result, "stdout", "") or ""
            if text:
                log_path.parent.mkdir(parents=True, exist_ok=True)
                log_path.write_text(text, encoding="utf-8")
        return result

    def _engine_runner(self, run: dict[str, Any], backend: Sandbox,
                       workspace: Any, *, provider: Any = None,
                       resumed: bool = False) -> Any:
        run_id = run["run_id"]
        cached = self._runner_cache.get(run_id)
        if cached is not None:
            return cached
        from .step_runner import EngineStepRunner

        resolver = None
        if provider is not None:
            resolver = lambda spec: provider.resolve([spec.key])[spec.key]
        runner = EngineStepRunner.for_run(
            run, backend=backend, workspace=workspace,
            secrets=self._resolved_runner_secrets(run),
            resumed=resumed, secret_resolver=resolver,
            egress_profile=run_egress_profile(run.get("overrides") or {}))
        self._runner_cache[run_id] = runner
        pending = self._runner_resets.pop(run_id, None)
        if pending:
            runner.reset_steps(pending)
        return runner

    @staticmethod
    def _resolved_runner_secrets(run: dict[str, Any]) -> dict[str, str]:
        """Resolve every declared secret through the pipeline's own specs.

        Env/file providers resolve here; the kubernetes provider is registered
        by the worker process so the seam resolves it too. The map is keyed by
        step env name, which is what the stage nodes inject.
        """
        overrides = run.get("overrides") or {}
        specs = overrides.get("secrets") or {}
        if not specs:
            return {}
        from .secret_provider import resolve_step_secrets

        provider = _secret_provider_from_run(run)
        resolved: dict[str, str] = {}
        for ref in specs:
            # ``resolve_step_secrets`` keys by step env name; the stage nodes
            # index ``Runtime.secrets`` by ref name, so re-key here.
            values = resolve_step_secrets(specs, [ref], kubernetes=provider,
                                          cluster_only=True)
            if not values:
                from fabriek.engine.secrets import SecretResolutionError
                raise SecretResolutionError(
                    f"secret ref {ref!r} resolved to no value")
            resolved[ref] = next(iter(values.values()))
        return resolved

    @staticmethod
    def _evaluate(spec: StepSpec, result: Any) -> tuple[bool, str | None, str]:
        if getattr(result, "engine_decided", False):
            decision = (getattr(result, "decision", None)
                        or ("pass" if result.gate_ok else "fail"))
            return bool(result.gate_ok), result.gate_verdict, decision
        if not result.succeeded:
            return False, None, "fail"
        if not spec.verdicts:
            return True, spec.gate_verdict, "pass"
        from fabriek.core.verdict import Verdict

        mapping = {text: decision
                   for decision, text in spec.verdicts.items()}
        parsed = Verdict.from_text(result.stdout or "", mapping)
        if not parsed.is_ok():
            return False, None, "fail"
        decision = parsed.unwrap().value
        passed = decision in ("pass", "unverifiable")
        return passed, spec.verdicts.get(decision), decision

    # -- post-run: sync-back, commit, PR/report, notifications ----------

    def _sync_back(self, run: dict[str, Any],
                   existing: str | None = None) -> str:
        slug = str((run.get("overrides") or {}).get("slug") or run["run_id"])
        branch = existing or f"loop/fanout/{slug}"
        if self.syncer is not None:
            self.syncer(run, branch)
        return branch

    def _commit(self, run: dict[str, Any], branch: str) -> None:
        if self.committer is None:
            return
        result = self.committer(run, branch)
        commit_sha = result if isinstance(result, str) else None
        if commit_sha:
            self.client.set_commit_sha(run["run_id"], commit_sha)

    def _publish(self, run: dict[str, Any], branch: str, *,
                 client: Any = None) -> None:
        if client is None:
            if self.github_factory is None:
                return
            client = self.github_factory(run)
        if client is None:
            return
        from .github_client import post_report

        detail = self.client.get_run(run["run_id"])
        viz_url = (self.viz_url_for(run)
                   if self.viz_url_for is not None else None)
        body = (self.report_renderer(detail) if self.report_renderer
                else _default_report(detail,
                                     outcome=RunState.COMPLETED.value,
                                     viz_url=viz_url))
        post_report(client=client, repo_url=run["repo_url"], branch=branch,
                    base=str(run.get("git_ref") or "main"),
                    title=f"fabriek run {run['run_id']}", body=body)

    def _notify(self, run: dict[str, Any], event_type: str,
                outcome: str | None = None) -> None:
        if self.notifier_factory is None:
            return
        ref_name = ("teams_webhook_ref"
                    if (run.get("overrides") or {}).get("teams_webhook_ref")
                    else "webhook")
        try:
            notifier = self.notifier_factory(run)
        except Exception as exc:  # noqa: BLE001 - notification never fails a run
            # The exception text may carry the webhook secret; log only the
            # safe declared ref name and the class.
            logger.error(
                "notification setup failed for run %s (%s) ref %s: %s",
                run.get("run_id"), event_type, ref_name,
                type(exc).__name__)
            return
        if notifier is None:
            return
        payload = dict(run)
        if outcome is not None:
            payload["state"] = outcome
        viz_url = (self.viz_url_for(payload)
                   if self.viz_url_for is not None else None)
        try:
            notifier.notify(event_type=event_type, run=payload,
                            viz_url=viz_url)
        except Exception as exc:  # noqa: BLE001 - loud-log, outcome unchanged
            logger.error("notification failed for run %s (%s): %s",
                         run.get("run_id"), event_type, type(exc).__name__)

    def loop(self, *, max_runs: int | None = None,
             sleep: Callable[[float], None] = time.sleep) -> int:
        processed = 0
        while max_runs is None or processed < max_runs:
            try:
                run = self.run_once()
            except ApiClientError as exc:
                logger.warning("claim failed for worker %s; backing off: %s",
                               self.worker_id, exc)
                sleep(self.poll_interval)
                continue
            if run is None:
                sleep(self.poll_interval)
                continue
            processed += 1
        return processed


_TERMINAL = {RunState.COMPLETED, RunState.FAILED, RunState.CANCELLED}


def _outstanding_from_detail(detail: dict[str, Any]) -> list[str]:
    """Outstanding issues the report can prove from the run's step results.

    Only the latest record per step counts: an append-only history keeps the
    failed attempt of a step that later passed, which is not outstanding.
    """
    latest: dict[str, dict[str, Any]] = {}
    for step in detail.get("steps") or []:
        name = step.get("step_name")
        if name:
            latest[str(name)] = step
    items: list[str] = []
    for name, step in latest.items():
        state = step.get("state")
        if state in (StepState.FAILED.value, StepState.RETRYING.value):
            verdict = step.get("gate_verdict")
            suffix = f" (gate: {verdict})" if verdict else ""
            items.append(f"{name}: {state}{suffix}")
    return items


def _default_report(detail: dict[str, Any], *,
                    outcome: str | None = None,
                    viz_url: str | None = None) -> str:
    from .git_ops import contained_run_path, run_audit_path
    from .report import read_audit, render_report

    run = dict(detail.get("run") or {})
    if outcome is not None:
        run["state"] = outcome
    run_id = run.get("run_id")
    explicit = (run.get("overrides") or {}).get("audit_path")
    audit_path = run_audit_path(run_id) if run_id else None
    if explicit and run_id:
        try:
            audit_path = contained_run_path(run_id, explicit)
        except ValueError:
            # A submitter path outside the run directory is treated as absent;
            # the report reads only the contained default.
            audit_path = run_audit_path(run_id)
    return render_report(run=run,
                         steps=detail.get("steps") or [],
                         audit_events=(read_audit(audit_path)
                                       if audit_path else []),
                         viz_url=viz_url,
                         outstanding=_outstanding_from_detail(detail))


def _backend_from_run(run: dict[str, Any], *, strict: bool = True) -> Sandbox:
    """Build the K8sBackend from the run's submitted isolation config.

    ``strict`` fails loudly on an audit path outside the run directory (the
    run path); cleanup passes ``strict=False`` so retention can still delete a
    run whose submitter set a bad path.
    """
    from .git_ops import contained_run_path, run_audit_path
    from .k8s_backend import K8sBackend, K8sBackendConfig

    overrides = run.get("overrides") or {}
    isolation = overrides.get("isolation") or {}
    image = isolation.get("image")
    if not image:
        raise StepExecutionError(
            "cluster run overrides carry no isolation.image; the submission "
            "must serialise the pipeline's digest-pinned image")
    run_id = run["run_id"]
    explicit = overrides.get("audit_path")
    if explicit:
        if strict:
            audit_path = contained_run_path(run_id, explicit)
        else:
            try:
                audit_path = contained_run_path(run_id, explicit)
            except ValueError:
                audit_path = run_audit_path(run_id)
    else:
        audit_path = run_audit_path(run_id)
    from .k8s_backend import SANDBOX_NAMESPACE

    config = K8sBackendConfig(
        namespace=SANDBOX_NAMESPACE, image=image,
        workspace_pvc=f"workspace-{run_id}", run_id=run_id,
        tenant_id=run["tenant_id"], owner_id=run["owner_id"],
        memory=isolation.get("memory"), cpus=isolation.get("cpus"),
        egress_profile=run_egress_profile(overrides),
        audit_path=audit_path)
    return K8sBackend(config)


def tenant_namespace_from_env() -> str:
    """Tenant Secrets live in the shared fabriek-system namespace."""
    return os.environ.get("FABRIEK_TENANT_NAMESPACE", "fabriek-system")


def tenant_map_from_env() -> Any:
    """Parse the operator's non-sensitive tenant -> Secret map once."""
    from .secret_provider import TenantSecretMap

    raw = os.environ.get("FABRIEK_TENANT_MAP") or "{}"
    return TenantSecretMap.from_json(raw)


def _secret_provider_from_run(run: dict[str, Any]) -> Any:
    from .secret_provider import KubernetesSecretProvider

    tenant = str(run["tenant_id"])
    mapping = tenant_map_from_env()
    secret_name = mapping.secret_for(tenant)
    return KubernetesSecretProvider(
        tenant_namespace_from_env(), tenant=tenant, secret_name=secret_name)


def _resolve_secret(run: dict[str, Any], ref_key: str) -> str:
    """Resolve one per-tenant secret ref at worker runtime (FR-6.10).

    The CLI flag names either a pipeline ``secrets:`` ref (resolved through its
    declared env/file/kubernetes provider) or, for back-compat, a direct
    ``<secret>/<key>`` locator. Values never ride on the run record.
    """
    overrides = run.get("overrides") or {}
    value = overrides.get(ref_key)
    if not value:
        raise StepExecutionError(
            f"{ref_key} is not configured for run {run.get('run_id')}: cluster "
            "mode resolves it through the secret seam, never an env value")
    specs = overrides.get("secrets") or {}
    spec = specs.get(str(value))
    if isinstance(spec, dict):
        from .secret_provider import resolve_step_secrets

        provider = (_secret_provider_from_run(run)
                    if spec.get("from") == "kubernetes" else None)
        resolved = resolve_step_secrets(specs, [str(value)],
                                        kubernetes=provider,
                                        cluster_only=True)
        if not resolved:
            raise StepExecutionError(
                f"{ref_key} ref {value!r} resolved to no value for run "
                f"{run.get('run_id')}")
        return next(iter(resolved.values()))
    provider = _secret_provider_from_run(run)
    return provider.resolve([str(value)])[str(value)]


def _github_from_run(run: dict[str, Any]) -> Any:
    from .github_client import GitHubClient

    ref_key = "github_token_ref"
    if not (run.get("overrides") or {}).get(ref_key):
        logger.warning(
            "run %s has no %s: the PR path is skipped (the commit and branch "
            "remain the record)", run.get("run_id"), ref_key)
        return None
    return GitHubClient(_resolve_secret(run, ref_key))


def _notifier_from_run(run: dict[str, Any]) -> Any:
    from .notify import TeamsNotifier

    ref_key = "teams_webhook_ref"
    if not (run.get("overrides") or {}).get(ref_key):
        logger.error(
            "run %s has no %s: Teams notifications stay disabled (the PR "
            "comment and viz remain the record)", run.get("run_id"), ref_key)
        return None
    return TeamsNotifier(_resolve_secret(run, ref_key))


_WORKSPACES: dict[str, Path] = {}


def _workspace_from_run(run: dict[str, Any]) -> Path:
    """Clone the consumer repo once per run, control-plane side."""
    from .git_ops import clone_workspace, cluster_workspaces_root

    run_id = run["run_id"]
    if run_id not in _WORKSPACES:
        token = (_resolve_secret(run, "git_token_ref")
                 if (run.get("overrides") or {}).get("git_token_ref") else None)
        _WORKSPACES[run_id] = clone_workspace(
            run, cluster_workspaces_root(), token=token)
    return _WORKSPACES[run_id]


def _sync_back_from_run(run: dict[str, Any], branch: str) -> None:
    from .git_ops import ensure_branch

    workspace = _workspace_from_run(run)
    overrides = run.get("overrides") or {}
    base_sha = overrides.get("git_sha")
    token = (_resolve_secret(run, "git_token_ref")
             if overrides.get("git_token_ref") else None)
    # Checkout/creation runs BEFORE the import: importing first and then
    # switching branch would discard or overwrite the run's edits.
    ensure_branch(workspace, branch, base_sha=base_sha,
                  repo_url=str(run.get("repo_url") or ""), token=token)
    backend = _backend_from_run(run)
    try:
        backend.import_workspace(workspace)
    finally:
        backend.close()


def _commit_from_run(run: dict[str, Any], branch: str) -> str | None:
    """Commit and push the branch with the tenant-scoped credential."""
    from .git_ops import commit_all, push_branch

    overrides = run.get("overrides") or {}
    workspace = _workspace_from_run(run)
    ref_key = "git_token_ref"
    token = (_resolve_secret(run, ref_key)
             if overrides.get(ref_key) else None)
    sha = commit_all(
        workspace, _commit_message(run),
        environ={"FABRIEK_GIT_AUTHOR_NAME":
                 str(overrides.get("git_author_name") or ""),
                 "FABRIEK_GIT_AUTHOR_EMAIL":
                 str(overrides.get("git_author_email") or "")})
    if sha is None:
        return None
    push_branch(workspace, branch, token=token,
                repo_url=str(run.get("repo_url") or ""))
    return sha


def _commit_message(run: dict[str, Any]) -> str:
    overrides = run.get("overrides") or {}
    subject = overrides.get("entry") or overrides.get("slug") or run["run_id"]
    return f"feat: construct {subject} (fabriek cluster run)"


def _remove_run_data_dir(run_id: str) -> None:
    """Remove the run's control-plane directory, tolerating only absence.

    A filesystem failure is loud so the store row survives and the next
    retention pass retries; ``ignore_errors=True`` would delete the row while
    the data leaked.
    """
    import shutil

    from .git_ops import run_workspace_dir

    path = run_workspace_dir(run_id)
    try:
        shutil.rmtree(path)
    except FileNotFoundError:
        return


def cleanup_run_resources(run: dict[str, Any], *,
                          backend_factory: Callable[[dict[str, Any]], Any]
                          | None = None) -> None:
    """Retention: delete the run's labelled Kubernetes resources, then its
    control-plane workspace, audit, and logs in one idempotent step.

    Kubernetes cleanup runs first and must fully drain; only then is the
    run-data directory removed and the store row eligible for deletion. Any
    failure leaves the row discoverable for the next retention pass.
    """
    from .run_store import is_legacy_run

    if is_legacy_run(run.get("overrides") or {}):
        # A retired legacy row's old namespace was verified absent by the
        # operator; only its control-plane run-data remains to remove. Its old
        # resources never lived in the shared sandbox, so do not guess at it.
        _remove_run_data_dir(run["run_id"])
        return
    factory = backend_factory or (lambda r: _backend_from_run(r, strict=False))
    backend = factory(run)
    try:
        cleanup = getattr(backend, "cleanup_run", None)
        if callable(cleanup):
            cleanup()
    finally:
        backend.destroy()
    _remove_run_data_dir(run["run_id"])


def api_client_from_env(environ: dict[str, str] | None = None) -> ApiClient:
    """Build the worker client, failing fast when its token is absent."""
    from .auth import api_token_from_env

    env = os.environ if environ is None else environ
    base_url = env.get("FABRIEK_API_URL")
    if not base_url:
        raise SystemExit("FABRIEK_API_URL is not set")
    return ApiClient(base_url, token=api_token_from_env(env))


def _main() -> int:
    base_url = os.environ.get("FABRIEK_API_URL")
    if not base_url:
        raise SystemExit("FABRIEK_API_URL is not set")
    worker_id = os.environ.get("FABRIEK_WORKER_ID", "worker-1")
    Worker(api_client_from_env(), worker_id=worker_id,
           backend_factory=_backend_from_run,
           secret_provider_factory=_secret_provider_from_run,
           workspace_factory=_workspace_from_run,
           syncer=_sync_back_from_run,
           committer=_commit_from_run,
           github_factory=_github_from_run,
           notifier_factory=_notifier_from_run).loop()
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())

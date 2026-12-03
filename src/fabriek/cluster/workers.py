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

import json
import logging
import os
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
    """The submission API answered with an error status."""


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
    egress: dict[str, Any] | None = None
    action: str | None = None


_SUCCESS = "success"
_FAILURE = "failure"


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
        egress = entry.get("egress")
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
            egress=(dict(egress) if isinstance(egress, dict) else None),
            action=(str(entry["action"]) if entry.get("action") else None)))
    return specs


def pending_steps(specs: Iterable[StepSpec],
                  completed: Iterable[str]) -> list[StepSpec]:
    done = set(completed)
    return [spec for spec in specs if spec.name not in done]


def _mount_set_from_spec(spec: StepSpec):
    from fabriek.engine.mounts import Mount, MountSet

    return MountSet(mounts=tuple(
        Mount(path=mount["path"], mode=mount["mode"]) for mount in spec.mounts))


def _egress_policy_from_spec(spec: StepSpec):
    from fabriek.engine.egress_policy import (BROWSER, EgressPolicy,
                                              TargetEntry)

    if spec.egress is None:
        return None
    if spec.egress.get("class") == BROWSER:
        return EgressPolicy(policy_class=BROWSER)
    return EgressPolicy(targets=tuple(
        TargetEntry.from_spec(target) for target in spec.egress.get("targets", ())))


def step_request(spec: StepSpec, run_id: str, *,
                 env: dict[str, str] | None = None
                 ) -> SandboxExecutionRequest:
    if not spec.argv:
        raise ValueError(f"step {spec.name!r} has no command")
    return SandboxExecutionRequest(
        argv=list(spec.argv), cwd=spec.cwd,
        env=dict(env if env is not None else (spec.env or {})),
        step=spec.name, pipeline=run_id,
        mount_set=_mount_set_from_spec(spec),
        egress_policy=_egress_policy_from_spec(spec))


class ApiClient:
    """Thin JSON client for the submission API (real HTTP, stdlib only)."""

    def __init__(self, base_url: str, *, token: str | None = None,
                 timeout: float = 30.0):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _request(self, method: str, path: str,
                 body: dict[str, Any] | None = None) -> Any:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(
            self.base_url + path, data=data, method=method,
            headers=self._headers())
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                payload = resp.read()
                return json.loads(payload.decode("utf-8")) if payload else None
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise ApiClientError(
                f"{method} {path} failed with {exc.code}: {detail}") from exc

    def submit(self, **fields: Any) -> dict[str, Any]:
        return self._request("POST", "/runs", fields)

    def claim(self, worker_id: str) -> dict[str, Any] | None:
        payload = self._request("POST", "/runs/claim",
                                {"worker_id": worker_id})
        return payload.get("run") if payload else None

    def get_run(self, run_id: str) -> dict[str, Any]:
        return self._request("GET", f"/runs/{run_id}")

    def heartbeat(self, run_id: str, worker_id: str) -> bool:
        payload = self._request("POST", f"/runs/{run_id}/heartbeat",
                                {"worker_id": worker_id})
        return bool(payload.get("ok"))

    def transition(self, run_id: str, state: RunState,
                   detail: str | None = None) -> dict[str, Any]:
        return self._request("POST", f"/runs/{run_id}/state",
                             {"state": state.value, "detail": detail})

    def record_step(self, run_id: str, **fields: Any) -> dict[str, Any]:
        return self._request("POST", f"/runs/{run_id}/steps", fields)

    def set_branch(self, run_id: str, branch: str) -> dict[str, Any]:
        return self._request("POST", f"/runs/{run_id}/branch",
                             {"branch": branch})

    def cancel(self, run_id: str) -> dict[str, Any]:
        return self._request("POST", f"/runs/{run_id}/cancel", {})

    def delete_run(self, run_id: str) -> bool:
        payload = self._request("DELETE", f"/runs/{run_id}")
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

    def run_once(self) -> dict[str, Any] | None:
        run = self.client.claim(self.worker_id)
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
                    self._run_steps(run, specs)
                    self.client.transition(run_id, RunState.SYNC_BACK, "sync-back")
                    branch = self._sync_back(run, branch)
                    self.client.set_branch(run_id, branch)
                    self.client.transition(run_id, RunState.COMMIT, "commit")
                    self._commit(run, branch)
                elif current == RunState.SYNC_BACK.value:
                    branch = self._sync_back(run, branch)
                    self.client.set_branch(run_id, branch)
                    self.client.transition(run_id, RunState.COMMIT,
                                           "re-adopted; committing")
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
                    if current not in self._POST_COMMIT_STATES:
                        self.client.transition(run_id, RunState.PR_OPEN,
                                               "pr-open")
                    self._publish(run, branch)
                    if current != RunState.PR_COMMENT.value:
                        self.client.transition(run_id, RunState.PR_COMMENT,
                                               "pr-comment")
                completed = self.client.transition(run_id, RunState.COMPLETED,
                                                   "completed")
                # Notify from the completed record so the card carries the final
                # outcome, repo, and branch rather than the claimed snapshot
                # (FR-6.13). Delivery failure never changes the outcome.
                self._notify(completed, "run_completed",
                             outcome=RunState.COMPLETED.value)
                return completed
        except Exception as exc:  # noqa: BLE001 - the run fails loud
            self._notify(run, "run_failed", outcome=RunState.FAILED.value)
            return self.client.transition(
                run_id, RunState.FAILED, f"{type(exc).__name__}: {exc}")

    @contextmanager
    def _lease_keeper(self, run_id: str):
        """Heartbeat on an interval while the worker holds the run.

        A step pod can run far longer than the 30s lease, so a heartbeat only
        at step boundaries would let another worker re-adopt a live run
        (NFR-6.4).
        """
        stop = threading.Event()

        def beat() -> None:
            while not stop.wait(self.heartbeat_interval):
                try:
                    self.client.heartbeat(run_id, self.worker_id)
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
                self.client.transition(run_id, state, detail)
                continue
            self.client.transition(run_id, state, state.value.lower())
        if re_adopted and current == RunState.RUNNING.value:
            # Re-adopted mid-run: record the resume note without re-running the
            # completed lifecycle states (the event stream stays append-only).
            self.client.transition(run_id, RunState.RUNNING,
                                   "re-adopted; resuming")

    def _run_steps(self, run: dict[str, Any],
                   specs: list[StepSpec]) -> None:
        run_id = run["run_id"]
        detail = self.client.get_run(run_id)
        passed = {step["step_name"] for step in detail.get("steps", [])
                  if step.get("state") == StepState.PASSED.value}
        # The host-side commit action is executed by the worker's commit
        # phase, not as a step pod; record it as satisfied here.
        for spec in specs:
            if spec.action == "commit" and spec.name not in passed:
                self.client.record_step(run_id, step_name=spec.name,
                                        state=StepState.PASSED.value,
                                        attempt=0)
                passed.add(spec.name)
        if not any(spec.name not in passed for spec in specs):
            return
        if self.backend_factory is None:
            raise StepExecutionError(
                "a run with pending steps requires a sandbox backend")
        backend = self.backend_factory(run)
        try:
            for prepare in ("ensure_namespace", "ensure_workspace_pvc",
                            "ensure_network_policy"):
                hook = getattr(backend, prepare, None)
                if callable(hook):
                    hook()
            provider = (self.secret_provider_factory(run)
                        if self.secret_provider_factory is not None else None)
            workspace = (self.workspace_factory(run)
                         if self.workspace_factory is not None else None)
            self._export_workspace(backend, workspace)
            self._execute_graph(run, specs, backend, provider, passed,
                                workspace)
            self._import_workspace(backend, workspace)
        finally:
            backend.destroy()

    def _execute_graph(self, run: dict[str, Any], specs: list[StepSpec],
                       backend: Sandbox, provider: Any,
                       passed: set[str], workspace: Any = None) -> None:
        run_id = run["run_id"]
        max_attempts = int((run.get("overrides") or {}).get("max_attempts") or 1)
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
                backend.provision(spec.setup)
            attempt = attempts.get(spec.name, 0)
            self.client.heartbeat(run_id, self.worker_id)
            self.client.record_step(run_id, step_name=spec.name,
                                    state=StepState.POD_PENDING.value,
                                    attempt=attempt)
            self.client.record_step(run_id, step_name=spec.name,
                                    state=StepState.POD_RUNNING.value,
                                    attempt=attempt)
            env = self._step_env(spec, provider)
            result = self._execute(backend, spec, run, workspace, env)
            pod_name, log_ref = self._step_identity(backend, spec.name)
            if spec.verdicts:
                self.client.record_step(
                    run_id, step_name=spec.name,
                    state=StepState.GATE_REVIEW.value, attempt=attempt)
                self._notify(run, "gate_waiting_review",
                             outcome=RunState.RUNNING.value)
            ok, gate = self._evaluate(spec, result)
            self.client.record_step(
                run_id, step_name=spec.name,
                state=(StepState.PASSED.value if ok
                       else StepState.FAILED.value),
                attempt=attempt, exit_code=result.exit_code, gate_verdict=gate,
                pod_name=pod_name, log_ref=log_ref)
            if ok:
                passed.add(spec.name)
                attempts.pop(spec.name, None)
                index = self._next_index(specs, index_of, index, spec.on_pass)
                continue
            target = spec.on_fail
            if spec.retry and target and attempt + 1 < max_attempts:
                attempts[spec.name] = attempt + 1
                if target in index_of:
                    index = index_of[target]
                    continue
                raise StepExecutionError(
                    f"step {spec.name!r}: on_fail targets unknown step "
                    f"{target!r}")
            raise StepExecutionError(
                f"step {spec.name!r} failed (exit {result.exit_code})")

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

    def _step_env(self, spec: StepSpec, provider: Any) -> dict[str, str]:
        env = dict(spec.env or {})
        if spec.secrets and provider is not None:
            resolved = provider.resolve(list(spec.secrets))
            for key, value in resolved.items():
                env[key] = value
        return env

    def _execute(self, backend: Sandbox, spec: StepSpec,
                 run: dict[str, Any], workspace: Any,
                 env: dict[str, str]) -> Any:
        run_id = run["run_id"]
        if spec.kind == "command" and spec.argv:
            return backend.run_step(step_request(spec, run_id, env=env))
        if spec.action == "commit":
            # The fixed commit point runs control-plane side after sync-back;
            # the pipeline's commit step itself must not run in the worker.
            from .step_runner import EngineStepResult

            return EngineStepResult(exit_code=0, stdout="")
        if self.step_runner is not None:
            return self.step_runner(spec, run_id, env)
        from .step_runner import EngineStepRunner

        runner = EngineStepRunner.for_run(run, backend=backend,
                                          workspace=workspace)
        return runner.run_step(spec, env)

    @staticmethod
    def _evaluate(spec: StepSpec, result: Any) -> tuple[bool, str | None]:
        if getattr(result, "engine_decided", False):
            return bool(result.gate_ok), result.gate_verdict
        if not result.succeeded:
            return False, None
        if not spec.verdicts:
            return True, spec.gate_verdict
        from fabriek.core.verdict import Verdict

        mapping = {text: decision for decision, text in spec.verdicts.items()}
        parsed = Verdict.from_text(result.stdout or "", mapping)
        if not parsed.is_ok():
            return False, None
        decision = parsed.unwrap().value
        return decision == "pass", spec.verdicts.get(decision)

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
        self.committer(run, branch)

    def _publish(self, run: dict[str, Any], branch: str) -> None:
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
        try:
            notifier = self.notifier_factory(run)
        except Exception as exc:  # noqa: BLE001 - notification never fails a run
            logger.error("notification setup failed for run %s (%s): %s",
                         run.get("run_id"), event_type, exc)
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
                         run.get("run_id"), event_type, exc)

    def loop(self, *, max_runs: int | None = None,
             sleep: Callable[[float], None] = time.sleep) -> int:
        processed = 0
        while max_runs is None or processed < max_runs:
            run = self.run_once()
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
    from .git_ops import run_audit_path
    from .report import read_audit, render_report

    run = dict(detail.get("run") or {})
    if outcome is not None:
        run["state"] = outcome
    audit_path = (run.get("overrides") or {}).get("audit_path")
    if not audit_path and run.get("run_id"):
        audit_path = run_audit_path(run["run_id"])
    return render_report(run=run,
                         steps=detail.get("steps") or [],
                         audit_events=read_audit(audit_path),
                         viz_url=viz_url,
                         outstanding=_outstanding_from_detail(detail))


def _backend_from_run(run: dict[str, Any]) -> Sandbox:
    """Build the K8sBackend from the run's submitted isolation config."""
    from .git_ops import run_audit_path
    from .k8s_backend import K8sBackend, K8sBackendConfig

    overrides = run.get("overrides") or {}
    isolation = overrides.get("isolation") or {}
    image = isolation.get("image")
    if not image:
        raise StepExecutionError(
            "cluster run overrides carry no isolation.image; the submission "
            "must serialise the pipeline's digest-pinned image")
    namespace = run.get("sandbox_namespace") or f"fabriek-run-{run['run_id']}"
    audit_path = overrides.get("audit_path") or run_audit_path(run["run_id"])
    config = K8sBackendConfig(
        namespace=namespace, image=image,
        workspace_pvc="workspace", run_id=run["run_id"],
        tenant_id=run["tenant_id"], owner_id=run["owner_id"],
        memory=isolation.get("memory"), cpus=isolation.get("cpus"),
        audit_path=audit_path)
    return K8sBackend(config)


def _secret_provider_from_run(run: dict[str, Any]) -> Any:
    from .secret_provider import KubernetesSecretProvider

    namespace = run.get("sandbox_namespace") or f"fabriek-run-{run['run_id']}"
    return KubernetesSecretProvider(namespace)


def _resolve_secret(run: dict[str, Any], ref_key: str) -> str:
    """Resolve one per-tenant secret ref at worker runtime (FR-6.10).

    Values never ride on the run record or the pipeline config; the ref is
    named in the run overrides and resolved through the SecretSpec seam.
    """
    locator = (run.get("overrides") or {}).get(ref_key)
    if not locator:
        raise StepExecutionError(
            f"{ref_key} is not configured for run {run.get('run_id')}: cluster "
            "mode resolves it through the secret seam, never an env value")
    provider = _secret_provider_from_run(run)
    return provider.resolve([str(locator)])[str(locator)]


def _github_from_run(run: dict[str, Any]) -> Any:
    from .github_client import GitHubClient

    return GitHubClient(_resolve_secret(run, "github_token_ref"))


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
    from .git_ops import clone_workspace

    from .git_ops import cluster_workspaces_root

    run_id = run["run_id"]
    if run_id not in _WORKSPACES:
        _WORKSPACES[run_id] = clone_workspace(run, cluster_workspaces_root())
    return _WORKSPACES[run_id]


def _sync_back_from_run(run: dict[str, Any], branch: str) -> None:
    from .git_ops import ensure_branch

    workspace = _workspace_from_run(run)
    backend = _backend_from_run(run)
    try:
        backend.import_workspace(workspace)
    finally:
        backend.close()
    ensure_branch(workspace, branch)


def _commit_from_run(run: dict[str, Any], branch: str) -> None:
    """Commit and push the branch with the tenant-scoped credential."""
    from .git_ops import (authenticated_url, commit_all, push_branch,
                          set_remote_url)

    workspace = _workspace_from_run(run)
    ref_key = "git_token_ref"
    token = (_resolve_secret(run, ref_key)
             if (run.get("overrides") or {}).get(ref_key) else None)
    if token:
        set_remote_url(workspace, authenticated_url(
            str(run["repo_url"]), token))
    commit_all(workspace, _commit_message(run))
    push_branch(workspace, branch)


def _commit_message(run: dict[str, Any]) -> str:
    overrides = run.get("overrides") or {}
    subject = overrides.get("entry") or overrides.get("slug") or run["run_id"]
    return f"feat: construct {subject} (fabriek cluster run)"


def cleanup_run_resources(run: dict[str, Any], *,
                          backend_factory: Callable[[dict[str, Any]], Any]
                          | None = None) -> None:
    """Retention: delete the sandbox namespace (cascading the PVC) and the
    run's control-plane workspace, audit, and logs in one idempotent step.

    The namespace is deleted before the store rows, so a failed cleanup leaves
    the run discoverable for the next pass instead of leaking the namespace.
    """
    import shutil

    from .git_ops import run_workspace_dir

    factory = backend_factory or _backend_from_run
    backend = factory(run)
    try:
        delete = getattr(backend, "delete_namespace", None)
        if callable(delete):
            delete()
    finally:
        backend.destroy()
        shutil.rmtree(run_workspace_dir(run["run_id"]), ignore_errors=True)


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

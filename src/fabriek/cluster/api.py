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
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

from .run_store import (Run, RunState, RunStore, StepRecord, StepState,
                        StoreError)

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


class SubmissionApi:
    """Route table over one :class:`RunStore`."""

    def __init__(self, store: RunStore,
                 autoscale: Callable[[int], None] | None = None):
        self.store = store
        self.autoscale = autoscale or (lambda _depth: None)

    def submit(self, body: dict[str, Any]) -> dict[str, Any]:
        try:
            run = self.store.submit_run(
                tenant_id=str(body.get("tenant_id") or ""),
                owner_id=str(body.get("owner_id") or ""),
                repo_url=str(body.get("repo_url") or ""),
                git_ref=str(body.get("git_ref") or ""),
                pipeline_path=body.get("pipeline_path"),
                secret_refs=body.get("secret_refs") or (),
                overrides=body.get("overrides") or {},
                run_id=body.get("run_id"))
        except (StoreError, ValueError) as exc:
            raise ApiError(HTTPStatus.BAD_REQUEST, str(exc)) from exc
        self.autoscale(self.store.pending_depth())
        return run_payload(run)

    def claim(self, worker_id: str) -> dict[str, Any] | None:
        if not worker_id:
            raise ApiError(HTTPStatus.BAD_REQUEST, "worker_id is required")
        run = self.store.claim_run(worker_id)
        return run_payload(run) if run else None

    def transition(self, run_id: str, state: str,
                   detail: str | None) -> dict[str, Any]:
        try:
            parsed = RunState(state)
        except ValueError as exc:
            raise ApiError(HTTPStatus.BAD_REQUEST,
                           f"unknown run state: {state}") from exc
        try:
            run = self.store.transition(run_id, parsed, detail)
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
                gate_verdict=body.get("gate_verdict"))
        except (ValueError, TypeError) as exc:
            raise ApiError(HTTPStatus.BAD_REQUEST, str(exc)) from exc
        return step_payload(step)


class ApiError(Exception):
    def __init__(self, status: HTTPStatus, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _handler_class(api: SubmissionApi) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "fabriek-submission/1"

        def log_message(self, *_args) -> None:
            pass

        def _send(self, status: int, payload: Any) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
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
                self._send(exc.status, {"error": exc.message})

        def _route(self, method: str) -> None:
            parsed = urlsplit(self.path)
            path = parsed.path.rstrip("/") or "/"
            query = parse_qs(parsed.query)
            if method == "GET" and path == "/health":
                self._send(HTTPStatus.OK, {"status": "ok"})
                return
            if method == "POST" and path == "/runs":
                self._send(HTTPStatus.CREATED, api.submit(self._body()))
                return
            if method == "POST" and path == "/runs/claim":
                worker_id = str(self._body().get("worker_id") or "")
                claimed = api.claim(worker_id)
                self._send(HTTPStatus.OK, {"run": claimed})
                return
            if method == "GET" and path == "/runs":
                owner = (query.get("owner_id") or [None])[0]
                states = [RunState(value)
                          for value in (query.get("state") or [])]
                runs = api.store.list_runs(owner_id=owner,
                                           states=states or None)
                self._send(HTTPStatus.OK,
                           {"runs": [run_payload(run) for run in runs]})
                return
            parts = path.strip("/").split("/")
            if len(parts) >= 2 and parts[0] == "runs":
                run_id = parts[1]
                suffix = parts[2] if len(parts) > 2 else None
                current = api.store.get_run(run_id)
                if current is None and not (method == "DELETE"):
                    raise ApiError(HTTPStatus.NOT_FOUND,
                                   f"unknown run: {run_id}")
                if method == "GET" and suffix is None:
                    self._send(HTTPStatus.OK, self._detail(api, run_id))
                    return
                if suffix == "steps" and method == "POST":
                    self._send(HTTPStatus.CREATED,
                               api.record_step(run_id, self._body()))
                    return
                if suffix == "steps" and method == "GET":
                    steps = [step_payload(step)
                             for step in api.store.steps_for_run(run_id)]
                    self._send(HTTPStatus.OK, {"steps": steps})
                    return
                if suffix == "heartbeat" and method == "POST":
                    worker_id = str(self._body().get("worker_id") or "")
                    ok = api.store.heartbeat(run_id, worker_id)
                    self._send(HTTPStatus.OK if ok else HTTPStatus.CONFLICT,
                               {"ok": ok})
                    return
                if suffix == "state" and method == "POST":
                    body = self._body()
                    self._send(HTTPStatus.OK, api.transition(
                        run_id, str(body.get("state") or ""),
                        body.get("detail")))
                    return
                if suffix == "cancel" and method == "POST":
                    self._send(HTTPStatus.OK,
                               run_payload(api.store.cancel_run(run_id)))
                    return
                if suffix == "branch" and method == "POST":
                    branch = str(self._body().get("branch") or "")
                    self._send(HTTPStatus.OK,
                               run_payload(api.store.set_branch(run_id, branch)))
                    return
            if method == "DELETE" and len(parts) == 2 and parts[0] == "runs":
                removed = api.store.delete_run(parts[1])
                self._send(HTTPStatus.OK if removed else HTTPStatus.NOT_FOUND,
                           {"deleted": removed})
                return
            raise ApiError(HTTPStatus.NOT_FOUND, f"no route: {method} {path}")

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
              host: str = "127.0.0.1"
              ) -> tuple[_ReuseSafeServer, threading.Thread]:
    """Bind the submission API and serve it on a daemon thread.

    ``host`` defaults to loopback for local use; the in-cluster Deployment
    binds ``0.0.0.0`` so the ClusterIP Service can reach the pod.
    """
    api = SubmissionApi(store, autoscale=autoscale)
    httpd = _ReuseSafeServer((host, port), _handler_class(api))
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
    httpd, _thread = serve_api(store, port, autoscale=autoscaler_from_env(),
                               host=host)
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

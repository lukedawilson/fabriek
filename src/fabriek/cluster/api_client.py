"""Token-aware submission-API client and the read adapter the viz uses.

The worker, retention, and the deployed viz all talk to the submission API,
never the SQLite file (the API is the only writer). ``RunApiStore`` gives the
viz the same read surface a local :class:`RunStore` exposes, so
``ClusterViewData`` is a source swap rather than a transport change.
"""

from __future__ import annotations

import os
from typing import Any, Iterable

from .run_store import Run, RunState, StepRecord, StepState
from .workers import ApiClient, ApiClientError, InvalidRunIdError

__all__ = ["ApiClient", "ApiClientError", "RunApiStore", "client_from_env"]


def client_from_env() -> ApiClient:
    base_url = os.environ.get("FABRIEK_API_URL")
    if not base_url:
        raise SystemExit("FABRIEK_API_URL is not set")
    return ApiClient(base_url, token=os.environ.get("FABRIEK_API_TOKEN"))


def _run_from_payload(payload: dict[str, Any]) -> Run:
    overrides = payload.get("overrides") or {}
    return Run(
        run_id=str(payload["run_id"]),
        tenant_id=str(payload.get("tenant_id") or ""),
        owner_id=str(payload.get("owner_id") or ""),
        repo_url=str(payload.get("repo_url") or ""),
        git_ref=str(payload.get("git_ref") or ""),
        pipeline_path=payload.get("pipeline_path"),
        state=RunState(str(payload.get("state"))),
        branch=payload.get("branch"),
        worker_id=payload.get("worker_id"),
        lease_heartbeat=payload.get("lease_heartbeat"),
        created_at=str(payload.get("created_at") or ""),
        completed_at=payload.get("completed_at"),
        secret_refs=tuple(payload.get("secret_refs") or ()),
        overrides=overrides,
        fencing_token=payload.get("fencing_token"),
        commit_sha=payload.get("commit_sha"),
    )


def _step_from_payload(payload: dict[str, Any]) -> StepRecord:
    return StepRecord(
        run_id=str(payload["run_id"]),
        step_name=str(payload["step_name"]),
        state=StepState(str(payload.get("state"))),
        pod_name=payload.get("pod_name"),
        pod_namespace=payload.get("pod_namespace"),
        image_digest=payload.get("image_digest"),
        attempt=int(payload.get("attempt") or 0),
        started_at=payload.get("started_at"),
        finished_at=payload.get("finished_at"),
        exit_code=payload.get("exit_code"),
        log_ref=payload.get("log_ref"),
        gate_verdict=payload.get("gate_verdict"),
    )


class RunApiStore:
    """Read-only ``RunStore`` surface backed by the submission API."""

    def __init__(self, client: ApiClient):
        self.client = client

    def list_runs(self, *, tenant_id: str | None = None,
                  owner_id: str | None = None,
                  states: Iterable[RunState] | None = None) -> list[Run]:
        # tenant_id is accepted for RunStore-surface compatibility; the
        # API derives the tenant from the token identity, never a query
        # parameter.
        runs = self.client.list_runs(owner_id=owner_id,
                                     states=tuple(states or ()))
        return [_run_from_payload(run) for run in runs]

    def get_run(self, run_id: str) -> Run | None:
        try:
            detail = self.client.get_run(run_id)
        except InvalidRunIdError:
            # A malformed viewer-supplied id is "not found", not a 500. Only
            # InvalidRunIdError is caught; a plain ValueError from a malformed
            # FABRIEK_API_URL must stay loud.
            return None
        except ApiClientError as exc:
            if exc.status == 404:
                return None
            raise
        run = detail.get("run") if isinstance(detail, dict) else None
        return _run_from_payload(run) if run else None

    def steps_for_run(self, run_id: str) -> list[StepRecord]:
        detail = self.client.get_run(run_id)
        return [_step_from_payload(step)
                for step in (detail.get("steps") or [])]

    def events_for_run(self, run_id: str) -> list[dict[str, Any]]:
        detail = self.client.get_run(run_id)
        return list(detail.get("events") or [])

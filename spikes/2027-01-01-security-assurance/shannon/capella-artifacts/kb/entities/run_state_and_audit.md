# Run State, Checkpoints, and Audit Logs

**Files:** `src/fabriek/core/run/{model,projection,legacy}.py`,
`src/fabriek/core/view/read_model.py`, `src/fabriek/reporting/sources.py`,
`src/fabriek/backends/docker/backend.py` (`append_audit_record`, container
registry, `reap_orphaned_containers`), `src/fabriek/engine/run_status.py`

**Criticality:** STANDARD (integrity of the audit trail and resume state).

## Role

Per-run state lives in the run state dir: the engine-owned **export**
(`exports/<id>/`), captured artifacts, `last-error.md`, and the checkpointed
`RunRecord`/`StepAttempt` model used for resume and for the history/reporting
views. The isolation state dir (host-only, never mounted into the sandbox) holds
`sandbox-audit.jsonl` (rotated to `.1` past 5 MB), the container registry
`container-registry.jsonl`, host-side caches, and `egress-events-<id>.jsonl`
until it is merged into the audit log at `close()`.

- Every sandbox exec appends one audit record: timestamp, pipeline, step,
  `request_digest` (sha256 of argv + cwd + env **key names**), backend,
  container, exit code, timeout, duration, optional infra reason.
- The registry records name, run id, resource id, owner pid and pid start time so
  `reap_orphaned_containers` can remove only engine-owned objects whose owner is
  provably dead (`_CONTAINER_NAME_RE` / `_NETWORK_NAME_RE`, pid + `ps -o lstart`).
- Registry read-modify-write cycles are serialised with an `fcntl.flock` on a
  sibling `.lock` file.

## Constraints

- The egress events file is created 0600 and bind-mounted rw into the proxy
  container, which appends its own enforcement decisions - the audit trail for
  egress is written by the component being audited.
- Run state is read back host-side by `reporting`/`viz` and is not re-validated;
  run ids are only pattern-checked at the HTTP layer.

## Related

- [Localhost HTTP Surfaces](entities/viz_http_surface.md)
- [CWE-200](vulnerabilities/CWE-200.md)

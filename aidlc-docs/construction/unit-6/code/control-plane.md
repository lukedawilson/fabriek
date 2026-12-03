# Unit 6 code: control plane

Files: `src/fabriek/cluster/run_store.py`, `api.py`, `api_client.py`,
`workers.py`, `secret_provider.py`, `retention.py`, `step_runner.py`, tests
`test_run_store.py`, `test_submission_api.py`, `test_workers.py`,
`test_cluster_secret_provider.py`, `test_cluster_step_runner.py`.

- `RunStore` owns SQLite: runs double as the queue, state transitions are
  append-only events, step results are per attempt, and the API is the only
  writer in the deployed shape. A transition table rejects moves out of
  terminal states and skipped moves; cancel and failure stay legal from every
  non-terminal state. `_init_schema` migrates an existing v1 database in place
  (fencing, lease epoch, and `commit_sha` columns) so no stored `runs.sqlite`
  fails with `no such column`.
- Leasing: claim writes worker id, heartbeat, and a fencing token; heartbeat
  every 10s, lease expires after 30s, and a new worker re-adopts and resumes
  from the last PASSED step. Non-terminal heartbeat, step, and transition
  writes present the token and a stale token is a 409; only the API cancel
  route is exempt.
- `serve_api` is a stdlib ThreadingHTTPServer with submit, claim, heartbeat,
  state, step, branch, commit_sha, clear-steps (`POST /runs/{id}/steps/clear`),
  cancel, and delete routes; an autoscale hook receives pending depth. Submit
  validates the run id at the boundary and returns 400 for a traversal,
  absolute, over-51-character, or trailing-hyphen id.
- Every route except `/health` requires a bearer token. The token map merges
  `FABRIEK_API_TOKENS` (viewers) and `FABRIEK_SYSTEM_TOKENS` (workers and
  retention), is compared in constant time, and yields the tenant, owner, role,
  and scope that authorize the route. Viewers see only their tenant and owner;
  workers and retention are tenant-scoped unless `scope: all`.
- `Worker` drives CLONING, PROVISIONING, READY, RUNNING, SYNC_BACK, COMMIT,
  COMPLETED and fails loud on a failed step. Steps execute through the
  `Sandbox` interface, so the cluster backend is a drop-in.
- `KubernetesSecretProvider` implements the SecretSpec `resolve` contract from
  one namespace, decoding Secret data strictly. `register_cluster_provider`
  extends the shipped registry without replacing built-ins.
  `resolve_step_secrets` maps each step ref through the pipeline's own
  `SecretSpec`: the spec ref name stays the step env variable, the kubernetes
  locator is `<secret-name>/<data-key>`, a bare ref fails loudly, and a missing
  key fails the step.
- `ApiClient` (workers) and `RunApiStore` (api_client) give the worker,
  retention, and viz a token-aware API surface; `clear_steps` resets a retry's
  target and later steps through the API because the worker holds no store.
- `EngineStepRunner` persists `LoopState`, resolves docs against the clone, and
  builds a per-step LLM profile; the worker streams pod output into the run log
  file and records `commit_sha` after a push.
- `retention.py` deletes expired runs in one idempotent pass: the run directory
  through the run-data mount first, then the store row through the API. The
  deployed CronJob requires `FABRIEK_API_TOKEN` and fails fast without it.

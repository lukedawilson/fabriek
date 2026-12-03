# Unit 6 code: control plane

Files: `src/fabriek/cluster/run_store.py`, `api.py`, `workers.py`,
`secret_provider.py`, `retention.py`, tests `test_run_store.py`,
`test_submission_api.py`, `test_workers.py`, `test_cluster_secret_provider.py`.

- `RunStore` owns SQLite: runs double as the queue, state transitions are
  append-only events, step results are per attempt, and the API is the only
  writer in the deployed shape.
- Leasing: claim writes worker id and heartbeat; heartbeat every 10s, lease
  expires after 30s, and a new worker re-adopts and resumes from the last
  PASSED step.
- `serve_api` is a stdlib ThreadingHTTPServer with submit, claim, heartbeat,
  state, step, branch, cancel, and delete routes; an autoscale hook receives
  pending depth.
- Every route except `/health` requires a bearer token. The token map merges
  `FABRIEK_API_TOKENS` (viewers) and `FABRIEK_SYSTEM_TOKENS` (workers and
  retention), is compared in constant time, and yields the tenant, owner, role,
  and scope that authorize the route. Viewers see only their tenant and owner;
  workers and retention are tenant-scoped unless `scope: all`.
- `Worker` drives CLONING, PROVISIONING, READY, RUNNING, SYNC_BACK, COMMIT,
  COMPLETED and fails loud on a failed step. Steps execute through the
  `Sandbox` interface, so the cluster backend is a drop-in.
- `KubernetesSecretProvider` implements the SecretSpec `resolve` contract;
  `register_provider` extends the shipped provider registry without
  replacing built-ins.
- `retention.py` deletes expired runs in one idempotent pass.

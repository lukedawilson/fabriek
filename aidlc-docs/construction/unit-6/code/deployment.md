# Unit 6 code: deployment and CLI

Files: `src/fabriek/cluster/deploy.py`, `test_auth.py`, `cli.py`,
`submit.py`, `manifests/*.yaml`, `src/fabriek/engine/fanout.py`, tests
`test_cli_cluster.py`, `test_fanout_cluster.py`, `test_cluster_storage.py`.

- `fabriek cluster apply --engine-image <ref>` loads and validates the
  bundled manifests, then creates each document; on 409 it fetches the existing
  object and replaces it carrying its `resourceVersion`, so re-applying is
  safe. A Service keeps its assigned `clusterIP`; a PVC is create-only and a
  requested size change fails loud with the delete instruction. The manifests
  carry an engine-image placeholder because the control-plane image is built
  and imported at deploy time (ACR digest, or a local tag loaded into kind);
  the flag is required and its value is the one image allowed to be un-pinned.
  Validation rejects Ingress, LoadBalancer/NodePort Services, tag-only images
  elsewhere, and sandbox namespaces without PSA restricted.
- `--run-data-access-mode` overrides the run-data PVC access mode: kind applies
  `ReadWriteOnce` on its single node, production renders `ReadWriteMany`.
- `fabriek cluster test-auth` creates a namespace, service account,
  namespaced Role/RoleBinding, requests a TokenRequest token, and prints a
  single-line base64 kubeconfig for `FABRIEK_KUBECONFIG_B64`.
- `fabriek cluster viz` serves the central views over a run store locally; the
  deployed viz reads through the submission API (`api_client`) with the
  read-only run-data mount.
- The orchestrator gains `--cluster`: with tenant, owner, and API URL it
  submits one run per collected entry to the submission API and creates no
  local worktrees. Local fanout is unchanged.
- Manifests cover `fabriek-system`: the API with the store PVC (API only), the
  workers, viz, and retention CronJob sharing the run-data PVC, the split
  ServiceAccounts and RBAC, and the `fabriek-secrets-read` Role. The per-run
  template carries the PSA label, workspace PVC, and deny-all plus dual-DNS
  NetworkPolicy.
- The submission payload carries `git_sha`, the git author identity, and the
  git/GitHub/Teams secret refs inside `overrides`. `build_submissions` fails
  loud when a required ref or the author is absent; the CLI supplies
  `--git-author-name/--git-author-email` (or `FABRIEK_GIT_AUTHOR_*`).
- `pyproject.toml` gains the optional `[cloud]` extra pinning
  `kubernetes==36.0.3`.


- `Dockerfile.engine` pins the Python base by multi-arch index digest and runs
  as uid/gid 1000: the image creates `fabriek` with `HOME=/home/fabriek`,
  chowns `/src` and `/workspace`, and ends with `USER 1000`. `.dockerignore`
  excludes every `.env*` form so a local env file never bakes into a layer.
  The `engine-image` CI job builds the image and smoke-imports the control
  plane.
- Before the first non-root apply, the operator scales the four control-plane
  workloads to zero, deletes the root-owned `runs.sqlite` (and its `-wal`/`-shm`
  siblings) from the run-store PVC, and deletes the root-owned `cluster/`
  directory from the run-data PVC, then applies the manifests. All four
  manifests set pod-level `securityContext.fsGroup: 1000` so the uid-1000
  process can write both volumes.
- The submission API Deployment uses `strategy: Recreate` (SQLite has one
  writer). `ApiClient._request` retries bounded transport failures: a
  never-sent failure (`ConnectionRefusedError`/`gaierror`) retries any method
  with about 20s of doubling backoff, while a reset retries only reads.
  Mutating callers reconcile by re-reading the run or step, so a retry never
  duplicates a run or a step row.
- `--cluster --dry-run` builds the same submissions a real dispatch would and
  prints one line per entry without any HTTP. `repo_url` (https only),
  `git_ref`, and `overrides["git_sha"]` are validated at submission and again
  before git; `git checkout` uses `--detach --end-of-options`.
- The test-auth identity (`fabriek-test-auth*`) is distinct from the sandbox
  identity; its Role is the test-only superset. `manage_namespace: false`
  reuses an operator-prepared namespace without reading, creating, or deleting
  it.

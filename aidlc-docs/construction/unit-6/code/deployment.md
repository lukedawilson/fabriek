# Unit 6 code: deployment and CLI

Files: `src/fabriek/cluster/deploy.py`, `test_auth.py`, `cli.py`,
`submit.py`, `manifests/*.yaml`, tests `test_cli_cluster.py`,
`test_fanout_cluster.py`.

- `fabriek cluster apply --engine-image <ref>` loads and validates the
  bundled manifests, then applies them with the official client. The
  manifests carry an engine-image placeholder because the control-plane
  image is built and imported at deploy time (ACR digest, or a local tag
  loaded into kind); the flag is required and its value is the one image
  allowed to be un-pinned. Validation rejects Ingress,
  LoadBalancer/NodePort Services, tag-only images elsewhere, and sandbox
  namespaces without PSA restricted.
- `fabriek cluster test-auth` creates a namespace, service account,
  namespaced Role/RoleBinding, requests a TokenRequest token, and prints a
  single-line base64 kubeconfig for `FABRIEK_KUBECONFIG_B64`.
- `fabriek cluster viz` serves the central views over a run store.
- The orchestrator gains `--cluster`: with tenant, owner, and API URL it
  submits one run per collected entry to the submission API and creates no
  local worktrees. Local fanout is unchanged.
- Manifests cover `fabriek-system` (API, run-store PVC, workers, viz,
  retention CronJob, control-plane RBAC); the per-run template carries the
  PSA label, workspace PVC, and deny-all plus dual-DNS NetworkPolicy.
- `pyproject.toml` gains the optional `[cloud]` extra pinning
  `kubernetes==36.0.3`.

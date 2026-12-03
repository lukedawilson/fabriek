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

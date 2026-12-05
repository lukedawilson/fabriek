# Unit 6 code: K8s backend

Files: `src/fabriek/cluster/k8s_backend.py`, `tests/test_k8s_backend.py`.

- The `Sandbox` interface gained default `run_step`, `stream_logs`, and
  `destroy` methods (`src/fabriek/engine/isolation.py`). The local backend
  keeps its exact semantics; `run_step` delegates to `run`.
- `K8sBackend` loads the kubeconfig from `FABRIEK_KUBECONFIG_B64`
  (`load_kube_config_from_dict`) or an explicit dict, and imports the
  official client lazily behind the `[cloud]` extra.
- Pure renderers make the security rules testable offline: digest-pinned
  images only, `runAsNonRoot`/`runAsUser` 1000, RuntimeDefault seccomp,
  `allowPrivilegeEscalation: false`, drop ALL, no privileged or hostPath.
- Namespaces carry `pod-security.kubernetes.io/enforce=restricted`.
- The NetworkPolicy is deny-all with DNS UDP and TCP 53 to kube-dns,
  optional podSelector internal rules, and ipBlock CIDRs.
- The workspace PVC size is the cap; the backend never relies on emptyDir
  or ephemeral-storage limits.
- Audit JSONL events are tagged with pod identity.
- The k8s-marked tests run only when `FABRIEK_KUBECONFIG_B64` is set and the
  client is installed; they provision a real namespace, PVC, and step pod.

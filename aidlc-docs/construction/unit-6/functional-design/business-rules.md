# Unit-6 Functional Design - Business Rules

Each rule names the probe or requirement fact it rests on.

## Run state transitions

- SUBMITTED -> CLONING -> PROVISIONING -> READY -> RUNNING -> (SYNC-BACK -> COMMIT)
  -> COMPLETED | FAILED | CANCELLED. CLONING, PROVISIONING, RUNNING, and SYNC-BACK
  may each end in FAILED.
- A run is CANCELLED only by an explicit cancel request (client or retention).
- The run store is append-only for step results; a state transition never rewrites
  a previous state.

## Leasing (worker adoption, NFR-6.4)

- A worker claims a run by writing a lease (worker id + heartbeat timestamp) when
  the run is READY/RUNNING and its lease is expired or absent.
- Heartbeat interval: 10s; lease expiry: 30s. If a worker dies, the lease expires
  and another worker re-adopts within at most 30s.
- Re-adoption resumes from the last completed step recorded in the run store; an
  in-flight step pod's results are discarded and the step re-runs.

## Namespace and RBAC rules (probe 4: V8-V11)

- The control plane is the only cluster-scoped actor. Its ServiceAccount provisions
  sandbox namespaces and, at creation time, writes a namespaced Role and
  RoleBinding into each sandbox namespace granting the worker ServiceAccount
  create/get/list/watch/delete on pods, jobs, persistentvolumeclaims, configmaps,
  secrets, and get on pods/log.
- The worker ServiceAccount holds NO cluster-scoped grants (the ClusterRole variant
  was probe-confirmed to reach every namespace and kube-system secrets, so the
  design uses the namespaced variant only).
- Every sandbox namespace created by the control plane MUST carry the label
  pod-security.kubernetes.io/enforce=restricted (probe 4 spike: on default AKS,
  RBAC alone does not stop a namespace-empowered SA from running a privileged pod).
- The K8sBackend MUST set on every step pod: runAsNonRoot=true, runAsUser=1000,
  seccompProfile RuntimeDefault, allowPrivilegeEscalation=false, capabilities drop
  ALL. The K8sBackend never emits privileged or hostPath volumes.

## Egress allowlist rules (probe 1: V1-V4)

- Every sandbox namespace gets a deny-all NetworkPolicy (podSelector matching the
  run's pods, policyTypes Ingress+Egress, no rules).
- DNS egress MUST allow UDP 53 AND TCP 53 to the kube-system pods labeled
  k8s-app=kube-dns. Probe 1: omitting either blocks resolution entirely.
- The pipeline's egress policy (engine/egress_policy.py) renders into ipBlock CIDR
  egress rules; pod-to-pod step communication, where the pipeline allows it, renders
  into podSelector rules.
- The allowlist model is: deny all, allow DNS to kube-dns, allow podSelector
  internal, allow ipBlock CIDRs from the egress policy. No proxy container exists
  in cluster mode.

## Workspace storage rules (probe 3: V5-V7; FD-4)

- The run workspace lives on a per-run PVC whose size comes from the pipeline
  config with a default of ~50Gi, overridable per pipeline (FD-4).
- The PVC's provisioned size IS the workspace cap. The K8sBackend never relies on
  emptyDir sizeLimit or pod ephemeral-storage limits for enforcement: probe 3
  showed both are not reliably enforced on this AKS cluster.
- The venv from the provision phase lives on the same PVC; step pods mount it
  read-write with fsGroup so files are writable by uid 1000.

## Image rules (probe 2: V13-V14; NFR-6.5)

- Step pods reference the same digest-pinned GHCR images as local mode. Digest
  references are mandatory (tag-only references are rejected by the K8sBackend).
- The cluster pulls via attach-acr or equivalent registry identity; no
  imagePullSecret in step pod specs (probe 2 confirmed digest pulls work without
  one after az aks update --attach-acr).
- ACR import preserves digests byte-identically (V13), so a mirrored registry can
  serve the exact same references.

## Tenant scoping rules

- Every run request must carry a tenant id (the control plane rejects requests
  without one). Owner id is opaque, set at submission (CLI --owner or API field),
  stored on the run, and used by every viz read (FD-6).
- Secrets: run requests name secret refs, never values (FR-6.10). The cluster-mode
  provider resolves refs at worker runtime via the SecretSpec seam.

## Retention rules

- Retention policy from the pipeline config maps to a control-plane cron job; a run
  whose retention window has passed is deleted (namespace, PVC, store rows, logs)
  in one pass. Retention never deletes the consumer repo or its git history.

## Stepping-stone rules (FR-6.8)

- When the local CLI drives the remote cluster, it acts under the same RBAC rules
  as a worker: a kubeconfig-scoped identity with namespaced grants in the sandbox
  namespace only. The CLI never uses cluster-admin credentials to run a pipeline.

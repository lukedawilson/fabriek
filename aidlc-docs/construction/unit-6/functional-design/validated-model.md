# Validated model: AKS external surfaces (unit 6)

> **Status: AKS PROOF OF CONCEPT - COMPLETE AND SUCCESSFUL (2026-12-05).**
> This unit is not a production release. The implementation lives on the
> `loop/fanout/unit-6` branch (PR #3) and will not be deployed or merged.
> See `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md` for the closeout.

EXTSRF-04 record. Every fact below was established by a probe against the live
fabriek-probe AKS cluster (free tier, eastus, Kubernetes v1.36, Azure Network
Policy Manager) or against GHCR/ACR directly. Facts marked unverified are
listed separately and may not drive architecture.

## Validated facts

| # | Fact | Established by (probe) | Date |
| --- | --- | --- | --- |
| V1 | Deny-all ingress+egress NetworkPolicy blocks pod-to-pod traffic and DNS (nslookup: no servers could be reached). | Probe 1, ns probe-np, deny-all NP | 2026-11-30 |
| V2 | Allowlist egress works: podSelector kube-dns UDP+TCP 53 restores DNS; podSelector TCP 8080 restores pod-to-pod; ipBlock CIDR TCP 443 restores internet egress. | Probe 1, allowlist NP allow-dns-echo-cidr | 2026-11-30 |
| V3 | DNS egress requires explicit UDP and TCP 53 to kube-dns pods (kube-system, k8s-app=kube-dns); DNS service IP observed 10.0.0.10. | Probe 1 | 2026-11-30 |
| V4 | NetworkPolicy propagation took about 3s after apply. | Probe 1 | 2026-11-30 |
| V5 | D2s_v4 node with 60Gi OS disk: allocatable ephemeral-storage ~51Gi; no separate ephemeral disk (emptyDir backed by the root disk). | Probe 3 | 2026-11-30 |
| V6 | emptyDir sizeLimit is NOT enforced (50Mi written into a 1Mi limit succeeded, no eviction). | Probe 3 | 2026-11-30 |
| V7 | Pod-level ephemeral-storage limits NOT enforced within the observation window (pod at 5x its 10Mi limit for ~35s, Succeeded, no eviction). | Probe 3 | 2026-11-30 |
| V8 | Namespaced Role: create pods/jobs/pvcs/configmaps/secrets and get pods/log inside the namespace only; other namespaces and cluster scope denied. | Probe 4, auth can-i matrix | 2026-11-30 |
| V9 | ClusterRole grants are cluster-wide (kube-system secrets readable); no RBAC escalation (namespaces/clusterroles/rolebindings denied). | Probe 4 | 2026-11-30 |
| V10 | Default AKS namespaces carry NO pod-security.kubernetes.io/enforce label: an SA with pod-create rights ran a privileged pod with a hostPath mount. RBAC alone is not a host boundary. | Probe 4, spiked finding | 2026-11-30 |
| V11 | Projected in-pod SA token authenticates to kubernetes.default.svc and honors the same RBAC (own-namespace pods 200, kube-system pods 403, create namespace 403). | Probe 4, in-pod curl | 2026-11-30 |
| V12 | Pod startup wall time (create, attach, delete): cached small image 3.6s; uncached small 4.0s; uncached ~150MB image 7.1s. | Probe 5 | 2026-11-30 |
| V13 | az acr import preserves digests: ACR dev:latest resolves to the identical OCI index digest sha256:a988c2f4... as GHCR (byte parity). | Probe 2 | 2026-11-30 |
| V14 | After az aks update --attach-acr, a pod referencing the imported image BY DIGEST pulled and ran with NO imagePullSecret. Pull of dev took 8.5s (kubelet-reported image size 146,058,068 bytes). | Probe 2 | 2026-11-30 |
| V15 | The dev image runs as root by default (id: uid=0 gid=0, HOME=/root). | Probe 2, id probe | 2026-11-30 |
| V16 | Pod Security Admission restricted + pod-level runAsNonRoot/runAsUser 1000 still lets the dev image container start (id confirmed uid=1000). Whether the actual engine tooling works as non-root is unverified (see unverified list). | Probe 2, PSA test | 2026-11-30 |

## Probe 2 (ACR mirroring digest parity) - COMPLETE 2026-11-30

GHCR source: ghcr.io/lukedawilson/fabriek/dev:latest, index digest
sha256:a988c2f49633ebf99ea9657d2fe61ac9ba2e2a8f7e741f440ab11dc2d43e93b5.
az acr import into fabriekprobeacr (Basic) completed; digest comparison shows
byte-identical digests (V13). az aks update --attach-acr granted the cluster
kubelet pull rights; a digest-referenced pod pulled and ran without an
imagePullSecret (V14). Side findings: dev image default root user (V15); PSA
restricted + runAsUser override starts the container (V16). az CLI 2.93.0
syntax: az acr manifest show --repository does not exist; use az acr manifest
list-metadata (preview) and parse with python3 (JMESPath contains() fails on
null tags).

## Unverified (explicitly not design drivers)

- Employer-tenant configuration: Azure Policy enforcement, custom RBAC, Entra
  and SSO wiring, tenant SKU allowlists. The personal subscription allowed only
  v4-v7 VM families in eastus, which is tenant-specific and not a platform fact.
- Eviction may still fire under longer windows or node pressure; V6/V7 mean the
  design cannot rely on kubelet ephemeral enforcement either way.
- Pull time for GB-scale images is extrapolated from V12 (about 150MB in about
  3s of pull time); the dotnet and browser image pull times are unmeasured.
- The dev image is root by default; running the real engine tooling (pip/uv,
  git, node, dotnet) as uid 1000 with HOME=/root owned by root is unverified
  (V16 only proves the container starts). The K8sBackend must either ship a
  non-root image, override HOME/working dirs onto volume-mounted paths with
  fsGroup, or the design must re-probe this before relying on it.

## Probe 2 follow-up (local Docker, 2026-11-30)

- V17: `docker run --rm -u 1000:1000 --entrypoint /bin/sh ghcr.io/lukedawilson/fabriek/dev:latest`
  succeeds: container runs as uid=1000 gid=1000, HOME=/, whoami cannot resolve the uid name
  (no passwd entry), `fabriek` CLI is NOT installed in the image (expected: the dev image is the
  sandbox for consumer pipeline steps, not a fabriek install), python3 present at
  /usr/local/bin/python3 and executable. Digest confirmed sha256:a988c2f4... (same index digest).
- Design consequence: the engine NEVER runs inside a step pod, so "engine tooling as non-root"
  is a non-question; the real unverified item is CONSUMER step tooling as non-root, which is
  first-slice code-generation verification, not a fabriek-side blocker. The K8sBackend sets
  runAsNonRoot + runAsUser 1000 + fsGroup on the PVC mount; HOME override is available if a
  step tool needs it.

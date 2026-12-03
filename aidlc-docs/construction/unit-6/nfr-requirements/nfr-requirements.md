# Unit 6 NFR Requirements (Non-Functional Requirements)

> **Status: AKS PROOF OF CONCEPT - COMPLETE AND SUCCESSFUL (2026-12-05).**
> This unit is not a production release. The implementation lives on the
> `loop/fanout/unit-6` branch (PR #3) and will not be deployed or merged.
> See `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md` for the closeout.

Stage: CONSTRUCTION - NFR Requirements. Date: 2026-11-30. Source: unit-6-requirements.md NFR-6.1..NFR-6.7, unit-6 Functional Design artifacts, EXTSRF probes V1-V17 (validated-model.md), NFR plan (unit-6-nfr-requirements-plan.md, NFR-Q1..Q7 all answered).

## Baseline (carried from Requirements Analysis)

- **NFR-6.1 Format and CLI compatibility**: pipeline.yaml format unchanged; CLI gains additive subcommands. Local Docker path must keep working behind the same Sandbox interface.
- **NFR-6.2 Authentication**: a bearer token is required on every cluster API and viz route except `/health`; the token derives tenant, owner, role, and scope. A default-deny ingress NetworkPolicy isolates the control plane; access is port-forward only.
- **NFR-6.3 Concurrency**: no quantified ceiling; per-run isolation is the scaling model (horizontal by namespace).
- **NFR-6.4 Worker failure**: re-adopt-and-resume; leases with 10s heartbeat / 30s expiry; append-only run state transitions.
- **NFR-6.5 Image supply chain**: same GHCR digest-pinned images; ACR mirror with verified digest parity (probes V13-V14); tag-only references rejected.
- **NFR-6.6 External surface validation**: EXTSRF probes completed before FD approval; probe facts drive the K8sBackend design.
- **NFR-6.7 Evidence-first infrastructure**: Infrastructure Design must be evidence-based (probe-validated platform facts).

## Security

- Every sandbox namespace is labeled `pod-security.kubernetes.io/enforce=restricted` by the control plane at creation (probe 4 spike: a namespace-empowered SA could run privileged pods without it). The K8sBackend never sets privileged/hostPath contexts.
- Step pods run with runAsNonRoot, runAsUser 1000, seccompProfile RuntimeDefault, allowPrivilegeEscalation false, capabilities drop ALL (probe V16: the dev image starts as uid 1000 under these).
- Worker ServiceAccounts hold namespaced grants only, written by the control plane into each sandbox namespace; no cluster-scoped grants for workers (probe 4 matrix).
- Egress: deny-all NetworkPolicy per sandbox namespace; allowlist = DNS (UDP AND TCP 53 to kube-dns) + egress-policy ipBlock CIDRs + podSelector for pod-to-pod (probe 1). No proxy container in cluster mode.
- Cluster-mode secrets: Kubernetes secrets first slice, resolved behind the SecretSpec seam; run requests name secret refs, never values (FR-6.10, NFR-Q3).

## Performance

- Pod startup with cached digest-pinned images: ~3.6-4s observed; uncached 150MB image ~7s (probe 5). GB-scale pulls unmeasured; expect tens of seconds for a first digest on a node.
- End-to-end run latency is dominated by LLM calls (existing behavior), not pod scheduling.
- First kr8s-style version-check overhead is avoided by the selected client's paired version line.

## Availability

- First slice: single cluster (internal), free-tier AKS, no SLA; cluster is parked (az aks stop) between sessions.
- Run store is single-writer (the API owns SQLite; workers act through the API), which removes store concurrency failure modes (NFR-Q4).

## Scalability

- HPA on workers; per-run sandbox namespaces give horizontal isolation.
- PVC-per-run (default ~50Gi, overridable per pipeline, FD-4); the PVC's provisioned size is the real storage cap because ephemeral limits are not reliably enforced (probe 3).

## Reliability

- Worker re-adopt-and-resume on crash (NFR-6.4); append-only state machine (business-rules.md).
- Audit JSONL events tagged with pod identity; retention is a control-plane cron job that removes namespace + PVC + store rows + logs in one pass.

## Maintainability

- K8sBackend is the single seam behind the Sandbox interface; swapping the k8s client library later is a one-module change.
- Kubernetes client pinned exactly (==36.0.3) with a version-guard test modeled on the SDK compat-shim registry (tests/test_sdk_compat.py precedent).
- Cloud-only dependencies live in an optional [cloud] extra (NFR-Q7).

## Usability

- Central viz: landing page (viewer-scoped run list), per-run live view, reporting aggregated per repo with time-window filter (FD-5, frontend-components.md).
- Exposure is internal-only first slice: kubectl port-forward / SSH tunnel (NFR-Q5).

## Compliance

- None mandated for the first slice. Licensing: AGPL-3.0 + commercial dual licensing from unit 6 construction (FR-6.11).

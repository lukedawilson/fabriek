# Unit 6 Infrastructure Design Plan

> **Status: AKS PROOF OF CONCEPT - COMPLETE AND SUCCESSFUL (2026-12-05).**
> This unit is not a production release. The implementation lives on the
> `loop/fanout/unit-6` branch (PR #3) and will not be deployed or merged.
> See `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md` for the closeout.

Plan for the Infrastructure Design stage of unit 6 (cloud-native control plane), per the execution plan (stage EXECUTE; NFR Design SKIPPED per global precedent).

## Steps

- [x] Analyze FD + NFR artifacts for logical components needing infrastructure
- [x] EVI-01 evidence survey (recorded below)
- [x] EVI-02 spike plan (none required, recorded below)
- [x] EVI-03 Coolify model check (N/A, recorded below)
- [ ] INFRA-Q1..Q7 questions answered
- [ ] Generate infrastructure-design.md
- [ ] Generate deployment-architecture.md
- [ ] Update shared-infrastructure.md (cluster-mode items)
- [ ] ASCII verify + Mermaid verify artifacts
- [ ] Present completion message (gated on Infrastructure Evidence Findings)

## Evidence survey (EVI-01)

Searched locations and what was found:

| Location | Found |
| --- | --- |
| spikes/** | unit-13-charting (charting spike; not infra-relevant) |
| planning-docs/**selection** | persistent-memory-selection.md, unit-13-charting-selection.md (not infra-relevant) |
| aidlc-docs/construction/unit-*/infrastructure-design/ | units 1-5, 10 have designs; unit-5 is the house-format reference (Positioning / Topology mermaid / ID-x table / Failure modes / Category applicability) |
| terraform sources | none in this repository |
| qa/** | none |
| RUNBOOKS.md | none |
| deploy manifests (deploy/, manifests/, k8s/) | none - unit 6 creates them |

Hard evidence already in-repo for this unit (replayable: probe commands + outputs recorded in `aidlc-docs/construction/unit-6/functional-design/probe-runbook.md` and `validated-model.md`):

- V1-V4: AKS Azure NPM NetworkPolicy semantics (deny-all, DNS needs UDP+TCP 53 to kube-dns, podSelector + ipBlock allowlist egress work)
- V5-V7: ephemeral-storage limits not enforced; PVC provisioned size is the real cap
- V8-V11: RBAC shape (namespaced Role grants; ClusterRole grants leak secrets read cluster-wide); PSA not enforced by default; enforce=restricted labeling required; in-pod SA token projection works namespace-scoped
- V12, V14: pod startup latency (cached ~3.6-4s, uncached 150MB ~7s); digest pull from attached ACR without imagePullSecret (8.5s)
- V13: az acr import preserves digests byte-identically
- V15-V17: dev image runs as root by default; PSA-restricted + runAsUser 1000 starts fine; engine never runs in step pods

Residual open items, recorded as assumptions (not design-critical):

- Default AKS storage class name: design uses the cluster default (empty storageClassName); verified at first deploy.
- Employer-cluster specifics (Azure Policy, custom RBAC, Entra wiring): out of scope until employer access exists (FD-1 boundary).

## Spike plan (EVI-02)

None required. Every design-critical question this stage depends on is answered by in-repo probe evidence (V1-V17, cited above). The two residual items are assumptions, not design-critical dependencies.

## Coolify model delta (EVI-03)

N/A - no Coolify terraform in this repository.

## Questions

### INFRA-Q1 - Delivery mechanism (IaC)
[Answer]:
A - Plain YAML manifests in the repo + a small `fabriek cluster apply` CLI path. No new toolchain; terraform can come later if the employer asks.

### INFRA-Q2 - First-slice compute sizing
[Answer]:
B - Larger nodes: personal probe cluster stays D2s_v4 (1 node, dev); employer cluster gets a user node pool of 4 vCPU/16GB-class nodes with the cluster autoscaler enabled (dotnet build headroom, supports the 20-30 concurrent-run target).

### INFRA-Q3 - Git credentials for consumer repos
[Answer]:
A - Per-tenant PAT in a Kubernetes secret; worker uses it for clone and commit over HTTPS.

### INFRA-Q4 - Run store persistence
[Answer]:
A - 5Gi PVC, default storage class, for the API-owned SQLite.

### INFRA-Q5 - ACR on the employer side
[Answer]:
A - az acr import of the digest-pinned GHCR images into an employer-subscription ACR (digest parity proven, probe V13).

### INFRA-Q6 - GHCR -> ACR import timing
[Answer]:
A - Manual az acr import per release, documented as a deploy-runbook step.

### INFRA-Q7 - Worker scaling
[Answer]:
Autoscale needed: target 20-30 concurrent loops. Design decision: API-driven worker autoscaling on queue depth (the API owns the queue and patches the worker Deployment replicas; cap 30; no external metrics stack, no KEDA), plus the cluster autoscaler on the employer user node pool. Supersedes the earlier 4-loop feasibility ceiling.

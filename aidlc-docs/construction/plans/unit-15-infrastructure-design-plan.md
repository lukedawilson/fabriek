# Unit 15 Infrastructure Design Plan - Kubernetes/AKS External Backend Plugin

**Stage**: CONSTRUCTION / Infrastructure Design

**Status**: APPROVED (2026-12-07T21:47:11Z). User: "approve". EVI-01 survey, Q-INFRA1 to Q-INFRA3 answered A, EVI-02 spike resolved, EVI-03 N/A, infrastructure evidence findings checked.

**Inputs**

- Requirements: `aidlc-docs/inception/requirements/unit-15-requirements.md`
- Application Design: `aidlc-docs/inception/application-design/`
- Functional Design: `aidlc-docs/construction/unit-15/functional-design/`
- NFR Requirements: `aidlc-docs/construction/unit-15/nfr-requirements/`
- Reuse Analysis: `aidlc-docs/construction/unit-15/reuse-analysis.md`
- Execution plan: `aidlc-docs/inception/plans/execution-plan.md`

## Scope

Unit 15 is a private, client-owned Kubernetes/AKS backend plugin distributed
separately from Fabriek. The local operator process owns orchestration, the
run store, fanout, and the view. The plugin owns Kubernetes credentials,
namespace-scoped resources, a per-run ReadWriteOnce PVC, one Job per prepared
execute, logs, egress resources, cancellation, and cleanup.

This plan covers the infrastructure choices that the plugin must make. It does
not add Kubernetes code to Fabriek core and it does not copy the unit-6 proof
of concept.

## Infrastructure Design Checklist

- [x] EVI-01 evidence survey recorded
- [x] Q-INFRA1 answered: kind NetworkPolicy evidence
- [x] Q-INFRA2 answered: supported cluster matrix
- [x] Q-INFRA3 answered: resource defaults and image supply
- [x] EVI-02 spike resolved, if required
- [x] `infrastructure-design.md` generated
- [x] `deployment-architecture.md` generated
- [x] EVI-03 Coolify model delta recorded
- [x] Infrastructure Evidence Findings checked
- [x] Infrastructure Design approval gate presented

## Evidence survey (EVI-01)

Searched `spikes/**`, `planning-docs/**selection**`, prior infrastructure
designs, repository infrastructure sources, `qa/**`, and `RUNBOOKS.md`.

### Found

- `aidlc-docs/construction/unit-6/functional-design/validated-model.md`:
  V1-V4 record live AKS NetworkPolicy behavior (deny-all blocks pod and DNS
  traffic; DNS allow requires UDP and TCP 53 to kube-dns; podSelector and
  ipBlock allow rules work; propagation about 3 seconds). V8-V11 record
  namespace-scoped Role permissions, cluster-scoped Role leakage, the default
  namespace PSA gap, and in-pod token RBAC. V12 records pod startup latency.
  These are replayable probe facts from `fabriek-probe` v1.36.5.
- `aidlc-docs/construction/unit-6/functional-design/probe-runbook.md`:
  probe commands and namespaces for the V1-V17 facts.
- `aidlc-docs/construction/unit-6/nfr-requirements/k8s-client-test-results.md`:
  `kubernetes==36.0.3` loads an az exec-auth kubeconfig, lists pods, watches a
  pod to Running, and reads logs against AKS 1.36.5.
- `aidlc-docs/construction/unit-6/dev-cluster-prep-runbook.md`: kind
  `v1.36.4` cluster configuration and AKS test-auth kubeconfig preparation.
- `aidlc-docs/construction/unit-6/infrastructure-design/infrastructure-design.md`
  and `deployment-architecture.md`: prior AKS design and provenance lines.
  These describe per-run sandbox namespaces for the PoC; unit 15 uses one
  operator-provided namespace, so the namespace model is superseded.
- `aidlc-docs/construction/shared-infrastructure.md`: shared AKS background;
  it describes the unit-6 control plane, which unit 15 does not deploy.
- `spikes/`: no Kubernetes NetworkPolicy or AKS probe artifact. The existing
  spikes cover CI security tooling, persistent memory, and charting.

### Not found

- No `infra/` or `terraform/` directory, no Coolify terraform, no `qa/`
  directory, and no `RUNBOOKS.md`.
- No repository evidence that the default kind CNI enforces NetworkPolicy.
  The unit-6 kind runbook uses kind's default networking and only proves API
  reachability, not policy enforcement.

### Open questions

- Which kind network environment proves the unit-15 NetworkPolicy boundary?
- Which cluster versions and CNIs are first-class beyond the AKS 1.36 probe?
- Are the plugin resource defaults and image-supply rules settled, or must
  every value be operator-supplied?

## Spike plan (EVI-02)

### S-15-01. kind NetworkPolicy enforcement

**Question**: Does the kind environment used for unit-15 integration tests
enforce deny-all and selected-allow NetworkPolicy rules?

**Why it matters**: FD E2 requires kind integration with a NetworkPolicy-
capable CNI. Without an enforcement probe, an integration test can pass while
the policy is ignored.

**Probe shape**: create a throwaway kind cluster, install the selected CNI,
create two pods and a deny-all policy, prove traffic and DNS fail, add a
selected allow rule, prove only that path succeeds, record commands and output,
then delete the cluster.

**Status**: COMPLETE. Evidence is recorded in
`aidlc-docs/construction/unit-15/infrastructure-design/spike-s-15-01.md`.
kind with Calico enforced default-deny ingress and egress, selected
podSelector allows, DNS to kube-dns over UDP and TCP 53, and denied
off-profile egress. The probe used kind node v1.35.0 because a v1.36.0 image
was not available; AKS 1.36 remains the production target.

## Coolify model delta (EVI-03)

N/A - no Coolify terraform in this repository. `infra/`, `terraform/`, and
`infra/coolify/coolify-model.json` are absent.

## Context Questions

### Q-INFRA1. Which kind network environment proves the egress boundary?

The repository has kind `v0.33.0` and a unit-6 kind runbook that uses the
default kind networking. It has no evidence that the default kind CNI enforces
NetworkPolicy, while FD E2 requires a NetworkPolicy-capable CNI.

A) Use kind with Calico, add a spike under `spikes/` that creates a throwaway
cluster and proves deny-all plus selected allow before generating the design
artifacts, then transfer the result verbatim into the design. (Recommended)

B) Use kind only for Jobs, PVCs, logs, and cancellation, and move
NetworkPolicy enforcement evidence entirely to the real AKS smoke. Amend the
Functional Design E2 wording accordingly.

C) Skip kind NetworkPolicy tests and rely on manifest review alone.

D) Other (please describe after `[Answer]:` tag below)

[Answer]: A. The operator supplies digest-pinned step, transfer, and proxy
images. The plugin provides overridable defaults: step Job 500m CPU and 1Gi
memory; transfer pod 100m CPU and 128Mi memory; proxy 100m CPU and 128Mi
memory. Limits remain operator-configurable. No ACR-specific code or image
mirroring is added to the plugin. A. Use kind with Calico, add a spike under `spikes/` that creates a
throwaway cluster and proves deny-all plus selected allow before generating
the design artifacts, then transfer the result verbatim into the design.

### Q-INFRA2. Which cluster environments are first-class?

A) AKS 1.36 or newer with Azure Network Policy Manager as the first production
target, plus kind 1.36 for integration tests. The plugin uses one
operator-provided namespace and namespaced RBAC; no cluster-scoped resources.
(Recommended)

B) Any Kubernetes 1.30 or newer with any CNI; AKS is one example and the
plugin must not assume Azure Network Policy Manager.

C) AKS only; kind is not a supported test target.

D) Other (please describe after `[Answer]:` tag below)

[Answer]: A. AKS 1.36 or newer with Azure Network Policy Manager is the first
production target, with kind 1.36 for integration tests. The plugin uses one
operator-provided namespace and namespaced RBAC, and creates no cluster-scoped
resources.

### Q-INFRA3. What resource defaults and image-supply rules apply?

A) The operator supplies digest-pinned step, transfer, and proxy images. The
plugin provides overridable defaults: step Job 500m CPU and 1Gi memory;
transfer pod 100m CPU and 128Mi memory; proxy 100m CPU and 128Mi memory.
Limits remain operator-configurable. No ACR-specific code or image mirroring
is added to the plugin. (Recommended)

B) The plugin chooses and pulls fixed images and fixed resource sizes; the
operator cannot override them.

C) Require every image and resource value explicitly; provide no defaults.

D) Other (please describe after `[Answer]:` tag below)

[Answer]:


## Infrastructure Evidence Findings

- EVI-01 survey complete.
- EVI-02 S-15-01 complete: kind with Calico enforces the NetworkPolicy
  semantics required by FD E2. The design must record the kind 1.35.0 node
  deviation and re-run when a kind 1.36 image is available.
- EVI-03 Coolify model delta: N/A, no Coolify terraform in this repository.
- No infrastructure evidence contradicts the approved requirements or
  functional design.


## Generated artifacts

- `aidlc-docs/construction/unit-15/infrastructure-design/infrastructure-design.md`
- `aidlc-docs/construction/unit-15/infrastructure-design/deployment-architecture.md`
- `aidlc-docs/construction/unit-15/infrastructure-design/spike-s-15-01.md`

No `shared-infrastructure.md` entry is created: unit 15 deploys no shared
control plane or shared service. The AKS cluster, namespace, service account,
storage class, and egress profile prerequisites are operator-provided external
foundations.

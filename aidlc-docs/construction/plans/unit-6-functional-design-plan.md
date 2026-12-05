# Unit-6 Functional Design Plan (cloud-native direction)

> **Status: AKS PROOF OF CONCEPT - COMPLETE AND SUCCESSFUL (2026-12-05).**
> This unit is not a production release. The implementation lives on the
> `loop/fanout/unit-6` branch (PR #3) and will not be deployed or merged.
> See `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md` for the closeout.

Unit definition: aidlc-docs/unit-6-intent-cloud-deployment.md retargeted by
planning-docs/068 (three-mode direction); requirements aidlc-docs/inception/requirements/unit-6-requirements.md
(FR-6.1..FR-6.11, NFR-6.1..NFR-6.7), approved 2026-11-30.

## Steps

- [x] EXTSRF probes (NFR-6.6; mandatory BEFORE FD approval; External Surfaces
  Validation extension, all rules blocking; all five completed 2026-11-30 on
  the personal free-tier AKS cluster fabriek-probe, evidence in
  aidlc-docs/construction/unit-6/functional-design/validated-model.md V1-V16):
  - [x] AKS NetworkPolicy semantics and DNS egress (EXTSRF-01/02/04)
  - [x] ACR mirroring with digest parity (EXTSRF-01/02/04)
  - [x] Pod ephemeral storage behaviour (EXTSRF-01/02/04)
  - [x] RBAC shape (ServiceAccount/Role/RoleBinding scoping) (EXTSRF-01/02/04)
  - [x] Pod startup latency (EXTSRF-01/02/04)
  - [x] Probe environment: where do probes run? (FD-1)
- [ ] FD questions (inline, answers written back to [Answer]: tags below):
  - [x] FD-1 probe environment
  - [x] FD-2 trigger model (brainstorm Q4, deferred)
  - [x] FD-3 fanout driver placement + branch landing (FR-6.9 open items)
  - [x] FD-4 workspace volume sizing (multi-GB dotnet/node caches)
  - [x] FD-5 viz reporting tab placement (brainstorm Q11, deferred)
  - [x] FD-6 viewer identity seam shape (NFR-6.2: network isolation only,
        identity seam from day one)
- [ ] Functional design artifacts:
  - [ ] business-logic-model.md (run lifecycle through the control plane;
        K8sBackend execution model; tenancy seam; worker re-adopt; stepping
        stone path)
  - [ ] business-rules.md (run state transitions, namespace/tenant scoping,
        egress allowlist derivation, secret ref rules, sync-back and commit
        rules, retention)
  - [ ] domain-entities.md (Run, Step, Tenant, Worker, RunStore entry,
        SecretRef, Viewer, PodMapping)
  - [ ] frontend-components.md (viz landing page, per-run live view,
        viewer-scoped reporting; frontend is in scope for this unit)
  - [ ] Validated-model table (EXTSRF-04: Fact | Established by (probe) | Date;
        unverified assumptions listed separately)
- [ ] Present completion message with EXTSRF compliance summary; wait for
  approval (Request Changes / Continue to Next Stage)
- [ ] Record approval in audit.md and aidlc-state.md

## Open FD questions (answers recorded here as [Answer]: tags)

### FD-1: Probe environment

Where do the EXTSRF probes run? Probes must hit the real AKS surface (the
deployment target), not a local approximation.

A) Employer dev AKS cluster (az CLI access available) - real AKS surface,
   preferred
B) A fresh AKS cluster provisioned for this project
C) Local Kubernetes (kind/minikube) for Kubernetes-generic probes plus
   AKS-specific probes deferred until AKS access exists (weakens EXTSRF-01)
D) Other

[Answer]: A - Personal subscription AKS, free tier (changed from the employer
dev AKS 2026-11-30; user's words: testing against the employer cluster
requires permissions not yet available). Probes hit the real AKS surface
(EXTSRF-01 satisfied) on a free-tier cluster; the employer dev AKS remains the
eventual first-slice deployment target. Validated-model boundary: probe facts
cover AKS platform semantics (tenant-independent); employer-tenant-specific
configuration (Azure Policy enforcement, custom RBAC, Entra/SSO wiring)
stays unverified until employer access exists.

### FD-2: Trigger model (brainstorm Q4, deferred)

What triggers a run in the first slice? The architecture stays trigger-neutral
via the submission API; this question fixes what the first slice actually wires
up.

A) Submission API call + CLI subcommand only (manual triggers)
B) A: plus git push webhook on the consumer repo
C) A: plus scheduled/cron triggers
D) Other

[Answer]: A - Manual triggers only (submission API call + CLI subcommand).
Webhook/scheduling later; architecture stays trigger-neutral.

### FD-3: Fanout driver placement + branch landing (FR-6.9 open items)

The plan-067 fanout driver submits N runs. In cluster mode, where does the
driver live, and where do the N results land?

A) Driver stays local (CLI); submits N runs to the submission API; each child
   run syncs back as its own branch
B) Driver moves control-plane-resident (submission API fans out internally);
   children land as branches
C) Defer fanout-to-cloud integration out of the first slice (fanout keeps
   working locally only)
D) Other

[Answer]: A - Driver stays in the local CLI; submits N runs to the submission
API; each child run syncs back as its own branch.

### FD-4: Workspace volume sizing

Step pods need workspace volumes sized for multi-GB dotnet/node caches.

A) Fixed default per run (e.g. 50Gi), overridable per pipeline
B) Pipeline-declared size with a default; no hard enforcement beyond pod limits
C) Defer sizing policy; use node ephemeral storage in the first slice
D) Other

[Answer]: A - Default-size PVC per run (e.g. 50Gi), overridable per pipeline.

### FD-5: Viz reporting tab placement (brainstorm Q11, deferred)

A) Per-run view gains a reporting section; the landing page stays a run listing
B) Landing page aggregates viewer-scoped reporting across runs
C) Reporting stays local-only in the first slice
D) Other

[Answer]: Per-repo aggregation. User's words: "Aggregation is per-repo". The
reporting view aggregates across the viewer's (owner's) runs grouped by
consumer repo (project), filterable by time window, with per-run detail
drill-down. The landing page stays the run listing (in-progress and recent,
viewer-scoped) and links into the reporting view. So the aggregate dimension
is the consumer repo, not a global across-tenant view; viewer scoping applies
on top (only the owner's runs contribute).

### FD-6: Viewer identity seam (NFR-6.2: no auth enforcement, seam from day one)

A) Opaque viewer id passed through (e.g. header), single implicit viewer in
   the first slice; every viz read is already scoped through the seam
B) Named static viewer tokens, not verified; scoping through the seam
C) Defer the seam; single-user mode hardcoded, revisited with the auth
   provider decision
D) Other

[Answer]: A - Opaque viewer id (header) through the central viz; single
implicit viewer in the first slice; every read scoped through the seam from
day one.

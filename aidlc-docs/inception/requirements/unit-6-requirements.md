# Unit-6 Requirements (cloud-native direction)

> **Status: AKS PROOF OF CONCEPT - COMPLETE AND SUCCESSFUL (2026-12-05).**
> This unit is not a production release. The implementation lives on the
> `loop/fanout/unit-6` branch (PR #3) and will not be deployed or merged.
> See `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md` for the closeout.

## Intent Analysis Summary

- **User request**: "Brainstorm a change of direction where we make it cloud-native
  instead (e.g. kubernetes, ECS, any similar provider, Azure, whatever)". Preceded by
  "There is an intent to make Fabreik cloud-native. Please summarise what's there".
  Clarified mid-brainstorm: "I'd want both: a local install like now, plus a deployed
  service that customers pay to use, plus maybe an enterprise plan where they host it
  in their own cloud".
- **Request type**: New feature / direction pivot (unit 6 retargeted from simple cloud
  deployment to a cloud-native control plane).
- **Scope estimate**: System-wide. New control plane (submission API, workers, central
  viz, run store), new K8s execution backend behind the existing Sandbox interface,
  tenancy seam, viz extension (landing page + viewer scoping). Touches the engine loop,
  sandbox, secrets, viz, and fanout surfaces.
- **Complexity estimate**: Complex. Multiple new components, multi-tenant seam designed
  up front, external-surface dependencies on Kubernetes/AKS semantics that must be
  probed before design approval (External Surfaces Validation extension active).

The requirements consolidate planning-docs/068-cloud-native-three-mode-direction.md
(the brainstorm, approved 2026-11-30) and the six verification answers in
unit-6-requirement-verification-questions.md.

## Functional Requirements

### Product modes (FR-6.1 - FR-6.3)

- **FR-6.1 Three modes**: The product is one codebase, one pipeline format, one Sandbox
  interface, shipped in three modes:
  - **Local**: Docker backend + per-run egress proxy, exactly as today (unchanged).
  - **Hosted SaaS**: fabriek operators run the cluster mode multi-tenant; paying
    customers submit runs.
  - **Enterprise self-host**: a customer runs the cluster mode single-tenant in their
    own cloud with their own secrets and IdP.
- **FR-6.2 Unit-6 construction scope**: All three modes are standing product
  requirements (Q1 answer A), but unit 6 constructs the first slice only:
  - AKS self-loop end-to-end: a fabriek run executes fully in AKS via the K8sBackend,
    with remote viz access and cloud-side commit.
  - Local path intact: the local Mac Docker path keeps working behind the same Sandbox
    interface.
  - Tenancy seam designed now (tenant id on runs, namespace-per-tenant, per-tenant
    secrets); one tenant built first.
  - Deferred out of unit 6: SaaS substrate implementation, billing.
- **FR-6.3 Provider flexibility**: No hardcoded assumption that the cluster operator is
  fabriek. First deployment target is internal AKS (Azure), but the design stays
  provider-flexible (the brainstorm motivation: deploy into existing cloud
  infrastructure, Azure + Kubernetes at the current employer).

### Execution backend (FR-6.4)

- **FR-6.4 K8sBackend**: A Kubernetes execution provider implements the Sandbox
  interface, replacing the Docker backend and egress proxy in cluster mode:
  - Per-step container becomes a pod or Job with the same digest-pinned image and the
    same script renderer.
  - Mounts become a PVC per run plus emptyDir/ConfigMap read-only inputs.
  - Egress: deny-all NetworkPolicy with allowlist rules (DNS + CIDR); no proxy container
    in cluster mode.
  - isolation.memory/cpu map to pod requests/limits.
  - The provision phase becomes an init-style setup pod; the venv lives on a per-run
    volume.
  - .git blindness: fresh clone/export volume.
  - Audit JSONL keeps the same events, tagged with pod identity.
  - Retention cron becomes a control-plane job.
  - Residual unit-7 item R-2 (kernel-level egress protection) folds in here: unit 7 is
    superseded by this design.

### Control plane (FR-6.5 - FR-6.9)

- **FR-6.5 Components** (in-cluster Deployments): submission API behind ingress;
  workers (HPA-scaled), each driving the existing engine loop with the K8sBackend
  swapped in; central viz service (landing page listing in-progress runs, per-run live
  view, reporting, all viewer-scoped); run store doubling as the queue (no message
  broker in the first slice).
- **FR-6.6 Namespaces**: control-plane namespace separate from per-tenant/per-run
  sandbox namespaces. Workers create step pods through a scoped ServiceAccount; RBAC is
  the cluster host boundary.
- **FR-6.7 Run flow**: a run names a git ref; the control plane clones the consumer
  repo; sync-back lands as a branch; the commit action runs control-plane-side with
  tenant-scoped git credentials; LLM calls happen from the worker, never from step
  pods.
- **FR-6.8 Stepping stone**: before the full control plane, the local CLI drives the
  remote cluster directly (K8s backend + kubeconfig + RBAC).
- **FR-6.9 Fanout integration**: the unified orchestrator (plan 073, which dropped
  the separate fanout subcommand and non-fanout mode) collects work entries with the
  same loaders local mode uses, then submits one run per entry to the control plane,
  with an elastic cap. In cluster mode the orchestrator creates no local worktrees:
  each run gets a fresh clone volume instead. The driver stays local (the CLI on the
  operator's machine), and cloud runs sync back to branches named
  `loop/fanout/<slug>`, matching the local convention. These close the plan-067 open
  FD items (driver placement, branch landing).

### Secrets (FR-6.10)

- **FR-6.10 Secrets per mode**: cluster mode uses a provider behind the existing
  SecretSpec seam (Key Vault or Kubernetes secrets); run requests name secret refs,
  never values. Local mode keeps the unchanged env-file path.

### Licensing (FR-6.11)

- **FR-6.11 Licensing model**: AGPL-3.0 with commercial dual licensing (Licensing
  Decision gate answer B, recorded 2026-11-30). One codebase stays.
  - The repo LICENSE becomes AGPL-3.0 with unit 6 construction; file headers updated.
  - Already-published PyPI/GHCR artifacts remain Apache-2.0 (the change is
    prospective only).
  - Commercial terms are reserved for enterprise self-host deals; no commercial
    wording is baked into the code, and the no-hardcoded-operator assumption (FR-6.3)
    survives.
  - A CLA is required before accepting external contributions.
  - A later open-core split stays feasible: sole authorship, and the Sandbox
    interface, SecretSpec seam, and CLI client are the cut lines.

### GitHub integration (FR-6.12)

- **FR-6.12 GitHub integration (cluster mode)**: after the control-plane commit,
  the worker opens a PR from the run's branch and posts a report comment using
  the GitHub REST API with the tenant-scoped PAT. The comment carries the run
  summary, per-step verdicts, QA outcomes, outstanding questions/issues, and a
  link to the per-run viz view. One PR per branch: re-runs append a comment
  instead of creating a second PR. Local mode is unchanged (branch only).

### Notifications (FR-6.13)

- **FR-6.13 Notifications (cluster mode)**: a notification seam (SecretSpec
  pattern) fires on run completed, run failed, and gate waiting-for-review.
  First provider: Teams incoming webhook (free with the tenant's existing
  M365). The webhook URL is a per-tenant secret ref resolved at worker
  runtime; the pipeline config never carries webhook values. Delivery
  failure is loud-logged and never changes the run outcome (the PR comment
  and viz remain the durable record). Email providers (ACS Email, SMTP) are
  deferred behind the same seam; Azure offers no free email channel.

## Non-Functional Requirements

- **NFR-6.1 Compatibility**: pipeline.yaml format unchanged except the
  `merge_on_conflict` option removed by plan 073 (engine-owned run worktrees make
  sync-back the only writer, so conflicts are structurally impossible); the pipx CLI
  stays additive: new cluster subcommands and options only, nothing repurposed, and
  every supported existing invocation keeps working (Q6 answer A).
- **NFR-6.2 Cluster API auth**: every cluster API and viz route requires a bearer
  token except `/health`; the token derives the tenant, owner, role (viewer, worker,
  retention), and scope, and request bodies or headers cannot override it. The
  control plane is additionally isolated by a default-deny ingress NetworkPolicy in
  `fabriek-system`, with `kubectl port-forward` as the operator path.
- **NFR-6.3 Concurrency**: no quantified ceiling (Q2 answer D); correctness first,
  elasticity deferred. The worker HPA exists but no scale target is promised.
- **NFR-6.4 Worker failure**: re-adopt and resume (Q3 answer A); if a worker pod dies
  mid-run, another worker re-adopts the run and resumes from the last completed step.
  (Resiliency Baseline extension, scoped: retries/recovery in scope; server load,
  HA, DR out of scope.)
- **NFR-6.5 Image supply chain**: the cloud deployment pulls the exact same
  digest-pinned GHCR images (dev/dev-dotnet/dotnet-browser) with no new image build
  pipeline; mirroring only if a probe shows it is needed (Q5 answer A).
- **NFR-6.6 External-surface evidence**: every claim about AKS/kubernetes semantics the
  design depends on must be probe-verified before Functional Design approval
  (External Surfaces Validation extension). Probe list: AKS NetworkPolicy semantics and
  DNS egress, ACR mirroring with digest parity, pod ephemeral storage behaviour, RBAC
  shape, pod startup latency.
- **NFR-6.7 Infrastructure evidence**: Infrastructure Design is governed by the
  Evidence-First Infrastructure extension (all rules blocking; EVI-03 applies when the
  repo terraform-provisions Coolify, otherwise N/A).

## Key Requirements Summary

One codebase, one pipeline format, one Sandbox interface, three product modes. Unit 6
builds the first slice: the fabriek loop runs end-to-end in AKS via a pod-per-step
K8sBackend with the local Docker path intact, tenancy seam designed now, SaaS substrate
and billing deferred. Licensing resolved 2026-11-30 (Licensing Decision gate answer B):
AGPL-3.0 with commercial dual licensing; LICENSE changes with unit 6 construction;
already-published Apache artifacts stay Apache; a later open-core split remains
available to the sole author.

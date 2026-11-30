# Plan 068: Cloud-native direction - one engine, three modes

**Status**: direction record from brainstorm session 2026-11-30. Supersedes the
unit-6 intent doc (aidlc-docs/unit-6-intent-cloud-deployment.md); that doc and
docs/vps-dev-feasibility.md remain as history. Feeds the AI-DLC workflow as the
direction record for the retargeted unit 6.

## 1. Origin and pivot

- Unit 6 intent (2026-10-25): "A simple way to deploy this all (e.g. to a
  Hetzner VPS or something like Render) and have the viz accessible to me
  (model would be build the plans locally, run the loop in the cloud)".
  The feasibility doc (docs/vps-dev-feasibility.md) sized a dedicated VPS
  (4 vCPU / 8 GB / 80 GB, 4 concurrent loops) and settled a separate box.
- New direction (2026-11-30): fabriek becomes one engine with three deployment
  modes: local, hosted SaaS, and enterprise self-host. The execution substrate
  for the cloud modes is pod-per-step on Kubernetes, replacing the VPS-shaped
  unit 6. The current employer runs Azure + AKS; the design must stay
  provider-flexible (vanilla Kubernetes API, provider-specific bits behind
  interfaces).
- Motivation: deploy into the existing Azure + K8s estate, head toward a
  hosted service customers pay for, and support an enterprise self-host mode;
  scalability/concurrency is a secondary driver. First deployment serves the
  author plus team, internal, in the employer's AKS.

## 2. Product shape: three modes

One codebase, one pipeline format, one agent-prompt format, one Sandbox
interface, three modes:

| | Local | SaaS (cluster, us) | Enterprise (cluster, customer) |
| --- | --- | --- | --- |
| Runs where | author's machine | our K8s | customer's K8s |
| Step isolation | Docker backend + egress proxy container | K8sBackend: pod per step, NetworkPolicy egress | same as SaaS |
| Host boundary (commit, credentials) | author's machine | our control plane, tenant-scoped secrets | customer's control plane, their secrets |
| Tenancy | none | namespace per tenant, tenant identity + auth | single tenant, their IdP |
| Substrate config | env file, local daemon | our secrets provider, our registry | their secrets provider, their registry |

Everything else (stage graph, verdict routing, retries, hygiene tracking,
reporting metrics, viz) is identical across modes. The tenancy seam (tenant id
on runs, namespace-per-tenant, per-tenant secrets) is designed in now and
exercised by one tenant in the first slice; SaaS auth and billing are future
slices.

## 3. Architecture: one codebase, shared control plane

Approach A (chosen): the engine and control plane are one package with a mode
knob. `local` runs today's in-process loop against the Docker backend;
`cluster` runs a control-plane service (submission API, queue, workers) against
a new K8sBackend. SaaS is cluster mode run by us, multi-tenant; enterprise is
cluster mode run by the customer, single-tenant. Same images, same pipeline
format, same prompts; only substrate, secrets provider, and auth differ per
mode.

Rejected alternatives (do not re-litigate without new evidence):

- B, separate hosted service codebase: duplicates stage graph, verdict
  routing, and retry semantics or forces the same library extraction as A,
  with worse sharing.
- C, Kubernetes operator with a Run CRD: most idiomatic, but operator
  development, CRD versioning, and a second execution path for local mode make
  it the heaviest option with no benefit to the SaaS/enterprise split.

## 4. Control plane (cluster mode)

Deployed in-cluster as a set of long-running Deployments:

- **Submission API**: one Deployment behind an ingress. Trigger-neutral
  surface: CLI, web UI, and any future git-event trigger are all clients.
  Accepts a run request (pipeline + prompts + consumer repo ref + secret
  references), creates a Run in the run store.
- **Workers**: a Deployment of worker pods (HPA-scalable). Each worker pod
  pulls one run and drives the existing engine loop: today's orchestrator
  process with the Docker backend swapped for the K8sBackend client. One
  worker per active run; worker count is the concurrency target.
- **Viz**: one central viz service reading shared run storage, serving
  per-run URLs, the landing page, and reporting (section 7). Replaces the
  per-run port-swept local server in cluster mode.
- **Queue**: the run store doubles as the queue (runs table with statuses,
  workers claim rows). No broker in the first slice; Redis/NATS/Service Bus is
  a later optimization if scale demands it.
- **Step pods**: created per step by the worker through the Kubernetes API
  under a scoped ServiceAccount that can create and delete pods in the sandbox
  namespace but reads no secrets beyond what the run references. This RBAC
  boundary is the cluster-mode equivalent of today's host boundary.
- **Namespaces**: control-plane components in one namespace; step pods in
  per-tenant/per-run namespaces (or one sandbox namespace with per-tenant
  labels in the first slice).
- **Stepping stone**: before the full control plane exists, the local CLI can
  drive the K8sBackend directly (local orchestration, remote sandbox pods).
  A tiny slice: backend + kubeconfig + RBAC, proving pod-per-step end-to-end
  while the API/worker/viz pieces land.

Run flow: a run names a git ref; the control plane clones the consumer repo at
that ref into the run workspace, the loop runs against the clone, and
sync-back lands as a branch. The commit action runs control-plane-side,
preserving the host-boundary rule: nothing agent-writable runs in the process
holding push credentials. LLM calls originate from the worker, never from step
pods.

## 5. Execution provider contract + K8sBackend

The Sandbox interface (unit-3 FD-5 kept it as an extension seam) becomes an
execution provider contract with a fixed step vocabulary: start step, apply
mounts, enforce egress policy, apply resource caps, stream logs, stop and
delete.

**DockerBackend (local mode, unchanged)**: per-run container + per-step exec,
rw/ro/absent bind mounts, egress proxy container with allowlists, provision
phase with stamp caching, 4g/2cpu caps, .git blindness via fresh export.

**K8sBackend (cluster mode, new)**:

| Engine concept today | K8sBackend equivalent |
| --- | --- |
| Per-step container exec | Pod (or Job) per step, digest-pinned step image, same step script renderer |
| rw / ro / absent mounts | PVC per run workspace + emptyDir/ConfigMap for ro inputs; absent = not mounted |
| Egress proxy container + allowlists | Deny-all NetworkPolicy per pod + egress allowlist rules (DNS + CIDR); no proxy container in cluster mode |
| isolation.memory / cpu caps | Pod requests/limits |
| Provision phase + stamped venv | Init-style setup pod; sandbox venv on the per-run workspace volume, stamp caching unchanged |
| .git blindness | Workspace volume is a fresh clone/export without .git |
| Fail fast when no runtime | No Kubernetes API access -> run stops, same policy |
| Audit JSONL | Same events, tagged with pod identity |

Pod lifecycle: created per step, logs streamed, deleted after the step; the
per-run workspace volume survives until the run ends (sync-back), then a
retention policy prunes it (the feasibility doc's retention cron becomes a
control-plane job). Pod creation adds seconds per step against 30-minute agent
steps; negligible. Fanout is N runs = N sets of pods, elastic instead of
box-bound.

## 6. Secrets and credentials per mode

- **Cluster mode**: secrets live in a provider behind the SecretSpec seam
  (unit-10 already has SecretSpec and a file-backed provider). Azure Key Vault
  or namespace-scoped Kubernetes Secrets for internal/enterprise. A run
  request names secret references, never carries secret values. Step pods
  receive the pipeline's env plus declared secrets at pod creation. The commit
  action runs control-plane-side with tenant-scoped git credentials (deploy
  key or token) held only by the control plane.
- **Local mode**: unchanged env-file path.
- **SaaS vs enterprise**: same interface, different providers. Enterprise
  points it at their Key Vault/Vault/Kubernetes secrets; SaaS uses ours with
  per-tenant scoping.

## 7. Viz in cluster mode

One viz service with three views, all scoped to the viewer:

- **Landing page**: run list with live in-progress state; a viewer selects and
  navigates to their own runs. Built on the unit-13 /runs view.
- **Per-run live view**: existing live graph view, served per run.
- **Reporting**: the unit-12/13 reporting tab, scoped per tenant/user instead
  of per machine.

Cluster viz needs a viewer-identity seam from day one (who can see which
runs), even though the auth provider per mode stays deferred. Local mode's viz
is unchanged.

## 8. Fanout interaction

Plan 067 (fanout CLI, completed) is parallelism ACROSS runs: a deterministic
driver around the unchanged engine, one worktree/branch/sandbox/viz per entry,
manual landing. Cluster mode makes it elastic: the driver submits N runs to
the control plane instead of spawning N local child processes, and the
concurrency cap stops being box-RAM-bound. Open design points: driver
placement (local driver submitting remote runs versus control-plane-resident
fanout) and where branch landing happens in cluster mode (runs clone at a ref
and sync-back lands branches control-plane-side). The driver's deterministic
policy and state file carry over unchanged.

## 9. Packaging and licensing (open commercial question)

Deferred decision, recorded here with the options so it can be made later:

- Stay Apache-2.0: charge only for the operated service, support, and
  operations; anyone can self-serve the enterprise layer and host a competing
  service.
- AGPLv3: one codebase, OSI-open; hosted competitors must release changes;
  self-hosting free, revenue from support/ops.
- BUSL 1.1: one codebase, source-available; free self-host (local and
  enterprise), only we may offer hosted fabriek until conversion to open
  source (about 4 years).
- Open core (split repo): public engine + local mode, private control
  plane/enterprise layer under commercial license; two codebases, and the
  K8sBackend/tenancy/secrets bits become the closed parts.

Architectural constraint regardless of choice: no hardcoded assumption that
the cluster operator is us, and no baked-in SaaS endpoints. Relicensing is
feasible now (essentially sole author); a CLA would be needed before external
contributions if a later relicense matters.

## 10. AI-DLC roadmap impact

- **Unit 6 (cloud deployment)**: retargeted from VPS/Render deployment to
  cloud-native control plane (this plan). Old intent doc stays as history.
- **Unit 7 (Linux-native sandboxing)**: superseded. Its goal was no Docker
  daemon plus kernel-level egress on Linux; pod-per-step with NetworkPolicy
  achieves both with Kubernetes primitives. Recommend marking SUPERSEDED and
  folding its residual (closing unit-5 residual R-2 on Linux) into the
  K8sBackend network story.
- **Unit 8 / plan 067 fanout**: driver unchanged, gains a remote-run mode;
  landing stays manual; placement is an FD question (section 8).
- **Units 9/13 viz**: cluster viz extends the existing views with the landing
  page and viewer scoping.
- **docs/vps-dev-feasibility.md**: obsolete in its sizing half (box sizes,
  swapfiles, pruning); its portability findings carry over (secrets bootstrap,
  localhost-bound dev callbacks, repo/state transfer, viz remote access).
- **Existing seams this builds on**: Sandbox interface (unit-3 FD-5),
  SecretSpec/FileProvider (unit-10), reporting metrics (unit-12/13),
  multi-instance-safe viz (plan 009).

## 11. First slice scope

Done when: the self-loop pipeline runs end-to-end in AKS via pod-per-step with
viz reachable remotely and the commit action landing from the cloud, AND the
local Mac path keeps working side by side via the existing Docker backend
behind the same Sandbox interface. Tenancy seam designed, one tenant built;
SaaS substrate deferred; billing/metering out.

## 12. Open questions for Functional Design

1. Trigger model: CLI-submit first, web UI, git-event; which lands first.
2. Fanout driver placement: local driver submitting remote runs vs
   control-plane-resident fanout; where branch landing runs in cluster mode.
3. SaaS execution substrate: not necessarily Kubernetes; the provider
   contract (section 5) must stay substrate-neutral.
4. Auth providers per mode: cluster viewer identity first; SaaS customer
   identity later.
5. Workspace volume sizing for multi-GB repos (dotnet caches, node_modules)
   and shared-cache placement.
6. Registry story: ACR mirroring of the digest-pinned images with supply-chain
   check parity.

## 13. Unverified claims (probe before FD approval)

Per the external-surfaces validation rules (EXTSRF), these are claims to
probe, not facts to build on:

- AKS NetworkPolicy semantics and DNS egress patterns (CNI-dependent).
- ACR mirroring with the existing digest-pinned supply-chain check.
- Pod ephemeral-storage behaviour for the per-run workspace volume.
- Kubernetes RBAC shape: ServiceAccount able to create/delete pods in the
  sandbox namespace without secret read access beyond referenced secrets.
- Pod startup latency per step under load (expected seconds; to be measured).

## 14. Non-goals

Billing and metering (hooks only via unit-12 metrics); public SaaS auth
flows; git-event triggers; operator/CRD model; VM-isolation providers
(Kata/Firecracker); multi-tenant blast-radius hardening beyond the seam in the
first slice.

## Sources

- Brainstorm session 2026-11-30 (this plan is its record).
- aidlc-docs/unit-6-intent-cloud-deployment.md and
  aidlc-docs/unit-7-intent-linux-native-sandboxing.md (superseded intents).
- docs/vps-dev-feasibility.md (sizing history; portability findings carry).
- unit-3 FD-5 (Sandbox interface seam), unit-10 SecretSpec/FileProvider,
  unit-12/13 reporting, plan 009 (multi-instance-safe viz), plan 067 (fanout).

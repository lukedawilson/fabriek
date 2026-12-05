# Unit-6 NFR Requirements Plan

> **Status: AKS PROOF OF CONCEPT - COMPLETE AND SUCCESSFUL (2026-12-05).**
> This unit is not a production release. The implementation lives on the
> `loop/fanout/unit-6` branch (PR #3) and will not be deployed or merged.
> See `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md` for the closeout.

Unit 6 adds a cloud-native control plane + Kubernetes execution provider to
fabriek. The NFR baseline already exists at requirements level (NFR-6.1..6.7,
approved in Requirements Analysis) and the Functional Design produced a
probe-validated model (V1-V17). This stage formalizes the per-unit NFRs and
makes the tech-stack decisions.

## Plan Steps

- [x] Analyze the unit-6 functional design artifacts
  (business-logic-model.md, business-rules.md, domain-entities.md,
  frontend-components.md) plus the validated model (V1-V17).
- [x] Confirm the NFR baseline carried in from requirements (NFR-6.1..6.7).
- [ ] NFR-Q1: Kubernetes client library (K8sBackend + control plane)
- [ ] NFR-Q2: HTTP framework for the submission API + central viz service
- [ ] NFR-Q3: cluster-mode secret provider for the first slice
- [ ] NFR-Q4: run store backing (queue + state)
- [ ] NFR-Q5: ingress exposure and TLS for the first slice
- [ ] NFR-Q6: observability scope for the first slice
- [ ] NFR-Q7: packaging and dependency placement for the control-plane modules
- [ ] Generate aidlc-docs/construction/unit-6/nfr-requirements/nfr-requirements.md
- [ ] Generate aidlc-docs/construction/unit-6/nfr-requirements/tech-stack-decisions.md
- [ ] Present the NFR completion message and wait for approval

## Questions

### NFR-Q1: Kubernetes client library

The K8sBackend and control plane need to create namespaces (with labels),
pods, PVCs, ConfigMaps, NetworkPolicies, Roles and RoleBindings, stream pod
logs, and watch pod status. Which client?

A) Official `kubernetes` Python client (battle-tested kubeconfig handling
including exec credential plugins such as kubelogin, which AKS kubeconfigs
use; heavyweight dependency)
B) `kr8s` (modern lightweight client, smaller surface, less battle-tested)
C) Raw HTTP + PyYAML against the API server (zero new heavy dependencies, fits
the stdlib-first philosophy, but we hand-roll kubeconfig auth including exec
plugins, plus watch and log streaming)

[Answer]:
A - kubernetes (official client-python), pinned kubernetes==36.0.3; selected via /software-selection (all phases approved); full record in aidlc-docs/construction/unit-6/nfr-requirements/k8s-client-selection.md and k8s-client-spike-results.md; runner-up lightkube 175.5 as fallback; kr8s 170.0 excluded until it supports k8s 1.36+.

### NFR-Q2: HTTP framework for the submission API + central viz service

The local viz server is stdlib-only (TS-4, ThreadingHTTPServer + SSE). The
submission API is small (submit, list, get, cancel, claim, heartbeat plus a
few viz read endpoints). Which stack?

A) Extend the stdlib pattern (ThreadingHTTPServer + SSE), consistent with the
existing viz, zero new dependencies; pydantic already covers validation
B) FastAPI + uvicorn (async, automatic OpenAPI docs, typed; new dependencies)
C) Flask (minimal WSGI; new dependency, no async)

[Answer]:
A - Extend the stdlib pattern (ThreadingHTTPServer) for the submission API and central viz; no web framework introduced.

### NFR-Q3: Cluster-mode secret provider (first slice)

FR-6.10: cluster mode resolves secrets behind the existing SecretSpec seam.
Which provider ships in the first slice?

A) Kubernetes secrets only (native, provider-flexible, zero new dependencies;
a Key Vault provider plugs into the same seam later)
B) Azure Key Vault via Workload Identity now (azure-identity + keyvault SDK
dependencies now; Azure-only)
C) Both from the start

[Answer]:
A - Kubernetes secrets only for the first slice; Key Vault arrives later behind the SecretSpec seam.

### NFR-Q4: Run store backing

The run store doubles as the queue (no broker, FD decision). Workers claim and
update runs. Which backing?

A) SQLite owned solely by the API service; workers claim/update through the
API (single writer, zero new dependencies, matches the
langgraph-checkpoint-sqlite precedent)
B) PostgreSQL (in-cluster or Azure Database for PostgreSQL flexible server;
separate service to operate)

[Answer]:
A - SQLite owned solely by the submission API; workers claim/update runs via the API, no direct store access.

### NFR-Q5: Ingress exposure and TLS (first slice)

NFR-6.2 keeps the first slice internal (network isolation only). How is the
submission API and viz exposed?

A) Internal-only: cluster network access, optionally a LoadBalancer service;
access via kubectl port-forward or SSH tunnel; TLS deferred
B) Ingress with TLS now (ingress-nginx + cert-manager or equivalent; public
exposure path built in the first slice)

[Answer]:
A - Internal-only exposure (kubectl port-forward / SSH tunnel); TLS and ingress polish deferred.

### NFR-Q6: Observability scope (first slice)

A) Structured logs + the existing audit JSONL event stream + the viz views
(landing page, per-run live view, reporting); no metrics endpoint yet
B) Plus a Prometheus metrics endpoint on the control plane (metrics SDK
dependency; needed later for queue-depth-driven autoscaling, deferred by
NFR-6.3)

[Answer]:
A - Container logs + audit JSONL + viz views; no Prometheus in the first slice.

### NFR-Q7: Packaging and dependency placement

The control plane (API, worker, run store, retention job) and K8sBackend are
new modules in the one fabriek codebase (architecture decision A).

A) Same package, new modules (e.g. src/fabriek/cluster/), with the
kubernetes/cloud dependencies as an optional [cloud] extra; local users keep a
lean install
B) Same package, dependencies in core (one install for everything, heavier
for local users)
C) Separate installable package (breaks the one-codebase decision; rejected in
the brainstorm)

[Answer]:
A - Same package, new src/fabriek/cluster/ module; cloud-only deps as an optional [cloud] extra.

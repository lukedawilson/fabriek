# Unit 6 Tech Stack Decisions

> **Status: AKS PROOF OF CONCEPT - COMPLETE AND SUCCESSFUL (2026-12-05).**
> This unit is not a production release. The implementation lives on the
> `loop/fanout/unit-6` branch (PR #3) and will not be deployed or merged.
> See `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md` for the closeout.

Stage: CONSTRUCTION - NFR Requirements. Date: 2026-11-30. Sources: NFR plan answers (NFR-Q1..Q7), /software-selection workflow (all phases user-approved), existing project decisions.

| ID | Decision | Choice | Rationale / note |
| --- | --- | --- | --- |
| TS-6.1 | Kubernetes client library | kubernetes (official client-python), pinned ==36.0.3 | /software-selection: 176.5 vs lightkube 175.5 vs kr8s 170.0; 36.y.z pairs with cluster k8s 1.36 and carries the AKS exec-auth fix (#2604). Fallback: lightkube. Full record: k8s-client-selection.md, k8s-client-spike-results.md, k8s-client-test-results.md. |
| TS-6.2 | Submission API framework | None; stdlib ThreadingHTTPServer (NFR-Q2 A) | Extends the existing stdlib-only pattern (TS-4 viz: ThreadingHTTPServer + SSE). JSON endpoints; no web framework introduced. |
| TS-6.3 | Cluster-mode secret provider | Kubernetes secrets (NFR-Q3 A) | First slice. Key Vault arrives later behind the SecretSpec seam (FR-6.10); provider swap is seam-local. |
| TS-6.4 | Run store / queue | SQLite, owned solely by the submission API (NFR-Q4 A) | Workers claim/update runs via the API; no direct store access; no message broker in the first slice. |
| TS-6.5 | Exposure | Internal-only: kubectl port-forward / SSH tunnel (NFR-Q5 A) | TLS + ingress polish deferred; no public endpoint in the first slice. |
| TS-6.6 | Observability | Container logs + audit JSONL + viz views (NFR-Q6 A) | No Prometheus/alerting stack in the first slice. |
| TS-6.7 | Packaging | Same package; new module src/fabriek/cluster/; cloud-only deps as optional [cloud] extra (NFR-Q7 A) | Core install unchanged; the k8s client library is a [cloud] dependency, not a core one. |

## Carried-over existing decisions

- TS-4 (prior unit): viz remains stdlib-only (ThreadingHTTPServer + SSE); no web framework. Confirmed by NFR-Q2.
- Python >=3.12; pydantic for config/validation; openhands-sdk pinned (~=1.17.0) under the COMPAT-SHIMS.md registry.
- License: repo moves to AGPL-3.0 with unit 6 construction (FR-6.11); already-published PyPI/GHCR artifacts stay Apache-2.0.

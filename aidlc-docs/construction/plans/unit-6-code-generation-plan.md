# Unit 6 Code Generation Plan

> **Status: AKS PROOF OF CONCEPT - COMPLETE AND SUCCESSFUL (2026-12-05).**
> This unit is not a production release. The implementation lives on the
> `loop/fanout/unit-6` branch (PR #3) and will not be deployed or merged.
> See `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md` for the closeout.

Single source of truth for Code Generation of unit 6 (cloud-native control plane). Decision recorded at stage entry: user chose "Plan only, hold code" (2026-12-01) - this document is the plan; no code is written until the user approves the plan AND separately authorizes Part 2 (generation), per the repo ASK-BEFORE-CODING default. That hold was later released for the proof-of-concept branch; this plan records the design, not a production approval.

## Unit context

Unit 6 builds the cluster-mode path: one codebase, three modes (local unchanged, hosted SaaS multi-tenant, enterprise self-host single-tenant), first slice = AKS loop end-to-end with the local Mac Docker path intact behind the same Sandbox interface.

- **Dependencies**: unit-3 Sandbox interface (src/fabriek/engine/isolation.py), unit-5 egress proxy (stays local-only), unit-10 SecretSpec seam (src/fabriek/engine/secrets.py), units 9/13 viz (src/fabriek/viz/), plan-067 fanout (src/fabriek/engine/fanout.py), CLI (src/fabriek/engine/cli.py).
- **Interfaces**: Sandbox interface must accept a K8s backend without changing local semantics (NFR-6.1); pipeline.yaml format unchanged; CLI additive.
- **Owned entities**: Run, Step, Tenant, Worker, SandboxNamespace, StepPodSpec, Viewer, SecretRef, CommitRecord, FanoutBatch (per FD domain-entities.md).
- **Boundaries**: K8sBackend is the ONLY k8s-facing module; the run store is owned solely by the submission API; LLM calls originate in workers, never step pods; git creds tenant-scoped, control-plane side.
- **Traceability**: User Stories stage was SKIPPED (execution plan); traceability is FR-6.1..6.11 / NFR-6.1..6.7 / probe facts V1-V17 per step.
- **Test policy**: TDD red-green-refactor; NO hand-rolled fakes at the k8s boundary (user directive 2026-12-01): k8s-boundary tests run against a real local kind cluster; mocks ONLY at network boundaries that are not replaceable with a local cluster (LLM calls); real SQLite in tmp dirs; no mocks for file I/O or pure functions.
- **Test tiering**: T1 in-loop unit/pure-logic (no cluster); T2 in-loop k8s-boundary tests against local kind reachable via host.docker.internal; T3 QA-phase integration against real AKS with a token-auth kubeconfig + egress allowlist (API server FQDN:443 + ACR + DNS); T4 manual host-side: az exec-auth path + anything touching Azure credentials (runbook-documented, regression-shaped after probes V13-V14).
- **The loop never provisions infrastructure.** kind (T2) and AKS (T3) are operator-prepared host-side before a run starts, per aidlc-docs/construction/unit-6/dev-cluster-prep-runbook.md. The loop consumes the prepared cluster through one secret: FABRIEK_KUBECONFIG_B64 (single-line base64 of the kubeconfig) resolved host-side at run start and injected into the steps that declare it. All k8s-boundary tests are marked `k8s` and skip at collection when the variable is absent, so a run without a prepared cluster stays green.

## Steps

### Step 1 - License flip (FR-6.11) - DONE 2026-12-01 (commit 8b77cb1)
- [x] MODIFY `LICENSE`: Apache-2.0 -> AGPL-3.0 text (ASCII-only).
- MODIFY `pyproject.toml`: license field + classifiers -> AGPL-3.0.
- MODIFY source file headers where they state Apache-2.0 -> AGPL-3.0.
- Tests: existing `tests/test_repo_ascii.py` keeps passing. No new tests.
- Published PyPI/GHCR artifacts remain Apache-2.0 (prospective only).

### Step 2 - Sandbox interface extension (FR-6.1, FR-6.4) - DONE 2026-12-02
- [x] MODIFY `src/fabriek/engine/isolation.py`: extend the Sandbox protocol with the pod-execution method set (provision, run_step, stream_logs, destroy); DockerBackend behavior byte-identical.
- [x] CREATE `tests/test_isolation_interface.py`: contract tests - both backends satisfy the interface; DockerBackend unchanged semantics.

### Step 3 - K8sBackend (FR-6.4, NFR-6.5, probe rules V1-V17) - DONE 2026-12-02
- [x] CREATE `src/fabriek/cluster/__init__.py`, `src/fabriek/cluster/k8s_backend.py`.
- [x] CREATE `tests/test_k8s_backend.py` (T2: runs against a real local kind cluster; no hand-rolled fake client).
- [x] Kubeconfig input: FABRIEK_KUBECONFIG_B64 env (base64 of the kubeconfig YAML, decoded and loaded via `load_kube_config_from_dict`) or an explicit path; no Azure binaries in the sandbox. T2 tests carry the `k8s` marker and skip when the variable is absent.
- [x] Mapping: step -> pod (digest-pinned image only; runAsNonRoot, runAsUser 1000, seccomp RuntimeDefault, allowPrivilegeEscalation false, drop ALL, never privileged/hostPath; namespace labeled pod-security.kubernetes.io/enforce=restricted); mounts -> PVC RW + ConfigMap/emptyDir RO; egress -> deny-all NetworkPolicy + DNS UDP+TCP 53 to kube-dns + allowlist (ipBlock CIDR, podSelector); isolation.memory/cpu -> pod requests/limits; provision -> init-style setup pod with venv on per-run PVC; audit JSONL events tagged with pod identity.
- [x] CREATE version-guard test (kubernetes==36.0.3, modeled on `tests/test_sdk_compat.py`).

### Step 4 - Control plane: submission API, run store, workers (FR-6.5, FR-6.6, FR-6.7, NFR-6.4) - DONE 2026-12-02
- [x] CREATE `src/fabriek/cluster/run_store.py` (SQLite, single-writer via the API, run doubles as queue, append-only states, lease heartbeat 10s / expiry 30s).
- [x] CREATE `src/fabriek/cluster/api.py` (stdlib ThreadingHTTPServer submission API: submit, claim, update, cancel; owns the store).
- [x] CREATE `src/fabriek/cluster/workers.py` (adopt -> clone consumer repo -> provision -> run steps via K8sBackend -> sync-back branch -> commit with tenant-scoped git creds; LLM from worker; re-adopt-and-resume on worker death).
- [x] CREATE `tests/test_run_store.py` (real SQLite, tmp dir), `tests/test_submission_api.py` (contract, stdlib HTTP client), `tests/test_workers.py` (T2: k8s-boundary paths against local kind; pure-logic paths cluster-free).

### Step 5 - Cluster-mode secret provider (FR-6.10, NFR-6.2) - DONE 2026-12-02
- [x] MODIFY `src/fabriek/engine/secrets.py` (SecretSpec seam gains the cluster provider path; refs never values; resolution at worker runtime).
- [x] CREATE `src/fabriek/cluster/secret_provider.py` (Kubernetes secrets provider behind the seam).
- [x] CREATE `tests/test_cluster_secret_provider.py` (T2: real kind cluster secrets).

### Step 6 - GitHub integration + notifications (FR-6.12, FR-6.13) - DONE 2026-12-02
- [x] CREATE `src/fabriek/cluster/github_client.py`: open PR from the run's branch (one PR per branch; re-runs append a comment), post the report comment (run summary, per-step verdicts, QA outcomes, outstanding questions/issues, viz link) via the GitHub REST API using the tenant-scoped PAT.
- [x] CREATE `src/fabriek/cluster/report.py`: renders the PR comment markdown from the run store + audit JSONL + gate verdicts (pure logic, cluster-free).
- [x] CREATE `tests/test_report.py` (pure logic) and `tests/test_github_client.py` (GitHub REST API mocked at the network boundary - permitted per the repo mock policy; the k8s boundary is the one that must be real kind).
- [x] CREATE `src/fabriek/cluster/notify.py`: notification seam (provider interface, SecretSpec pattern); Teams webhook provider renders the message card and POSTs to the per-tenant webhook URL resolved from the secret store; events: run completed / failed / gate waiting for review; delivery failure loud-logged, run outcome unchanged.
- [x] CREATE `tests/test_notify.py` (message-card rendering pure logic; the HTTP POST mocked at the network boundary).

### Step 7 - Viz: landing page, viewer scoping, reporting (FR-6.5, FD-5, FD-6, NFR-6.2) - DONE 2026-12-02
- [x] MODIFY `src/fabriek/viz/server.py` (landing route), `src/fabriek/viz/page.py` (run list + cards), `src/fabriek/viz/runs_view.py` (per-run live view with timeline, log pane, gate, sync-back panels).
- [x] CREATE reporting view: aggregates per repo (FD-5), time-window filter, drill-down.
- [x] CREATE a viz data-access layer: every read carries viewer_id (self-declared first slice; Entra replaces at ingress later).
- [x] data-testid attributes on interactive elements (automation-friendly rule).

### Step 8 - CLI additive subcommands (NFR-6.1, FR-6.8) - DONE 2026-12-02
- [x] MODIFY `src/fabriek/engine/cli.py`: `fabriek cluster apply` (deploy manifests) and a `--cluster` dispatch option in the ORCHESTRATOR path. Plan 073 removed the separate single-run path: `main()` routes every invocation to `run_fanout` (except child runs and in-loop worktrees), so cluster submission hooks the orchestrator, not a separate `fabriek run --cluster` route. Stepping-stone path: local CLI drives the remote cluster via kubeconfig + RBAC before the full control plane.
- [x] CREATE `fabriek cluster test-auth` subcommand: host-side, az-authenticated once - creates the test namespace + service account + namespaced Role/RoleBinding, requests a token via the TokenRequest API (kubernetes==36.0.3), and emits a single-line base64 kubeconfig on stdout for the host env file (FABRIEK_KUBECONFIG_B64; tokens expire, default 1 hour). The loop then needs no Azure binaries (QA tier T3); the az exec-auth path stays host-side manual (T4).
- [x] CREATE `tests/test_cli_cluster.py` (arg parsing + stepping-stone wiring).

### Step 9 - Fanout integration (FR-6.9) - DONE 2026-12-02
- [x] MODIFY `src/fabriek/engine/fanout.py`: with the `--cluster` dispatch, the orchestrator submits N runs to the submission API (driver stays local CLI, same entry collection and elastic cap); it creates no local worktrees in cluster mode (the fresh clone volume replaces them). Local fanout unchanged. The per-run token protocol stays local-child-only; cloud completion comes from the run store.
- [x] CREATE `tests/test_fanout_cluster.py`.

### Step 10 - Deploy manifests + packaging (FR-6.5/6.6, NFR-6.5/6.7, TS-6.7, infra design ID-1..ID-10) - DONE 2026-12-02
- [x] CREATE `src/fabriek/cluster/manifests/*.yaml`: fabriek-system namespace (submission API Deployment+ClusterIP Service, run-store 5Gi PVC, workers Deployment, viz Deployment+Service, retention CronJob, worker RBAC), per-run namespace template (PSA enforce=restricted, workspace PVC ~50Gi, NetworkPolicy template). No LoadBalancer/Ingress ever (network visibility model).
- [x] CREATE `src/fabriek/cluster/deploy.py` (`fabriek cluster apply` implementation).
- [x] MODIFY `pyproject.toml`: optional `[cloud]` extra with kubernetes==36.0.3.

### Step 11 - Documentation - DONE 2026-12-02
- [x] CREATE `aidlc-docs/construction/unit-6/code/` summaries (one markdown per component group).
- [x] README: out of scope here (product-level update belongs to release; public-facing artefacts must show the product as it is now).

## Generation sequence rules

- Steps run in order 1..11; each step: red tests -> implementation -> refactor -> green, with the plan's checkbox ticked only when the step's tests pass.
- Brownfield: modify in place, never create suffixed copies.
- Code lives under src/ and tests/; documentation under aidlc-docs/construction/unit-6/code/.

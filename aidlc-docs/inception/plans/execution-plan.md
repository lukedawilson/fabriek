# Execution Plan - Unit 15 (Kubernetes/AKS External Plugin)

> **Status: APPROVED (2026-12-07T17:37:58Z).** User: "approved".
> Unit 15 requirements are approved at `2026-12-07T15:29:59Z`.
> The generic pre-host-action export hook from plan 091 is implemented and
> merged as `ddb4a30`.

## Detailed Analysis Summary

### Transformation Scope (Brownfield)

- **Transformation Type**: A new external execution backend and distribution,
  not a change to the shared product core. The plugin consumes the public
  `fabriek.plugin` contract published in unit 14 and uses the operator's local
  AKS credentials. Kubernetes code, manifests, and dependencies live in the
  plugin package, not in `fabriek`.
- **Primary Changes**: Create the separate `fabriek-kubernetes` distribution;
  implement provider/session lifecycle over the Kubernetes API; provision a
  per-run ReadWriteOnce PVC from a filtered local workspace; run one Job per
  step; stream ordered logs; implement native NetworkPolicy and trusted-proxy
  egress; implement cancellation, labelled orphan recovery, cleanup, and
  end-of-run export; add fake-client, kind, real AKS, and two-child fanout
  verification; document installation, configuration, security, and support
  boundaries.
- **Related Components**: Unit-14 public plugin contract, engine backend
  composition and selection, the shared run and fanout lifecycle, local CLI,
  local fanout parent, local viz, and the merged pre-host-action export hook.
- **Frozen Surfaces**: Docker remains the default backend and the local Docker
  journey remains unchanged. `fabriek` core gains no Kubernetes client,
  manifest, backend branch, or command. Pipeline format, shared retries,
  verdicts, fanout grouping, run state, and view model stay core-owned. The
  plugin does not ship a second control plane, submission API, worker fleet,
  run store, or viz.

### Change Impact Assessment

- **User-facing changes**: Yes for operators who install and select the
  Kubernetes backend. Existing local runs are unchanged without an explicit
  backend and `backend_config`.
- **Structural changes**: Yes. A separately versioned plugin distribution is
  added. Core changes are limited to the already-merged generic export hook
  and any public-contract clarification proven during design.
- **Data model changes**: No local run-store or checkpoint schema change.
  Kubernetes resources are execution mechanics; the local SQLite store remains
  authoritative.
- **API changes**: No new core API beyond the merged export hook. The plugin
  implements the existing `fabriek.plugin` provider/session contract and adds
  its own `backend_config` schema.
- **NFR impact**: Positive for portability. New obligations are cluster
  security, storage sizing, egress enforcement, cancellation, orphan recovery,
  credential handling, and real-cluster evidence.

### Prerequisites

- Unit 14 is complete and released. The plugin imports only `fabriek.plugin`.
- The generic pre-host-action export hook is implemented and merged as ddb4a30. Before a
  host-side built-in that reads the workspace runs, the engine calls the live
  backend session's public `export` method. Docker remains effectively a no-op
  because it already syncs declared write paths after each execution. AKS uses
  this hook to bring PVC changes back before the host-side `commit` action.
- The operator machine can reach the AKS API server and has a kubeconfig or
  kubeconfig content supplied through `pipeline.yaml` `backend_config`.

### Component Relationships

- **Primary Components**: plugin package and entry points, provider, run-scoped
  session, Kubernetes client wrapper, workspace PVC manager, transfer pod,
  Job runner, log streamer, egress profile renderer, NetworkPolicy manager,
  cancellation and orphan reaper, export mirror, and configuration schema.
- **Shared Components**: `fabriek.plugin` contract, backend registry and
  composition, shared orchestration and run model, fanout coordinator, local
  CLI, local viz, and the generic export hook.
- **Dependent Components**: AKS cluster, storage class, namespace, RBAC,
  NetworkPolicy-capable CNI, container registry, source repository, local
  workspace, and the operator's credentials.
- **Supporting Components**: Fake Kubernetes client, kind cluster harness,
  AKS smoke harness, two-child private-repo fanout, security manifest tests,
  storage tests, and docs checks.

### Risk Assessment

- **Risk Level**: High. The unit combines a new external distribution with
  cluster security, storage, credentials, egress, cancellation, and remote
  execution.
- **Rollback Complexity**: Moderate. The plugin is separate and opt-in; local
  Docker stays the default. Rollback is uninstalling the plugin or selecting
  Docker again, with cluster-resource cleanup required.
- **Testing Complexity**: Complex. Unit tests need fake clients; integration
  needs kind; release evidence needs a real AKS run with a real LLM step and a
  two-child private-repo fanout.

## Workflow Visualization

```mermaid
flowchart TD
    Start(["Unit 15 request"])

    subgraph INCEPTION["INCEPTION PHASE"]
        REQ["Requirements<br/><b>APPROVED</b>"]
        US["User Stories<br/><b>SKIP</b>"]
        WP["Workflow Planning<br/><b>THIS PLAN</b>"]
        AD["Application Design<br/><b>EXECUTE</b>"]
        UG["Units Generation<br/><b>SKIP</b>"]
        FD["Functional Design<br/><b>EXECUTE</b>"]
        REQ --> US --> WP --> AD --> UG --> FD
    end

    subgraph CONSTRUCTION["CONSTRUCTION PHASE"]
        KID["Keep it DRY<br/><b>EXECUTE</b>"]
        NFR["NFR Requirements<br/><b>EXECUTE</b>"]
        NFRD["NFR Design<br/><b>SKIP</b>"]
        ID["Infrastructure Design<br/><b>EXECUTE</b>"]
        CG["Code Generation<br/><b>EXECUTE</b>"]
        FD --> KID --> NFR --> NFRD --> ID --> CG
    end

    subgraph BUILD["BUILD AND TEST PHASE"]
        BT["Build and Test<br/><b>EXECUTE</b>"]
    end

    CG --> BT
    Start --> REQ
```

Text alternative: requirements are approved; user stories and units generation
are skipped; Workflow Planning is this plan; Application Design, Functional
Design, Keep it DRY, NFR Requirements, Infrastructure Design, Code Generation,
and Build and Test execute.

## Phases to Execute

| Phase | Status | Rationale |
|---|---|---|
| Requirements Analysis | Complete and approved | All 13 questions answered; topology, storage, credentials, egress, retries, cancellation, export, logs, fanout, cleanup, verification, packaging, and first-release scope are fixed. |
| User Stories | Skip | This is a technical backend plugin for operators and developers, not an end-user product increment. |
| Workflow Planning | This plan, awaiting approval | Fix the external distribution boundary, phase path, module order, and release evidence before detailed design. |
| Application Design | Execute | Define the plugin package boundary, components, provider/session responsibilities, config schema, Kubernetes resource model, and dependency direction. |
| Units Generation | Skip | Unit 15 is one external plugin unit. Implementation slices belong in its code-generation plan. |
| Functional Design | Execute | Define the Kubernetes domain objects, configuration and credential invariants, workspace lifecycle, Job lifecycle, egress model, cancellation, cleanup, and export rules. |
| Keep it DRY | Complete - APPROVED (2026-12-07T21:05:35Z). User: "Merged sync local branch, delete old worktrees, Then continue the unit" | Reuse analysis at `aidlc-docs/construction/unit-15/reuse-analysis.md` is approved. H11 and H12 are merged at `ca2c914`; the plan reuses the public contract, shared orchestration, fanout, view, and run store, and adds no second registry. |
| NFR Requirements | Complete - APPROVED (2026-12-07T21:19:41Z). User: "approve and continue" | Pin security, RBAC, storage, performance, logging, cancellation, orphan recovery, and test requirements before infrastructure design. |
| NFR Design | Skip | Project precedent: no separate NFR design stage. |
| Infrastructure Design | Execute | The plugin introduces real Kubernetes namespaces, storage classes, Jobs, PVCs, NetworkPolicies, proxy Deployments or pods, image pulls, and AKS evidence. Evidence-First Infrastructure applies. |
| Code Generation | Execute | Build the separate plugin distribution, manifests, runtime implementation, and tests under TDD. |
| Build and Test | Execute | Run fake-client, kind, real AKS, and two-child fanout evidence plus packaging and documentation checks. |
| Operations | Placeholder | No operations work beyond plugin release, installation, cleanup, and operator runbooks. |

## Module Sequence

1. Distribution skeleton and registration: create the separate
   `fabriek-kubernetes` package, its dependency on `fabriek`, explicit
   `module:Class` registration, version declaration, and an installable wheel.
2. Configuration and identity: parse `backend_config` for kubeconfig path or
   content, context, namespace, storage class, workspace size, image pull
   settings, and egress profile. Validate loudly; load credentials only in the
   plugin.
3. Session and workspace: implement the run-scoped `BackendSession`; create a
   per-run ReadWriteOnce PVC; seed it from a filtered local workspace with an
   optional commit archive when the local tree is clean and the exact commit
   is reachable; enforce requested size and expansion rules. Use the merged H11 core
   workspace policy supplier and the H12 shared gitignore helper; do not
   reimplement `git check-ignore` in the plugin.
4. Job execution: create one Kubernetes Job per prepared step; mount the run
   PVC sequentially; apply security context, resource limits, image policy,
   and command environment; return one immutable result with exit code,
   duration, timeout, and wrote-workspace facts.
5. Logs: stream Job and pod logs live, convert to ordered public `LogEvent`
   values, retain the final log, and fail loudly when the stream is broken.
6. Egress: render operator egress profiles, the trusted proxy resources, and
   per-run NetworkPolicies using native Kubernetes policy. Deny by default;
   allow only DNS, the matching proxy, and the documented control-plane
   endpoints needed by the cluster.
7. Cancellation and recovery: label every resource with run and session
   identity; cancel deletes the active Job or pod; a later attempt can
   re-adopt or clean up labelled orphans with a bounded timeout; no second Job
   for the same work.
8. Export and cleanup: export the full run workspace at run end and before
   host-side commit via the merged export hook; mirror changed files through
   the shared declared-path and exclude policy; delete labelled Jobs, pods,
   PVCs, policies, ConfigMaps, Secrets, and transfer resources on close.
9. Security and manifests: package namespaced RBAC, restricted pod security,
   no privileged or hostPath use, pinned images, secret handling, and
   NetworkPolicy resources. No Kubernetes code in `fabriek`.
10. Verification and release: fake-client unit tests, kind integration, real
    AKS smoke with a real LLM step, two-child private-repo fanout, packaging,
    wheel-install, version compatibility, docs, and the QA regression command.

### Reuse points

1. Distribution and registration: reuse S1-S8; the package P1 is new.
2. Configuration and identity: reuse S2 and S3; P5, P6, and P8 are new.
3. Session and workspace: reuse H11, H12, and S11; P4, P7, and P10-P12 are new.
4. Job execution: reuse H2 and H3; P14 and P15 are new; keep Job retries at zero.
5. Logs: reuse S2, S11, and H8; P16 is new.
6. Egress: reuse the operator-profile and trusted-proxy design; P17-P19 are new; no core egress import.
7. Cancellation and recovery: reuse S11 and the plan-091 hook H9; P21 is new.
8. Export and cleanup: reuse H9 and H10; P13 and P22 are new.
9. Security and manifests: P20 is new; no Kubernetes manifest or client in core.
10. Verification: reuse S14, S15, and E7; E1-E6 and E8 are new or extended.

### Prerequisites

- H11 workspace policy supplier: implemented and merged at `ca2c914` in
  `src/fabriek/core/workspace_policy.py` and `src/fabriek/engine/graph.py`;
  no further core change is required.
- H12 shared gitignore helper: implemented and merged at `ca2c914` in
  `src/fabriek/core/execution/command.py` and
  `src/fabriek/core/execution/gitignore.py`; one implementation is shared by
  the policy and Docker.

## Success Criteria

- The plugin installs as a separate Python distribution and depends on
  `fabriek` for the public `fabriek.plugin` contract only.
- Registration is explicit `module:Class` through `extensions:`; no Kubernetes
  code, import, manifest, client, or backend branch is added to `fabriek` core.
- Topology B works: the local operator uses local AKS credentials, one Job per
  step, one run-scoped session per run or fanout entry, and no long-lived
  cluster control plane.
- The per-run PVC preserves sequential step changes; the workspace export
  returns changed files to the local workspace before host-side commit and at
  run end.
- Job retries are zero; the shared engine owns retry accounting, verdicts,
  routing, and fanout outcomes.
- Logs stream live as ordered `LogEvent` values and the final log is retained.
- Cancellation, orphan recovery, and cleanup are bounded, labelled, and loud on
  failure.
- Egress is deny-by-default with native NetworkPolicy and the trusted proxy.
- Real AKS evidence includes a real LLM step and a two-child private-repo
  fanout. Kind covers local integration. Minikube is not required.
- Docker remains the default and the local Docker and viz journey is unchanged.
- The plugin tree imports only `fabriek.plugin`; core has no Kubernetes import
  or dependency, no second registry, orchestration path, fanout model, view
  model, exclusion list, or run store.
- H11 and H12 provide one workspace policy source and one gitignore helper;
  the plugin does not reimplement either.
- No code is copied from the `fanout-unit-6` PoC.

## Approval

This plan requires explicit Workflow Planning approval before Application
Design starts. On approval, record the exact user response in
`aidlc-docs/audit.md`, update `aidlc-docs/aidlc-state.md`, and begin
Application Design for unit 15.

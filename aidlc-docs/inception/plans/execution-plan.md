# Execution Plan - Unit 6 (Cloud-native Direction)

## Detailed Analysis Summary

### Transformation Scope (Brownfield)

- **Transformation Type**: Architectural transformation (additive): a cloud-native control
  plane alongside the existing local Docker path, with a new Kubernetes execution
  provider behind the existing Sandbox interface.
- **Primary Changes**: NEW control plane (submission API, HPA workers wrapping the engine
  loop, central viewer-scoped viz service, run store as queue); NEW K8sBackend execution
  provider (pod-per-step); Sandbox interface extended with the execution-provider
  contract; cluster-mode secret provider behind the existing SecretSpec seam; viz
  extended with a landing page and viewer scoping; CLI gains additive subcommands
  (stepping stone: local CLI driving the remote cluster); plan-067 fanout submits runs to
  the control plane.
- **Related Components**: engine loop (unchanged core, new driver), sandbox module,
  secrets module, viz module, reporting module (retention cron becomes a control-plane
  job), CLI, pipeline.yaml format (unchanged by NFR-6.1).

### Change Impact Assessment

- **User-facing changes**: Yes - additive: viz landing page listing in-progress runs,
  viewer-scoped per-run views, new CLI subcommands. Existing local workflows unchanged.
- **Structural changes**: Yes - new control-plane namespace and per-tenant/per-run
  sandbox namespaces; workers create step pods via a scoped ServiceAccount.
- **Data model changes**: Yes - new run store (doubling as queue) with tenant id on runs;
  per-tenant secret refs.
- **API changes**: Yes - new submission API; Sandbox interface gains the K8s execution
  provider contract. pipeline.yaml format unchanged.
- **NFR impact**: Yes - security (RBAC host boundary, deny-all NetworkPolicy, secret
  refs never values), reliability (worker re-adopt-and-resume), scaling (HPA, no
  quantified ceiling), supply chain (same GHCR digests).

### Component Relationships

- **Primary Components**: control plane (new), K8sBackend (new), Sandbox interface
  (extended), viz (extended), secrets (extended), CLI (additive)
- **Shared Components**: engine loop, pipeline format, SecretSpec seam, audit JSONL
  events, digest-pinned GHCR images
- **Dependent Components**: plan-067 fanout driver (submits N runs), reporting module
- **Supporting Components**: publish-image.yml (unchanged GHCR publishing), CI
  (test_repo_ascii.py, pre-commit)

### Risk Assessment

- **Risk Level**: High - system-wide scope, a new external system (AKS/kubernetes) with
  semantics that must be probe-verified (EXTSRF), multi-tenant seam designed before the
  first tenant exists.
- **Rollback Complexity**: Moderate - additive: local mode untouched, new components
  independently revertible, stepping-stone ordering (local CLI -> remote cluster before
  the full control plane).
- **Testing Complexity**: Complex - unit tests with interface-level fakes plus
  real-cluster integration (AKS) for the K8sBackend and control plane.

## Workflow Visualization

```mermaid
flowchart TD
    Start(["User Request"])

    subgraph INCEPTION["INCEPTION PHASE"]
        WD["Workspace Detection<br/><b>COMPLETED</b>"]
        RE["Reverse Engineering<br/><b>SKIP</b>"]
        RA["Requirements Analysis<br/><b>COMPLETED</b>"]
        US["User Stories<br/><b>SKIP</b>"]
        WP["Workflow Planning<br/><b>EXECUTE</b>"]
        LG["Licensing Decision<br/><b>EXECUTE</b>"]
        AD["Application Design<br/><b>SKIP</b>"]
        UG["Units Generation<br/><b>SKIP</b>"]
    end

    subgraph CONSTRUCTION["CONSTRUCTION PHASE"]
        FD["Functional Design<br/><b>EXECUTE</b>"]
        NFRA["NFR Requirements<br/><b>EXECUTE</b>"]
        NFRD["NFR Design<br/><b>SKIP</b>"]
        ID["Infrastructure Design<br/><b>EXECUTE</b>"]
        CG["Code Generation<br/>(Planning + Generation)<br/><b>EXECUTE</b>"]
        BT["Build and Test<br/><b>EXECUTE</b>"]
    end

    subgraph OPERATIONS["OPERATIONS PHASE"]
        OPS["Operations<br/><b>PLACEHOLDER</b>"]
    end

    Start --> WD
    WD --> RA
    RA --> WP
    WP --> LG
    LG --> FD
    FD --> NFRA
    NFRA --> ID
    ID --> CG
    CG --> BT
    BT --> End(["Complete"])

    style WD fill:#4CAF50,stroke:#1B5E20,stroke-width:3px,color:#fff
    style RA fill:#4CAF50,stroke:#1B5E20,stroke-width:3px,color:#fff
    style WP fill:#4CAF50,stroke:#1B5E20,stroke-width:3px,color:#fff
    style LG fill:#4CAF50,stroke:#1B5E20,stroke-width:3px,color:#fff
    style FD fill:#FFA726,stroke:#E65100,stroke-width:3px,stroke-dasharray: 5 5,color:#000
    style NFRA fill:#FFA726,stroke:#E65100,stroke-width:3px,stroke-dasharray: 5 5,color:#000
    style ID fill:#FFA726,stroke:#E65100,stroke-width:3px,stroke-dasharray: 5 5,color:#000
    style CG fill:#4CAF50,stroke:#1B5E20,stroke-width:3px,color:#fff
    style BT fill:#4CAF50,stroke:#1B5E20,stroke-width:3px,color:#fff
    style RE fill:#BDBDBD,stroke:#424242,stroke-width:2px,stroke-dasharray: 5 5,color:#000
    style US fill:#BDBDBD,stroke:#424242,stroke-width:2px,stroke-dasharray: 5 5,color:#000
    style AD fill:#BDBDBD,stroke:#424242,stroke-width:2px,stroke-dasharray: 5 5,color:#000
    style UG fill:#BDBDBD,stroke:#424242,stroke-width:2px,stroke-dasharray: 5 5,color:#000
    style NFRD fill:#BDBDBD,stroke:#424242,stroke-width:2px,stroke-dasharray: 5 5,color:#000
    style OPS fill:#BDBDBD,stroke:#424242,stroke-width:2px,stroke-dasharray: 5 5,color:#000
    style Start fill:#CE93D8,stroke:#6A1B9A,stroke-width:3px,color:#000
    style End fill:#CE93D8,stroke:#6A1B9A,stroke-width:3px,color:#000

    linkStyle default stroke:#333,stroke-width:2px
```

### Text Alternative

```
Phase 1: INCEPTION
- Stage 1: Workspace Detection (COMPLETED)
- Stage 2: Reverse Engineering (SKIP - artifacts exist; plan 068 is the baseline)
- Stage 3: Requirements Analysis (COMPLETED)
- Stage 4: User Stories (SKIP)
- Stage 5: Workflow Planning (EXECUTE - this plan)
- Stage 5b: Licensing Decision (RESOLVED 2026-11-30: B, AGPLv3 + dual licensing)
- Stage 6: Application Design (SKIP)
- Stage 7: Units Generation (SKIP)

Phase 2: CONSTRUCTION (unit 6)
- Stage 1: Functional Design (EXECUTE - EXTSRF probes before approval)
- Stage 2: NFR Requirements (EXECUTE)
- Stage 3: NFR Design (SKIP - global precedent)
- Stage 4: Infrastructure Design (EXECUTE - Evidence-First Infrastructure)
- Stage 5: Code Generation (EXECUTE)
- Stage 6: Build and Test (EXECUTE)

Phase 3: OPERATIONS (PLACEHOLDER)
```

## Phases to Execute

###  INCEPTION PHASE

- [x] Workspace Detection (COMPLETED - 2026-11-30)
- [x] Reverse Engineering (SKIPPED)
  - **Rationale**: RE artifacts exist but predate the repo move; plan 068 plus
    docs/architecture.md serve as the current-state baseline (user accepted).
- [x] Requirements Analysis (COMPLETED - approved 2026-11-30)
- [ ] User Stories - SKIP
  - **Rationale**: internal tooling first slice (me + team, internal AKS, no billing);
    consistent with the original 2026-10-17 project decision. SaaS/enterprise personas
    are captured in the requirements (FR-6.1) and stay future work.
- [x] Execution Plan (COMPLETED - approved 2026-11-30)
- [x] Licensing Decision - RESOLVED 2026-11-30 (answer B: AGPLv3 + dual licensing;
  one codebase, build unchanged; LICENSE change lands with unit 6 construction)
  - **Rationale (recorded)**: user requirement: settle licensing before any construction,
    because one option is a repo split, and a split changes where unit 6 code lands.
    Decision recorded in the AI-DLC artifacts: unit-6-requirements.md FR-6.11,
    this plan, and the state file.
- [ ] Application Design - SKIP
  - **Rationale**: project-level Application Design exists from 2026-10-17; the
    brainstorm (068) already defines the new control-plane components at the direction
    level; per-unit Functional Design carries the detailed design (the units 3/5/12
    pattern).
- [ ] Units Generation - SKIP
  - **Rationale**: unit 6 already exists as a unit of work (re-entry); no decomposition
    needed.

###  CONSTRUCTION PHASE

- [ ] Functional Design - EXECUTE
  - **Rationale**: new business logic (K8sBackend mapping, control-plane run flow,
    viewer scoping, tenancy seam, worker re-adopt). EXTSRF probes (NFR-6.6) mandatory
    before FD approval.
- [ ] NFR Requirements - EXECUTE
  - **Rationale**: tech stack selection needed (kubernetes client library, API
    framework, cluster-mode secret provider), plus security/scaling/reliability NFRs.
- [ ] NFR Design - SKIP
  - **Rationale**: global skip precedent (original plan: no perf/HA work; container
    infra covered by Infrastructure Design). NFR patterns fold into FD and
    Infrastructure Design.
- [ ] Infrastructure Design - EXECUTE
  - **Rationale**: AKS cluster resources, namespaces, RBAC, NetworkPolicy, PVC, ingress,
    secret provider. Governed by the Evidence-First Infrastructure extension.
- [ ] Code Generation - EXECUTE (ALWAYS)
  - **Rationale**: implementation planning and code generation needed.
- [ ] Build and Test - EXECUTE (ALWAYS)
  - **Rationale**: build, test, and verification needed.

###  OPERATIONS PHASE

- [ ] Operations - PLACEHOLDER
  - **Rationale**: future deployment and monitoring workflows.

## Package Change Sequence (Brownfield Only)

Update sequence for the fabriek Python package (single package, new modules):

1. Sandbox interface extension - execution-provider contract (the seam; nothing else
   moves before it).
2. K8sBackend provider - new sandbox module (pod-per-step, mounts, NetworkPolicy, caps,
   provision pod, pod-tagged audit events).
3. Control plane - submission API, worker (HPA), run store as queue, retention job.
4. Cluster-mode secret provider - behind the existing SecretSpec seam.
5. Viz extension - landing page + viewer scoping (additive; local viz unchanged).
6. CLI additive subcommands - stepping stone: local CLI driving the remote cluster
   (backend + kubeconfig + RBAC) before the full control plane.
7. Fanout integration - plan-067 driver submits N runs to the control plane.
8. Deploy manifests and CI - kubernetes manifests for the control plane, RBAC,
   NetworkPolicy; integration test wiring.

- **Update Approach**: Sequential (each step builds on the seam).
- **Critical Path**: Sandbox interface -> K8sBackend -> control plane -> viz/CLI/fanout.
- **Coordination Points**: pipeline.yaml format frozen (NFR-6.1); GHCR digests shared
  (NFR-6.5); audit JSONL event shapes shared with the local mode.
- **Testing Checkpoints**: unit tests per step (interface-level fakes); real-cluster
  integration gate at Build and Test.

## Estimated Timeline

- **Total Phases**: 7 stages to execute (Licensing Decision, Functional Design,
  NFR Requirements, Infrastructure Design, Code Generation, Build and Test,
  plus this plan).
- **Estimated Duration**: multi-week; the largest unit of work in the project to date.
  No fixed date commitment; staged approvals at each gate.

## Success Criteria

- **Primary Goal**: first slice - a fabriek run executes end-to-end in AKS via the
  K8sBackend with remote viz and cloud-side commit, while the local Mac Docker path
  keeps working behind the same Sandbox interface.
- **Key Deliverables**: K8sBackend behind the Sandbox interface; control plane
  (submission API, workers, run store, central viz); tenancy seam (tenant id,
  namespace-per-tenant, per-tenant secrets) with one tenant built; viewer-identity seam
  in the viz; cluster-mode secret provider; plan-067 fanout integration; kubernetes
  manifests.
- **Quality Gates**: EXTSRF probes recorded and passed before FD approval; Evidence-First
  Infrastructure compliance in Infrastructure Design; TDD red-green-refactor throughout;
  full test suite green including tests/test_repo_ascii.py; real-cluster integration
  gate; local-mode regression (existing invocations unchanged).

- **Integration Testing**: local mode regression suite plus AKS end-to-end integration.
- **Operational Readiness**: monitoring, logging, alerting wiring for the control plane
  (deferred details go to Infrastructure Design).

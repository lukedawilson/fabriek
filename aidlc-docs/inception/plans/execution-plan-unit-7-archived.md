# Execution Plan - Unit 7 (Shared Core with a Local Backend Seam)

> **Status: APPROVED (2026-12-05T16:44:06Z).** User: "approved, continue to app design".
> **Amendment 2026-12-05:** Unit 7 now targets a v2 release. The v1
> zero-breaking-change constraint is withdrawn; the upgrade-compatibility gate
> is replaced by the v2 release gate in the requirements.

## Detailed Analysis Summary

### Transformation Scope (Brownfield)

- **Transformation Type**: Architectural refactor within the existing local
  execution path. This is not an additive feature and not a cloud/backend
  implementation.
- **Primary Changes**: Establish one shared orchestration authority, one
  internal backend contract and registry, one shared run model, one shared
  fanout model, and one shared view model. Move the existing Docker execution
  behind the backend contract without rewriting it. Add a test-only
  host-process backend that proves factory selection through the real shared
  orchestration.
- **Related Components**: Engine graph and stage dispatch, run/checkpoint
  state, Docker sandbox and egress paths, document loaders and agent loading,
  fanout parent/child launcher, local viz server and view projections, CLI
  wiring, reporting/history readers, and the test suites that pin current
  behavior.
- **Frozen Surfaces**: pipeline format, CLI invocations and exit codes, console
  output contracts, local fanout UX and protocol, graph/stage/fanout/history
  UI, SQLite run state and loop checkpoints, environment and secret handling,
  and all existing safety boundaries.

### Change Impact Assessment

- **User-facing changes**: No. Local behavior, output, and UI are
  behavior-preserving. Backend selection is internal and additive.
- **Structural changes**: Yes. Internal ownership moves from ad hoc engine,
  Docker, fanout, and viz paths into shared contracts and models with an
  enforceable dependency direction.
- **Data model changes**: No persistence change. The shared run model must
  serialize to and from the existing checkpoint and run-history shapes without
  loss. No schema migration is permitted.
- **API changes**: No external API. Internal backend and model contracts are
  introduced or clarified. The pipeline and CLI are unchanged.
- **NFR impact**: Positive for maintainability and testability. No new network
  hop, daemon, runtime dependency, credential surface, or performance target.
  Existing correctness, security, and recovery guarantees must remain
  equivalent.

### Component Relationships

- **Primary Components**: Shared orchestration and lifecycle, shared run model,
  backend contract and registry, shared fanout model, shared view model.
- **Shared Components**: Pipeline/config loading, document loaders, agent
  loading, stage nodes and routing, secret resolution and redaction, verdicts,
  artifact capture, audit events, and git/worktree mechanics.
- **Dependent Components**: Docker backend, CLI entry point, local fanout
  launcher, local viz server, run-history/reporting readers, and the test-only
  host backend.
- **Supporting Components**: Existing CI and release gates, dependency/import
  guard tests, property-based model tests, Docker integration tests, and the
  real local end-to-end test.

### Risk Assessment

- **Risk Level**: High. The refactor touches central, heavily tested modules and
  changes internal ownership across the whole local path, with no v1
  compatibility requirement.
- **Rollback Complexity**: Moderate. There is no data migration or deployment,
  and the existing release/version process is the rollback path; however a broad
  internal refactor is harder to partially revert than an isolated feature.
- **Testing Complexity**: Complex. The proof requires the full existing suite,
  Docker integration, a real Docker plus real LLM end-to-end journey, import-
  direction guards, property-based model checks, and the v2 release gate.

## Workflow Visualization

```mermaid
flowchart TD
    Start(["Unit 7 request"])

    subgraph INCEPTION["INCEPTION PHASE"]
        WD["Workspace Detection<br/><b>COMPLETED</b>"]
        RE["Reverse Engineering<br/><b>STALE CONTEXT</b>"]
        RA["Requirements Analysis<br/><b>COMPLETED</b>"]
        US["User Stories<br/><b>SKIP</b>"]
        WP["Workflow Planning<br/><b>EXECUTE</b>"]
        AD["Application Design<br/><b>EXECUTE</b>"]
        UG["Units Generation<br/><b>SKIP</b>"]
    end

    subgraph CONSTRUCTION["CONSTRUCTION PHASE"]
        FD["Functional Design<br/><b>EXECUTE</b>"]
        NFRA["NFR Requirements<br/><b>EXECUTE</b>"]
        NFRD["NFR Design<br/><b>SKIP</b>"]
        ID["Infrastructure Design<br/><b>SKIP</b>"]
        CG["Code Generation<br/><b>EXECUTE</b>"]
        BT["Build and Test<br/><b>EXECUTE</b>"]
    end

    subgraph OPERATIONS["OPERATIONS PHASE"]
        OPS["Operations<br/><b>PLACEHOLDER</b>"]
    end

    Start --> WD --> RA --> WP --> AD --> FD --> NFRA --> CG --> BT --> End(["Complete"])

    style WD fill:#4CAF50,stroke:#1B5E20,stroke-width:3px,color:#fff
    style RA fill:#4CAF50,stroke:#1B5E20,stroke-width:3px,color:#fff
    style WP fill:#4CAF50,stroke:#1B5E20,stroke-width:3px,color:#fff
    style CG fill:#4CAF50,stroke:#1B5E20,stroke-width:3px,color:#fff
    style BT fill:#4CAF50,stroke:#1B5E20,stroke-width:3px,color:#fff
    style US fill:#BDBDBD,stroke:#424242,stroke-width:2px,stroke-dasharray: 5 5,color:#000
    style UG fill:#BDBDBD,stroke:#424242,stroke-width:2px,stroke-dasharray: 5 5,color:#000
    style NFRD fill:#BDBDBD,stroke:#424242,stroke-width:2px,stroke-dasharray: 5 5,color:#000
    style ID fill:#BDBDBD,stroke:#424242,stroke-width:2px,stroke-dasharray: 5 5,color:#000
    style RE fill:#BDBDBD,stroke:#424242,stroke-width:2px,stroke-dasharray: 5 5,color:#000
    style OPS fill:#BDBDBD,stroke:#424242,stroke-width:2px,stroke-dasharray: 5 5,color:#000
    style AD fill:#FFA726,stroke:#E65100,stroke-width:3px,stroke-dasharray: 5 5,color:#000
    style FD fill:#FFA726,stroke:#E65100,stroke-width:3px,stroke-dasharray: 5 5,color:#000
    style NFRA fill:#FFA726,stroke:#E65100,stroke-width:3px,stroke-dasharray: 5 5,color:#000
    style Start fill:#CE93D8,stroke:#6A1B9A,stroke-width:3px,color:#000
    style End fill:#CE93D8,stroke:#6A1B9A,stroke-width:3px,color:#000

    linkStyle default stroke:#333,stroke-width:2px
```

Text alternative: after requirements, Application Design executes, then
Functional Design and NFR Requirements, then Code Generation and Build and
Test. User Stories, Units Generation, NFR Design, and Infrastructure Design are
skipped. Operations remains a placeholder. Reverse-engineering artifacts exist
but predate the repository move, so the current repository and requirements are
the authoritative baseline.

## Phases to Execute

### INCEPTION PHASE

- [x] Workspace Detection (COMPLETED)
- [x] Reverse Engineering (COMPLETED; artifacts are stale for current paths and
  omit recent work, so they are supporting context only)
- [x] Requirements Analysis (COMPLETED; approved 2026-12-05T16:40:20Z)
- [x] User Stories - SKIP
  - **Rationale**: Internal architecture refactor with no new user-facing
    capability, one operator, and no new personas. Requirements carry the
    observable compatibility contract.
- [x] Workflow Planning (IN PROGRESS - this document)
- [ ] Application Design - EXECUTE
  - **Rationale**: New internal contracts and module boundaries need component,
    method, dependency, and orchestration definition before construction.
    Existing Application Design predates the shared-core/backend seam.
- [ ] Units Generation - SKIP
  - **Rationale**: Unit 7 is already one user-defined unit of work. The
    decomposition that matters is the implementation slice order, which belongs
    in the Functional Design and Code Generation plan. No new deployable
    services, data models, or packages are introduced.

### CONSTRUCTION PHASE

- [ ] Functional Design - EXECUTE
  - **Rationale**: The shared run, fanout, and view models, backend contract
    lifecycle, registry behavior, state transitions, cancellation path, and
    property-based invariants need exact definition before code.
- [ ] NFR Requirements - EXECUTE
  - **Rationale**: Resolve the internal async contract shape and compatibility
    strategy, dependency/import guard mechanism, property-based test generators,
    observability compatibility, and v2 release verification details.
- [ ] NFR Design - SKIP
  - **Rationale**: Project precedent. There is no new performance, HA, or
    deployment design. NFR patterns are folded into Functional Design and NFR
    Requirements.
- [ ] Infrastructure Design - SKIP
  - **Rationale**: No new infrastructure, deployment target, credential path,
    storage, or network surface. The existing Docker runtime and local files are
    unchanged. Evidence-First Infrastructure therefore has no new artifact.
- [ ] Code Generation - EXECUTE (ALWAYS)
  - **Rationale**: Refactor implementation, tests, and docs are required.
- [ ] Build and Test - EXECUTE (ALWAYS)
  - **Rationale**: Full regression, Docker integration, end-to-end, upgrade, and
    property-based gates are required.

### OPERATIONS PHASE

- [ ] Operations - PLACEHOLDER
  - **Rationale**: No hosted service or new operational surface. Future cloud
    operations belong to unit 15.

## Module Change Sequence (Brownfield, Single Distribution)

- **Update Approach**: Sequential. Each slice keeps the suite green and leaves a
  runnable product.
- **Critical Path**: Value types and contracts -> shared run model -> backend
  registry and Docker adapter -> orchestration unification -> fanout and view
  projections -> v2 cleanup and release gate.
- **Coordination Points**: Pipeline/CLI/UI contracts are frozen; checkpoint and
  run-history shapes are frozen; safety and egress behavior is frozen; public
  plugin API and Kubernetes are explicitly out of scope.
- **Testing Checkpoints**: Every slice runs its focused suites plus the relevant
  regression suites; the final gate runs the full non-Docker suite, Docker
  integration suite, real Docker plus real LLM end-to-end test, import-direction
  guards, property-based tests, and the v2 release gate.

Proposed module sequence:

1. Define shared value types and the internal backend contract without moving
   existing behavior.
2. Introduce the shared run model and prove lossless projection to and from the
   existing checkpoint/history shapes.
3. Add the backend registry and move Docker behind the contract; add the
   test-only host backend and factory-selection proof.
4. Consolidate all local step kinds onto shared stage dispatch and the backend
   contract.
5. Move fanout state and row aggregation onto the shared fanout model while
   retaining the local parent/child launcher and in-memory lifecycle.
6. Move local viz and history data access onto the shared view model without
   changing markup or endpoints.
7. Remove obsolete duplicate paths, add dependency guard tests, update
   architecture docs, and run the complete release gate.

## Estimated Timeline

- **Total Phases**: Five stages execute after Workflow Planning: Application
  Design, Functional Design, NFR Requirements, Code Generation, Build and Test.
- **Complexity**: Medium-high. No calendar estimate is recorded because delivery
  is agent-assisted and each stage has an explicit approval gate.

## Success Criteria

- **Primary Goal**: One shared local core with an enforceable backend seam;
  Docker remains the only supported production backend; the test-only host
  backend proves the seam through real orchestration.
- **Key Deliverables**: Internal backend contract and registry; Docker adapter;
  shared orchestration authority; shared run, fanout, and view models; retained
  local fanout/viz; dependency guard tests; property-based model tests; updated
  architecture and AI-DLC docs.
- **Quality Gates**: Full suite green without test weakening; Docker-marked tests
  green; real Docker plus real LLM end-to-end green; v2 release acceptance
  checks pass; data preservation checks match the Functional Design decision;
  import-direction guards pass; no new runtime dependency; repository ASCII and
  em-dash checks pass.
- **Integration Testing**: Existing local pipeline, fanout, live graph, and
  history journeys, plus the new host-backend seam proof and the Docker
  production-backend regression.
- **Operational Readiness**: N/A. Unit 7 adds no deployed service or new
  operational surface.

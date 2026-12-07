# Execution Plan - Unit 16 (Meta-loop: Fanout Step Type)

> **Status: APPROVED (2026-12-07T18:28:25Z). User: "approve and continue".**
> Unit 16 requirements approved at `2026-12-07T17:48:05Z`.
> Target is v3.0: one workflow type, `pipeline.yaml`, with `fanout` as a step
> type. The old `repos:` manifest, `fabriek fanout <manifest>` command, and
> separate fanout orchestrator modules are removed.

## Detailed Analysis Summary

### Transformation Scope (Brownfield)

- **Transformation Type**: Architectural transformation of fanout orchestration
  and the pipeline step model. It is a deliberate breaking change, not a new
  external distribution or deployment target.
- **Primary Changes**: Add `fanout` as a step type in `StepConfig`; implement
  one host-side orchestration path for in-repo and cross-repo child runs; run
  each child pipeline in its own worktree; compute one aggregate verdict; use
  normal step output for the report; inherit the parent backend; call the
  pre-host-action export hook before host-side reads; remove the separate
  manifest, CLI command, and the two old process orchestrators; update docs and
  tests.
- **Related Components**: `core/config.py` step schema; `core/fanout` aggregate
  and launcher seam; `core/orchestration/step_executor.py`; `engine/graph.py`;
  `engine/stages.py`; `engine/cli.py`; the fanout progress and landing-page
  code; reporting and viz; worktree and token helpers; public docs; unit,
  integration, and QA test suites.
- **Frozen Surfaces**: The existing `agent`, `action`, `command`, and
  `brief_inputs` step semantics; the run record and checkpoint format; Docker as
  the default backend; the historical `fabriek report` browser; public plugin
  contracts. No nested fanout, no fanout-level resume, no concurrency cap, no
  push, merge, rebase, or landing, no parent secret forwarding, and no new
  dashboard or status UI.

### Change Impact Assessment

- **User-facing changes**: Yes. The CLI and pipeline schema break deliberately.
  `fabriek <pipeline>` runs the pipeline once; a `fanout` step triggers fanout.
  The old `fabriek fanout <manifest>` command and the `repos:` manifest are
  removed and produce a migration error. Pipelines without a fanout step behave
  as ordinary single runs.
- **Structural changes**: Yes. Two process orchestrators and their duplicate
  pumps, signal handlers, tables, aggregates, and progress models are removed.
  One launcher seam and one execution path replace them. Thin adapters and
  compatibility wrappers are not acceptable.
- **Data model changes**: The step schema gains the `fanout` type. The parent
  run record gains an ordinary step attempt for the fanout step. There is no
  run-store schema change and no special fanout run record.
- **API changes**: Pipeline schema and CLI. The internal launcher seam is
  extended for real orchestration. The public plugin contract is unchanged,
  except that the existing `before_host_action` export hook is called before the
  fanout step reads the parent repository.
- **NFR impact**: Positive for maintainability because one path replaces two
  forks. New obligations are cancellation ownership, remote workspace export,
  child environment scrubbing, aggregate correctness, breaking-change
  communication, and tests that prove the old modules are gone.

### Prerequisites

- `planning-docs/091-pre-host-action-backend-export.md` is implemented. The
  `Runtime.before_host_action` call is wired in `engine/stages.py` and
  `engine/graph.py`, and `LiveBackendSession.before_host_action` exists in
  `engine/compose.py`. A backend that cannot export fails loudly before the
  fanout step reads the workspace.
- The existing token-bound child protocol, worktree planner, aggregate model,
  and report row model are available for reuse.
- Functional Design must pin the exact accepted `fanout` field set, the nesting
  of its configuration, the launcher interface, the node behavior, and the
  cutover order.
- Unit 15 is independent. Unit 16 does not depend on the Kubernetes plugin.

### Component Relationships

- **Primary Components**: `StepConfig` and its validator; the `core/fanout`
  entry and aggregate model; the launcher seam; the fanout step node; the single
  engine execution module that plans worktrees, builds child argv and
  environment, pumps token lines, and cancels children; CLI dispatch; docs;
  tests.
- **Shared Components**: The run and checkpoint model, step executor and
  routing, `before_host_action`, the commit action, worktree helpers, reporting,
  viz, and history.
- **Dependent Components**: Git repositories and worktrees, child `fabriek`
  processes, the selected backend and its workspace export, and the viewer or
  history server owned by the parent run.
- **Removed Components**: `engine/fanout.py` and `engine/repo_fanout.py` are
  removed, not adapted. Their reusable pure components move into the one path.
  The old fanout landing page and duplicate progress model are removed or
  reduced to reusable pure pieces only; the parent graph and normal step output
  are the aggregate surface.
- **Supporting Components**: Unit and integration tests for schema, planning,
  child protocol, aggregate, cancellation, backend mismatch, remote export, and
  migration errors; the QA matrix; ASCII and docs checks.

### Risk Assessment

- **Risk Level**: High. The unit changes the step schema, CLI, process
  orchestration, worktree ownership, cancellation, backend interaction, docs,
  and most fanout tests at once.
- **Rollback Complexity**: Difficult for operators because the change is
  deliberately breaking. Code rollback is a release revert, but v2 pipeline
  files and the v2 manifest are not compatible with v3.
- **Testing Complexity**: Complex. Tests must cover in-repo and cross-repo
  entries, different child pipelines, `runs`, worktree conflicts, token-bound
  outcomes, missing tokens, aggregate failure, backend mismatch, remote export,
  cancellation, nested fanout refusal, migration errors, and the absence of the
  old modules.

## Workflow Visualization

```mermaid
flowchart TD
    Start(["Unit 16 request"])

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
        ID["Infrastructure Design<br/><b>SKIP</b>"]
        CG["Code Generation<br/><b>EXECUTE</b>"]
        FD --> KID --> NFR --> NFRD --> ID --> CG
    end

    subgraph BUILD["BUILD AND TEST PHASE"]
        BT["Build and Test<br/><b>EXECUTE</b>"]
    end

    CG --> BT
    BT --> End(["Complete"])

    style REQ fill:#4CAF50,stroke:#1B5E20,stroke-width:3px,color:#fff
    style WP fill:#FFA726,stroke:#E65100,stroke-width:3px,color:#000
    style AD fill:#FFA726,stroke:#E65100,stroke-width:3px,color:#000
    style FD fill:#FFA726,stroke:#E65100,stroke-width:3px,color:#000
    style KID fill:#FFA726,stroke:#E65100,stroke-width:3px,color:#000
    style NFR fill:#FFA726,stroke:#E65100,stroke-width:3px,color:#000
    style CG fill:#FFA726,stroke:#E65100,stroke-width:3px,color:#000
    style BT fill:#FFA726,stroke:#E65100,stroke-width:3px,color:#000
    style US fill:#BDBDBD,stroke:#424242,stroke-width:2px,stroke-dasharray: 5 5,color:#000
    style UG fill:#BDBDBD,stroke:#424242,stroke-width:2px,stroke-dasharray: 5 5,color:#000
    style NFRD fill:#BDBDBD,stroke:#424242,stroke-width:2px,stroke-dasharray: 5 5,color:#000
    style ID fill:#BDBDBD,stroke:#424242,stroke-width:2px,stroke-dasharray: 5 5,color:#000
    style Start fill:#CE93D8,stroke:#6A1B9A,stroke-width:3px,color:#000
    style End fill:#CE93D8,stroke:#6A1B9A,stroke-width:3px,color:#000

    linkStyle default stroke:#333,stroke-width:2px
```

## Phases to Execute

### INCEPTION PHASE

- [x] Workspace Detection (COMPLETED)
- [x] Reverse Engineering (COMPLETED)
  - **Rationale**: The intent document and requirements already record the
    current code paths, module duplication, and execution semantics.
- [x] Requirements Analysis (COMPLETED)
  - **Rationale**: Unit-16 requirements approved 2026-12-07T17:48:05Z.
- [ ] User Stories (SKIP)
  - **Rationale**: Internal architecture and developer-facing CLI change. There
    are no new personas or user-experience flows that need stories. The
    requirements doc carries the acceptance criteria.
- [x] Execution Plan (THIS DOCUMENT)
- [ ] Application Design (EXECUTE)
  - **Rationale**: A new step type, a launcher seam, a single execution module,
    cancellation ownership, and the cutover from two orchestrators require
    component boundaries, methods, and dependency design.
- [ ] Units Generation (SKIP)
  - **Rationale**: Unit 16 is already one defined unit. Implementation slices
    belong in the code-generation plan, following the unit-7 precedent.

### CONSTRUCTION PHASE

- [ ] Functional Design (EXECUTE)
  - **Rationale**: The exact `fanout` schema, node behavior, launcher interface,
    child environment, aggregate and verdict mapping, report output, worktree
    rules, cancellation, resume behavior, and cutover order need a precise
    design before code.
- [ ] Keep it DRY (EXECUTE, ALWAYS)
  - **Rationale**: Reuse inventory and deletion decisions are required before
    NFR Requirements and Code Generation. The old orchestrators must be removed,
    not adapted.
- [ ] NFR Requirements (EXECUTE)
  - **Rationale**: Security, reliability, observability, maintainability, and
    breaking-change obligations need explicit verification criteria.
- [ ] NFR Design (SKIP)
  - **Rationale**: No separate performance or high-availability design. The NFR
    mechanisms are covered by Functional Design and NFR Requirements, following
    the project precedent.
- [ ] Infrastructure Design (SKIP)
  - **Rationale**: No new deployment target, infrastructure, or cluster
    resource. The remote backend export is an existing contract call.
- [ ] Code Generation (EXECUTE, ALWAYS)
  - **Rationale**: Implementation planning and code generation are required.
- [ ] Build and Test (EXECUTE, ALWAYS)
  - **Rationale**: Build, test, and integration verification are required.

### OPERATIONS PHASE

- [ ] Operations (PLACEHOLDER)
  - **Rationale**: Future deployment and monitoring workflows.

## Package Change Sequence (Brownfield)

1. **Step schema**: Add `fanout` to `StepConfig`, the step kind, strict field
   validation, and pre-launch validation errors.
2. **Core fanout model and launcher seam**: Define the one entry model,
   aggregate, and launcher interface used by the step. Reuse the existing pure
   aggregate and row models where they fit.
3. **Orchestration node**: Add the fanout node to graph build and the recorded
   step path; wire `Runtime.before_host_action` before the host-side read.
4. **Single execution path**: Implement worktree planning, child argv and
   environment, token pumping, row collection, cancellation, and aggregate
   verdict in one module. In-repo and cross-repo cases differ only in resolved
   child pipeline paths.
5. **CLI and migration error**: Make `fabriek <pipeline>` the only workflow
   entry point. Remove the manifest command and emit a clear migration error
   naming the fanout step type.
6. **Cutover and deletion**: Switch all call sites to the new path, prove the
   old entry points are unreachable, then delete `engine/fanout.py` and
   `engine/repo_fanout.py`. Move reusable pure components before deletion. Do
   not leave adapters, shims, or wrappers.
7. **Docs**: Update `docs/cli.md` and `docs/pipeline.md` for the one workflow
   type, the fanout step type, child pipeline references, `runs`, worktrees,
   aggregate verdict, report semantics, backend inheritance, remote export, and
   the removed manifest.
8. **Tests**: Replace old fanout test assumptions with schema, planning, child
   protocol, aggregate, cancellation, remote export, migration, and
   no-old-entry-point coverage. Update the QA matrix for the cross-repo QA use
   case.

## Estimated Timeline

- **Total Executing Stages**: 6 (Application Design, Functional Design, Keep it
  DRY, NFR Requirements, Code Generation, and Build and Test).
- **Estimated Duration**: Not fixed. The package sequence and code-generation
  plan control the cutover. The breaking-change and deletion steps are the
  schedule risk.

## Success Criteria

- **Primary Goal**: One `fanout` step type and one execution path replace the
  two fanout orchestrators, the `repos:` manifest, and the separate fanout CLI.
  Cross-repo QA runs as an ordinary pipeline with a fanout step.
- **Key Deliverables**: Approved Application Design, Functional Design, Keep it
  DRY inventory, NFR Requirements, code-generation plan, implementation, updated
  docs, and passing tests.
- **Quality Gates**: All 37 functional requirements and 15 non-functional
  requirements are covered; `engine/fanout.py` and `engine/repo_fanout.py` are
  deleted; no adapter, shim, or wrapper keeps them alive; no second
  orchestration path; ASCII-only files; no consumer names; no `rerun_on_resume`
  added to `fabriek/pipeline.yaml` before the installed engine understands it;
  the cross-repo QA use case passes.

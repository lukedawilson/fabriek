# Unit-16 Requirements - Meta-loop for In-Repo and Cross-Repo Fanout

> **Status: REQUIREMENTS APPROVED (2026-12-07T17:48:05Z). User: "3" (Approve & Continue).**
> Target is v3.0. The v2 fanout manifest, the separate `fabriek fanout`
> command, and the old per-source fanout invocation are removed. This is a
> deliberate breaking change. The answer record is
> `aidlc-docs/inception/requirements/unit-16-requirement-verification-questions.md`.

## Intent Analysis Summary

**User request:** "unit intent: a meta-loop for in-repo and cross-repo fanout"

**Supporting user direction:**
- "Use-case: run a cross-repo QA step"
- "For now, no need to support loops, can be success/fail + report"
- "But if we can re-use components and we get loops for free, then great"
- "Instead of a new mode, I'd extend fanout (or rather rename/repurpose it)"
- "This is definitely v3.0 stuff, so no need to preserve backwards compatibility"
- "There should be no separate fanout concept, only one workflow type"
- "So probably manifest would disappear, you'd just have pipeline.yaml, maybe with an ability to reference other pipeline.yaml files for fanout steps"
- "Implementing this should both simplify and generalise the code, collapsing multiple forks into one path"
- "If it doesn't, the design is broken"
- "In the ubiquitous language, fanout just becomes a step type"

**Request type:** A v3.0 pipeline model and CLI change. A fanout becomes a step
type in the one workflow type, `pipeline.yaml`. The step references child
pipeline files and declares its entries inline. The separate `repos:` fanout
manifest and the separate `fabriek fanout <manifest>` command are removed. The
first use case is a cross-repo QA step that returns one aggregate verdict and a
report.

**Scope estimate:** Large. The unit changes the step schema, the CLI dispatch,
the fanout execution model, worktree and child-process ownership, the aggregate
verdict, the report surface, backend inheritance, remote-workspace export,
cancellation, documentation, and most fanout tests. It unifies the in-repo and
cross-repo orchestration paths rather than adding a second orchestrator.

**Complexity estimate:** High. The fanout step runs inside a checkpointed
parent run while spawning independent child runs in separate worktrees. It must
preserve the existing token-bound child protocol, aggregate rule, worktree
ownership rules, backend constraints, and cancellation behavior, while removing
the old manifest and CLI model and without installing a second set of process
signal handlers or a second landing page.

**Design acceptance criterion:** Implementing this unit shall simplify and
generalize the code by collapsing multiple forks into one path. The fanout step
shall become the single orchestration entry point for in-repo and cross-repo
fanout; those cases shall differ only in resolved child pipeline paths. The
existing in-repo and cross-repo orchestrator modules, their duplicate stream
pumps, signal handlers, tables, aggregates, and progress models shall be
removed. Their reusable pure components shall be moved into the one path; thin
adapters that keep the old modules as entry points are an architectural smell
and are not acceptable. If the implementation cannot remove an old fork, the
design is broken and must be revised before construction.

## Ubiquitous Language

- **Fanout:** a step type in `pipeline.yaml`, alongside `agent`, `action`,
  `command`, and `brief_inputs`. A "fanout step" in this document means a step
  whose body is `fanout`. Fanout is not a mode, command, manifest, or separate
  orchestration layer.
- **Parent pipeline:** the pipeline that contains the fanout step.
- **Child pipeline:** a complete `pipeline.yaml` referenced by a fanout entry
  and run once per entry.
- **Entry:** one child pipeline run for one repo and source, with its own
  worktree and branch.
- **Aggregate verdict:** the pass or fail result of one fanout step, computed
  from every entry.
- **Report:** the normal step output produced by the fanout step; there is no
  special report type.
- **Meta-loop:** an ordinary pipeline pattern in which a fanout step returns an
  aggregate verdict and graph routing can re-enter an earlier step. It is not a
  separate workflow type or scheduler.

## Verification Question Decisions

| Question | Answer | Decision |
| --- | --- | --- |
| Q1 CLI surface | A | `fabriek <pipeline>` runs the pipeline once. The old `fabriek fanout <manifest>` command, the `repos:` manifest, and the old per-source fanout invocation are removed. A fanout step declares its entries inline. |
| Q2 Entry shape | A | The fanout step has a `pipelines:` list. Each item has `pipeline` plus optional `runs`. The pipeline path resolves the repo and worktree root. There is no separate entries block. |
| Q3 Child pipeline granularity | A | Each child spec carries its own `pipeline:` reference. Different child specs may reference different pipeline files. Runs within one child spec share that child pipeline. |
| Q4 Child pipeline scope | A | The referenced pipeline is a complete workflow run once per entry, with its own steps, extensions, state, and run record. |
| Q5 Fanout step fields | A | The step body is a mapping with a `pipelines` list. Each child spec supports `pipeline` and `runs`. The step supports `base_ref`, `worktree_root`, `worktree_prefix`, `env`, and the routing fields, with the Q6 correction below. |
| Q6 Report contract | Other | There is no special report contract. The fanout step is a normal step and uses the normal `produces` or `artifact` + `verdicts` output semantics. No special `report` field, JSON summary, or run-record contract is added. |
| Q7 Verdict mapping | A | Pass only when the existing aggregate rule passes. Every other case is fail and routes to `on_fail`. |
| Q8 Aggregate page | A | No separate fanout landing page. The parent graph shows the fanout step; the report is the aggregate surface; child runs keep their own graph pages. |
| Q9 Backend selection | A | The fanout step uses the parent run's backend selection for every child and rejects a child pipeline that selects a different backend. |
| Q10 V1 boundaries | A | Multiple sequential fanout steps are allowed. Nested fanout is not allowed, because it adds significant complexity. No fanout-level resume, no concurrency cap, and no push, merge, rebase, or landing. |
| Q11 Remote backend | B | Plan 091 is implemented. The `before_host_action` export hook exists. The fanout step must call it before reading the parent repository, so remote backends with `workspace_export` work. A backend that cannot export fails loudly. |

## Functional Requirements

### One workflow type and CLI surface

- **FR-16.1** `pipeline.yaml` shall be the only workflow document type. The
  `repos:` fanout manifest shall be removed. The separate `fabriek fanout
  <manifest>` command and the old per-source fanout invocation shall be
  removed. `fabriek <pipeline>` shall run the named pipeline once. v3.0 may
  break the old CLI, the old manifest, and the old fanout behavior.
- **FR-16.2** Fan-out shall be explicit. A pipeline shall fan out only when it
  contains a fanout step. A pipeline without a fanout step shall run once.
  Multiple source-selection flags shall not trigger implicit fanout; they shall
  be handled under normal single-run validation and may be rejected when the
  pipeline accepts only one source. The old implicit per-source fanout shall not
  remain.
- **FR-16.3** Invoking the removed `fabriek fanout` command shall fail loudly
  with a migration message that names the fanout step. It shall not be treated
  as a compatibility alias and shall not silently run a pipeline.
- **FR-16.4** The old `repos:` manifest shall not be read, and no new manifest
  shall replace it. A manifest-shaped document passed as a pipeline shall fail
  schema validation with a clear error. The old `.fanout.yaml` file is
  obsolete.

### Fanout step schema and child references

- **FR-16.5** `StepConfig` shall gain `fanout` as a fifth step type. Exactly
  one of `agent`, `action`, `command`, `brief_inputs`, or `fanout` shall be
  set. The step `kind` shall return `fanout` for this type.
- **FR-16.6** The `fanout` body shall be a mapping with a required, non-empty
  `pipelines` list. Each list item is a child pipeline spec with a required
  non-empty `pipeline` string and an optional `runs` list. `runs` shall be a
  non-empty list of one-key mappings from a loader flag to a scalar string.
  An absent `runs` means the child pipeline's default source. An empty `runs`
  list is invalid. There is no separate `entries:` block and no `repos:` field.
- **FR-16.7** Child pipeline references shall resolve relative to the parent
  pipeline file's directory, with `~` and `${VAR}` expansion. The resolved path
  shall exist, be inside a git worktree root, be tracked in that repo's base
  commit, and be a pipeline file. The resolved file shall determine the child
  repo root and the default worktree root. A path that does not resolve to a
  git worktree root shall fail loudly. There is no auto-discovery and no
  automatic sibling mount.
- **FR-16.8** Each child spec shall carry one child pipeline. Different child
  specs may reference different pipeline files. A child spec with multiple
  `runs` shall run the same child pipeline once per run. The child pipeline
  shall be a complete workflow with its own steps, extensions, state, and run
  record. It shall not be inlined into the parent and shall not be treated as a
  single step.
- **FR-16.9** The step shall validate every child spec and child pipeline
  before creating any worktree or spawning any child. Validation shall cover:
  non-empty `pipelines`; valid resolved paths; the child pipeline is tracked in
  the base commit and inside its repo; the child pipeline contains no fanout
  step; the child backend matches the parent or is absent; `runs` keys are
  valid; entry keys are unique; effective worktree prefixes and branch names
  are unique. Any validation failure shall abort the whole step loudly before
  launch. No partial fanout shall start.
- **FR-16.10** The fanout step shall accept `name`, `fanout` (with `pipelines`,
  optional `base_ref`, `worktree_root`, `worktree_prefix`, and `env`), normal
  output fields (`produces`, or `artifact` + `verdicts`), and the routing
  fields `on_pass`, `on_fail`, `on_unverifiable`, and `on_env`. It shall reject
  fields that belong to other step kinds and have no fanout meaning, including
  `agent`, `command`, `action`, `brief_inputs`, `params`, `mounts`, `secrets`,
  `network`, `egress`, `setup`, `timeout`, `companions`, `rerun_on_resume`,
  `max_iterations`, `terminal_timeout`, `finalize_nudge_turns`, `llm`,
  `custom_prompt`, `reasoning_effort`, and `forbidden_commands`. There is no
  `report` field. Functional Design shall pin the exact accepted field set and
  the nesting of the fanout configuration fields; an unknown or irrelevant
  field fails loudly.
- **FR-16.11** `base_ref` shall default to `HEAD` and apply to every child
  repo. It shall be resolved in each child repo before any worktree is created;
  an unresolvable ref fails loudly. `worktree_root` shall override the default
  child repo parent and must be a writable directory path. `worktree_prefix`
  shall namespace child worktree and branch names, must be a safe slug, and
  must produce unique names. `env` shall apply to every child process, with a
  null value inheriting the host value. The parent shall not forward its
  resolved secrets.
- **FR-16.12** `runs` entries shall use the existing loader flag ownership and
  validation. Unknown keys, orchestration-only keys, duplicate loader keys
  within one run, non-scalar values, and empty `runs` lists shall fail loudly
  before launch. The child invocation shall be a normal `fabriek
  <child-pipeline> <run flags>` with the parent backend and base ref. The
  parent shall not import child extension code.

### Planning, worktrees, and child execution

- **FR-16.13** The fanout step shall run from the parent run's repository
  context. It shall resolve each child repo root from the child pipeline path,
  not from the parent worktree root, and shall not create child worktrees under
  the parent worktree by default. If the parent repo root is itself a fanout
  child worktree, the step shall refuse to run because nested fanout is not
  supported in v1.
- **FR-16.14** For each entry, the step shall create one independent worktree
  and branch in the child repo. The worktree root shall default to the child
  repo root's parent. The branch shall be `loop/fanout/<slug>` or
  `loop/fanout/<prefix>@<slug>` when a prefix applies. The existing worktree
  planning, creation, and ownership rules shall be reused. The step shall never
  auto-move, auto-remove, or delete a worktree or branch, and shall never check
  out a branch owned by another worktree. Conflicts shall fail loudly with
  operator instructions.
- **FR-16.15** All worktrees shall be created before any child is spawned. A
  worktree creation failure shall mark that entry SKIPPED and fail the fanout;
  independent entries may still run. Entry planning and report rows shall have
  a stable, deterministic order.
- **FR-16.16** Each child shall be a stock `python -P -m fabriek
  <child-pipeline> ...` process with cwd set to the child worktree. The step
  shall provide a fresh child environment, a token-bound outcome environment,
  fanout metadata, and the parent backend selection. The parent shall strip
  `PARENT_TOKEN_ENV` and `RUNS_ENV` from the child environment. The child
  process shall run the child pipeline once in place because `TOKEN_ENV` is
  set, not as a nested fanout.
- **FR-16.17** Child completion shall be detected from the exact token-bound
  machine line `FABRIEK_FANOUT_OUTCOME:<token>:SUCCESS|FAILURE`. The token
  line shall be authoritative. A child that terminates without the line shall
  be a failure, even if its exit code is 0. A child with a live viz server may
  stay alive after completion; the step shall stop reading its stream at the
  outcome line. The child exit code and failure tail shall be recorded for
  diagnostics, not used as the verdict.
- **FR-16.18** Child stdout and stderr shall be streamed with a stable entry
  prefix. The step shall capture the child viz URL when present and include it
  in the report. The step shall not start a landing page, history server, or
  browser.
- **FR-16.19** The step shall aggregate entries across all child specs. The
  step shall pass only when every child spec resolved to a repo, every repo has
  at least one entry, and every entry is PASSED. Empty fanout, zero entries,
  SKIPPED, ABORTED, FAILED, a missing outcome, an invalid child pipeline, a
  worktree failure, a spawn failure, a backend mismatch, or an export failure
  shall be a failure. Every non-pass outcome shall map to FAILED and route to
  `on_fail`; v1 shall not emit UNVERIFIABLE for fanout outcomes.
- **FR-16.20** One entry failure shall not cancel sibling entries. The step
  shall wait for all children and return the aggregate. Only parent
  cancellation or interruption shall stop the fanout.
- **FR-16.21** The step shall write an aggregate report that lists every entry:
  child spec, repo display name, source or run selector, branch, state,
  duration or age, viz URL when available, and failure detail. The report shall
  be available to later steps and after the process exits through the existing
  step output and run record behavior.

### Normal step output, verdict, and presentation

- **FR-16.22** The fanout step shall use the normal step output semantics.
  There is no special `report` field, no special JSON summary, and no special
  report store. A step that declares `produces` shall write the report to that
  path. A step that declares `artifact` + `verdicts` shall write the report to
  the artifact and use normal verdict semantics. The cross-repo QA use case
  shall declare an output for its report.
- **FR-16.23** The parent run record shall contain the fanout step attempt and
  its output under existing semantics. `fabriek report` shall surface the step
  and report as it does for other steps. Child runs shall remain normal runs
  with existing fanout metadata; the parent report shall include their identity.
  No new aggregation store shall be added.
- **FR-16.24** The parent graph shall show the fanout step as one node. Child
  runs shall keep their own graph pages. The step shall not create a
  `FanoutProgress`, shall not use the old `/fanout/<id>` landing page, and
  shall not open a browser. The parent page and the report are the aggregate
  surfaces.

### Backend, remote workspace, and cancellation

- **FR-16.25** The fanout step shall use the parent run's backend selection for
  every child. A child pipeline that declares a different backend shall be
  rejected before any worktree or child starts. A child pipeline with no
  backend shall inherit the parent selection. Mixed backends shall not be
  allowed.
- **FR-16.26** Before reading the parent repository or resolving child paths,
  the step shall call the run's `before_host_action` export hook. This is the
  existing pre-host-action export seam. If the parent backend has a remote
  workspace and cannot export, the step shall fail loudly with a clear message.
  It shall not read a stale workspace. Export may be called more than once and
  is idempotent. The implementation shall extend the hook's call site to the
  fanout step.
- **FR-16.27** The step shall not install process-level signal handlers. It
  shall expose cancellation to the parent run through a library API. On parent
  cancellation or interruption, it shall terminate all child processes with the
  existing grace period and record them as CANCELLED or FAILED. The parent
  engine shall own SIGTERM, KeyboardInterrupt, and the run lifecycle.
- **FR-16.28** Multiple fanout steps in one parent pipeline shall be allowed
  and shall execute sequentially by graph order. A child pipeline that contains
  a fanout step shall be rejected before launch. The step shall refuse to run
  when the parent repo is a fanout child worktree. There shall be no
  fanout-level resume or crash recovery: a resumed parent shall re-execute an
  incomplete fanout step with a fresh plan; stale child processes shall not be
  reused; worktree conflicts shall fail loudly.
- **FR-16.29** V1 shall have no concurrency cap and shall use the existing
  spawn-all behavior for all entries. There shall be no push, merge, rebase, or
  landing. The step shall not remove successful worktrees or branches; child
  branches remain for operator inspection.

### Reuse, meta-level loops, migration, and verification

- **FR-16.30** The step shall reuse the existing structured fanout model and
  launcher seam for both in-repo and cross-repo fanout. It shall use the
  existing worktree planner, child argv and env builder, token-bound stream
  parser, `Fanout` aggregate, entry model, and report row model. In-repo and
  cross-repo fanout shall be one execution path, distinguished only by resolved
  child pipeline paths. A second orchestration implementation shall be a unit
  failure. The two current process orchestrator modules shall be removed; their
  reusable pure components shall move into the one path. Parallel live paths,
  wrappers, and thin adapters over the old modules are not acceptable.
- **FR-16.31** Each child pipeline may declare its own `extensions:`, steps,
  `state_dir`, `llm`, and secrets. The child process shall resolve them; the
  parent shall not import them. The child backend selection shall match the
  parent or be absent. Each child run shall have its own state and run record.
  The parent shall not forward its resolved secrets, step env, or backend
  session.
- **FR-16.32** The parent step `env` shall be applied to all child processes.
  Null values shall inherit the host. The child environment shall be scrubbed
  of `PARENT_TOKEN_ENV` and `RUNS_ENV`; the step shall set a fresh token,
  fanout id, repo display name, repo root path, branch, and slug. Landing and
  auto-open metadata shall be set only when a parent surface exists. No parent
  secrets shall be forwarded.
- **FR-16.33** The old fanout landing page, `FanoutProgress` landing-page
  usage, and separate fanout CLI presentation shall be retired from the new
  step path. `fabriek report` shall remain the historical browser. The old
  cross-repo manifest loader shall be removed. The repo-child token and
  environment protocol's reusable pieces shall move into the one path; no
  adapter around the old module shall remain. They shall not be part of the new
  step's public contract.
- **FR-16.34** Meta-level iteration shall be graph routing only. The fanout
  step shall perform one fanout invocation per execution. The parent graph may
  express a loop with `on_fail`, and the fanout step may be re-entered as a new
  step attempt. The step shall not retry individual entries. A re-executed
  fanout step shall follow the existing worktree reuse and conflict rules; no
  fanout-specific reset or checkpoint shall be added.
- **FR-16.35** `docs/cli.md` and `docs/pipeline.md` shall be updated for the
  one workflow type, the `fanout:` step, child pipeline references, `runs`,
  worktrees, the aggregate verdict, the report, backend inheritance, remote
  export, no nested fanout, no fanout resume, and the removal of the `repos:`
  manifest and `fabriek fanout` command. A migration error shall name the
  fanout step when the old command is used. Public docs shall describe the
  current product only, with no internal planning-doc IDs and no archaeology.
- **FR-16.36** The unit shall include tests for schema validation, path
  resolution, in-repo and cross-repo planning, worktree creation, reuse, and
  conflict, child env and argv, token parsing, the aggregate rule, report rows,
  backend mismatch, the remote export hook, no nested fanout, cancellation, and
  the absence of signal handlers. Tests shall use real temporary git
  repositories. File and git operations shall not be mocked. The token parser
  and aggregate rule shall be property-tested.
- **FR-16.37** The unit shall collapse the multiple existing orchestration
  forks into one path. The fanout step shall be the single orchestration entry
  point. The in-repo orchestrator module (`engine/fanout.py`), the cross-repo
  orchestrator module (`engine/repo_fanout.py`), their duplicate stream pumps,
  signal handlers, table renderers, aggregate functions, and the duplicate
  `FanoutProgress` model shall be removed. Their reusable pure components shall
  be relocated into the one launcher and one model. No adapter, compatibility
  shim, or thin wrapper shall keep the old modules alive. No third orchestration
  path shall be added. If the implementation cannot remove an existing fork,
  the design is broken and shall be revised before construction.

## Non-Functional Requirements

- **NFR-16.1 Single model and reuse:** There shall be one workflow type, one
  fanout step type, one entry model, one launcher seam, and one execution path
  for in-repo and cross-repo fanout. A second orchestration path, a wrapper that
  preserves both old orchestrators as live paths, or a thin adapter over either
  old orchestrator is a unit failure.
- **NFR-16.2 Failure correctness:** Every invalid path, child pipeline,
  backend mismatch, worktree conflict, spawn failure, missing outcome, export
  failure, and cancellation shall produce an explicit failure. No partial
  fanout shall be reported as success. No silent fallback shall be added.
- **NFR-16.3 Isolation:** Child runs shall execute in separate worktrees with
  separate branches, state, and run records. The parent shall not import child
  extension code, forward parent secrets, or reuse a child backend session. One
  child failure shall not cancel siblings.
- **NFR-16.4 Compatibility:** v3.0 breaking changes are intentional. Pipelines
  without a fanout step shall continue to run normally. The Docker default
  backend and existing local viz behavior shall remain unchanged. No new
  runtime dependency shall be added for the fanout step.
- **NFR-16.5 Determinism:** The aggregate verdict shall be a pure function of
  the planned entries, child token outcomes, and terminal states. It shall not
  depend on process exit codes alone, timing, or output ordering. Report rows
  and entry order shall be deterministic.
- **NFR-16.6 Observability:** The parent graph shall show the fanout step.
  Child streams shall be prefixed and readable. Child viz links and failure
  detail shall be present in the report. No second landing page or hidden
  aggregate state shall be introduced.
- **NFR-16.7 Cancellation and bounded waits:** The parent engine shall own
  signals. Child termination shall use the existing grace period. Worktree and
  child waits shall be bounded. A cancelled or interrupted parent shall not
  leave the step waiting forever.
- **NFR-16.8 Security:** Child pipeline paths, `runs` keys, `base_ref`,
  `worktree_prefix`, `worktree_root`, and backend selections shall be
  validated. Child processes shall be launched by argv, not a shell. Parent
  secrets shall not appear in child environments, logs, or reports. The remote
  export capability shall be enforced before any host-side read.
- **NFR-16.9 Performance:** The step shall preserve the existing spawn-all
  concurrency and streaming behavior. It shall not block the parent viz server
  or serialize independent entries. No concurrency cap is added in v1.
- **NFR-16.10 Testability:** The step shall be testable with real temporary git
  repositories and real child processes. Property-based tests shall cover the
  aggregate rule, plan validation, and token parsing. No mocks shall be used
  for file or git operations.
- **NFR-16.11 Documentation:** `docs/cli.md` and `docs/pipeline.md` shall let an
  operator write a fanout step, understand child pipeline references, choose
  runs, predict worktrees and branches, read the verdict and report, and
  migrate from the removed manifest and command.
- **NFR-16.12 Portability:** The step shall work with the existing local
  backends and with remote backends that expose workspace export. It shall not
  hardcode a platform-specific path separator or shell.
- **NFR-16.13 Maintainability:** The old in-repo and cross-repo process
  orchestrator modules shall be removed. Their reusable pure planning, token,
  aggregate, and report components shall be moved into the one path. No old
  orchestrator module, adapter, or compatibility shim shall remain.
- **NFR-16.14 Repository rules:** Every committed file shall be ASCII. No em
  dash, en dash, curly quote, or non-ASCII arrow shall be introduced. No
  consumer shall be named anywhere.
- **NFR-16.15 Simplicity and generalization:** Implementing the unit shall
  reduce the number of orchestration entry points and code paths. The fanout
  step shall not add a third path alongside the in-repo and cross-repo
  orchestrators. Both existing orchestration modules shall be removed; thin
  adapters are not acceptable. A design that wraps the existing forks,
  preserves both as live paths, or increases special-case branching is rejected
  as broken.

## Security Compliance

| Rule | Disposition |
| --- | --- |
| SECURITY-01 Encryption at rest and in transit | N/A for the new step itself. It adds no storage or network transport. Remote workspace export uses the existing backend transport and its encryption properties. |
| SECURITY-02 Network intermediary logging | N/A. The step adds no network intermediary. Child streams are prefixed and do not log secrets. |
| SECURITY-03 No secrets or PII in logs | Compliant. Parent secrets are not forwarded. Child environments are scrubbed. Reports and errors exclude secret values. |
| SECURITY-04 Web security headers | N/A. The step adds no web surface. The existing parent and child viz servers keep their own headers. |
| SECURITY-05 Input validation | Compliant. Child pipeline paths, `runs` keys, `base_ref`, prefixes, worktree roots, and backend selections are validated before launch. |
| SECURITY-06 Least privilege | Compliant. Child processes receive a scrubbed environment and only the parent backend selection. The step does not grant additional host or network privileges. |
| SECURITY-07 Deny-by-default network | N/A for the step. It adds no network policy. Child pipelines keep their own `network` and `egress` settings. |
| SECURITY-08 Authentication and authorization | Compliant. The step uses the existing backend authentication. It does not create, forward, or log credentials. |
| SECURITY-09 Hardening | N/A for the step. Child processes are stock Fabriek runs; no new container or service is added. |
| SECURITY-10 Supply chain | Compliant. No new runtime dependency is added. |
| SECURITY-11 Security separation | Compliant. Child runs are separate processes and worktrees. The parent does not import child extension code. |
| SECURITY-12 Credential handling | Compliant. Parent secrets are not forwarded. Child pipelines resolve their own secrets. No credential value appears in the report or child stream. |
| SECURITY-13 Integrity | Compliant. Child pipelines must be tracked in the base commit. Worktree and branch ownership rules prevent clobbering. No auto-move or auto-delete. |
| SECURITY-14 Alerting and retention | N/A for the local operator tool. The report and existing run history are the retained evidence. No hosted alerting is added. |
| SECURITY-15 Fail-safe error handling | Compliant. Invalid input, missing outcomes, export failure, worktree conflict, and cancellation fail loudly. A child without the token is never reported as success. |

No non-compliant security findings.

## Resiliency Compliance

Unit 16 is a local operator tool change, not a hosted service. Production HA,
multi-zone, disaster recovery, and formal incident response remain out of scope.

- **RESILIENCY-01 Workload criticality:** Local operator pipeline step. Documented.
- **RESILIENCY-02 RTO/RPO and DR:** N/A. No service is deployed; the local run store remains authoritative.
- **RESILIENCY-03 Change management:** Existing PR and release process applies.
- **RESILIENCY-04 CI/CD and rollback:** The v3.0 break is intentional and documented. Rollback is the previous release, with the old manifest and CLI.
- **RESILIENCY-05 Observability:** Parent graph node, prefixed child streams, child viz links, and the report.
- **RESILIENCY-06 Health checks:** N/A for a long-running service. Child token outcome and terminal state are the health signals.
- **RESILIENCY-07 Alarms and capacity:** N/A for the local tool. No concurrency cap is added in v1.
- **RESILIENCY-08 Multi-zone or multi-region:** N/A.
- **RESILIENCY-09 Auto-scaling and quotas:** N/A. The step spawns one child per entry using existing behavior.
- **RESILIENCY-10 Timeouts and graceful degradation:** Parent-owned cancellation, existing child grace period, bounded waits, explicit failures.
- **RESILIENCY-11 Backups and restore:** N/A. No new durable store.
- **RESILIENCY-12 Failover:** No fanout-level failover or resume. A resumed parent re-executes an incomplete step with a fresh plan.
- **RESILIENCY-13 Resiliency testing:** Real temporary git repositories, child process tests, token parser tests, aggregate property tests, backend mismatch tests, and cancellation tests.
- **RESILIENCY-14 Incident response:** N/A for a local operator tool. Worktree conflicts and child failures produce operator instructions.
- **RESILIENCY-15 Operations handover:** Documentation covers the new step, migration, worktrees, report, and v1 limits.

No non-compliant resiliency findings in the local scope.

## Property-Based Testing Compliance

Hypothesis remains the framework.

- **PBT-02 Round trips:** Child pipeline specs, run selectors, entry identities, and report rows shall round-trip where a serialized form exists.
- **PBT-03 Invariants:** The aggregate verdict is pass only when every repo has at least one entry and every entry is PASSED. Duplicate entry keys, duplicate effective prefixes, and duplicate branches are rejected. The token parser accepts only the exact token-bound line.
- **PBT-07 Generator quality:** Generators shall cover paths, run selectors, slugs, prefixes, entry states, and token payloads with realistic constraints.
- **PBT-08 Shrinking and reproducibility:** Hypothesis shrinking and recorded examples shall be enabled for failing properties.
- **PBT-09 Framework:** Hypothesis is the project standard.

## Key Requirements Summary

Unit 16 makes the fanout a normal step in the one v3.0 workflow type,
`pipeline.yaml`. The separate `repos:` manifest, the `fabriek fanout <manifest>`
command, and the old per-source fanout invocation are removed. A pipeline fans
out only when it contains a fanout step; otherwise it runs once. The fanout
step has a `pipelines:` list. Each child spec references a child pipeline and
optionally supplies `runs`. A child pipeline is a complete workflow run once per
entry, in its own worktree and branch, with its own state, extensions, and run
record.

The step creates all worktrees first, then spawns one stock child process per
entry. Child completion is detected from the existing token-bound outcome line,
not from process exit codes. The step passes only when every repo has at least
one entry and every entry passed. All other cases fail and route to `on_fail`.
The report uses normal step output semantics: `produces`, or `artifact` plus
`verdicts`. There is no special report field or report store. The parent graph
is the aggregate surface; the step does not start a landing page. The parent
backend applies to every child, a mismatch fails, and the existing
`before_host_action` export hook is called before the step reads the host
workspace.

The implementation reuses the existing worktree planner, child protocol,
aggregate model, and report row model. It must simplify and generalize the
code: in-repo and cross-repo fanout become one execution path, and the existing
in-repo and cross-repo orchestrator modules, duplicate pumps, signal handlers,
tables, aggregates, and progress models are removed; their reusable pure
components move into the one path. A wrapper, compatibility shim, or thin
adapter that keeps the old modules alive is an architectural smell and a broken
design. The unit does not add a second orchestrator, a second set of signal
handlers, nested fanout, fanout-level resume, a concurrency cap, or push, merge,
rebase, or landing.
Meta-level loops come only from the parent graph's existing `on_fail` routing;
the step itself does not retry entries.

## Scope Boundaries and Deferred Work

- No `repos:` manifest and no separate `fabriek fanout <manifest>` command.
- No implicit per-source fanout for a pipeline without a fanout step.
- No wrapper, compatibility layer, or thin adapter that keeps the in-repo and
  cross-repo orchestrator modules alive.
- No nested fanout: a child pipeline may not contain a fanout step, and a
  fanout step may not run from a fanout child worktree.
- No fanout-level resume, crash recovery, or worktree reset.
- No concurrency cap.
- No push, merge, rebase, landing, or automatic worktree or branch cleanup.
- No mixed backends and no per-entry backend selection.
- No parent secret, step env, or backend session forwarding.
- No separate fanout landing page, `FanoutProgress` aggregate page, or browser
  auto-open from the step.
- No new report field, JSON summary, or aggregation store.
- No auto-discovery of sibling repos and no automatic sibling mounts.
- No cross-repo dependency ordering, conflict recovery, or automatic re-run of
  failed entries.
- No change to the Docker default backend or to pipelines that do not use a
  fanout step.

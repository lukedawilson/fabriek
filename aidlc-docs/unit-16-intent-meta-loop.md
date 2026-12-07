# Unit 16 Intent (draft) - Meta-loop for In-Repo and Cross-Repo Fanout

> **Status: INTENT ONLY.** Drafted 2026-12-07. No code, no AI-DLC workflow, and
> no decisions committed. This captures the user's intent before unit-16
> Requirements Analysis. Unit 15 remains paused on its own prerequisite and is
> independent of this unit.

## Raw intent (user, 2026-12-07, verbatim)

- "unit intent: a meta-loop for in-repo and cross-repo fanout"
- "Use-case: run a cross-repo QA step"
- "For now, no need to support loops, can be success/fail + report"
- "But if we can re-use components and we get loops for free, then great"

## User clarifications (2026-12-07)

**Superseded by the v3.0 direction below.** The fanout manifest is removed and
there is one workflow type. This section is kept for history.

After reviewing the first draft, the user added two constraints:

- "Use the existing fanout manifest"
- "Would use the same syntax as pipeline.yaml for steps (or rather, a subset of
  it)"

Working reading:

- The meta-loop is expressed as a normal pipeline using the existing `steps:`
  schema. There is no new meta-loop document format and no new top-level
  manifest. V1 needs only a subset of the existing step schema; Functional
  Design must pin that subset.
- The cross-repo fanout step takes the existing `repos:` fanout manifest. A
  single-repo manifest is the in-repo case; a multi-repo manifest is the
  cross-repo case. No new manifest fields.
- The report is a step output, not a manifest field.
- The parent graph remains the loop mechanism. The existing pipeline step
  syntax is the parent syntax.

One ambiguity remains: "same syntax as pipeline.yaml for steps" could mean the
parent meta-loop pipeline uses the existing step schema (working reading), or
that the existing fanout manifest gains inline per-repo `steps:` using that
syntax. The first reading keeps the manifest unchanged, which matches "use the
existing fanout manifest". The second would extend the manifest, so it is
recorded as an open question rather than assumed.

## User direction (2026-12-07): extend fanout, not a new mode

The user rejected a new meta-loop mode or command:

> "Instead of a new mode, I'd extend fanout (or rather rename/repurpose it)"

The current fanout behavior, with no meta-loop, is the degenerate case:

```text
     /-- Alpha --\
Start            End
     \-- Beta ---/
```

The generalized fanout is a node in the parent pipeline graph. The parent
pipeline can have ordinary steps before, between, and after fanout nodes:

```text
                     /--> Alpha --\                   /--> Gamma --\
Start -> Foo -> Fanout            |--> Bar --> Fanout2             |--> End
                     \--> Beta    /                   \--> Delta --/
```

Consequences for the interpretation:

- The parent pipeline runs once. It is not a new document format and not a new
  top-level mode.
- A fanout step is a graph node that expands to child runs and joins back to
  the parent. The parent graph routes on the join verdict.
- The current fanout is the degenerate case: a parent pipeline whose only
  meaningful node is one fanout step. In v3.0 the `fabriek fanout <manifest>`
  command and manifest are removed; the behavior is expressed by the
  degenerate pipeline.
- The parent pipeline can contain multiple fanout steps. They are sequential
  by graph order; there is no implicit fanout-of-fanout.
- The existing `fanout` terminology and command are extended or repurposed,
  not replaced by a new `meta-loop` mode.

## User direction (2026-12-07, v3.0): one workflow type, no separate fanout

The user set the target to v3.0 and removed backward compatibility:

> "This is definitely v3.0 stuff, so no need to preserve backwards compatibility
> There should be no separate fanout concept, only one workflow type
>
> So probably manifest would disappear, you'd just have pipeline.yaml, maybe with
> an ability to reference other pipeline.yaml files for fanout steps"

Consequences:

- There is one workflow document type: `pipeline.yaml`.
- The `repos:` fanout manifest is removed.
- The separate `fabriek fanout <manifest>` command and mode are removed.
- A fanout is a step type in a pipeline. The step references one or more child
  `pipeline.yaml` files and declares its entries.
- The current fanout behavior is the degenerate pipeline with one fanout step.
- Backward compatibility is not a constraint. v3.0 may break the old CLI, the
  old manifest, and the old pipeline schema.

## Ubiquitous language (2026-12-07): fanout is a step type

The user fixed the domain vocabulary:

> "In the ubiquitous language, fanout just becomes a step type"

Consequences:

- `fanout` is a step type in `pipeline.yaml`, alongside `agent`, `action`,
  `command`, and `brief_inputs`.
- A "fanout step" is a step of that type. It is not a mode, command, manifest,
  or separate orchestration layer.
- The domain has one workflow type, one step vocabulary, and one orchestration
  path.

## User direction (2026-12-07, v3.0): collapse the forks

The user set a design acceptance criterion for the implementation:

> "Implementing this should both simplify and generalise the code, collapsing
> multiple forks into one path
> If it doesn't, the design is broken"

Consequences:

- In-repo and cross-repo fanout must become one execution path, distinguished
  only by resolved child pipeline paths.
- The fanout step must be the single orchestration entry point. The existing
  in-repo and cross-repo orchestrator modules, their duplicate pumps, signal
  handlers, tables, aggregates, and progress models must be removed. Their
  reusable pure components move into the one path; thin adapters that keep the
  old modules alive are an architectural smell.
- A third orchestration path is a design failure. A wrapper, compatibility
  shim, or thin adapter that preserves either old path is a design failure. If
  the implementation cannot remove an existing fork, the design must be revised
  before construction.

## Interpretation used for this draft

A **meta-loop** is a normal fabriek pipeline run whose graph can contain one or
more **fanout steps**, meaning steps of the `fanout` step type. The current
fanout behavior is the degenerate case of one fanout step. A fanout step
orchestrates child runs and returns an aggregate verdict to the parent graph:

- **In-repo fanout**: the step declares entries in the parent repo and
  references a child pipeline. One entry with several runs is the in-repo
  case.
- **Cross-repo fanout**: the step declares entries with repo paths and
  references a child pipeline. There is no separate manifest.
- **Cross-repo QA**: the first use case. The parent pipeline has a QA step that
  fans out across repos, collects every child QA result, and returns one
  pass/fail verdict plus a report. The parent graph then routes on that verdict.

For v1 the step runs **one fanout invocation**, not a loop over fanout
invocations. "Success/fail + report" is the required surface. If the step is a
first-class node in the existing pipeline graph, meta-level routing and retry
(loop back to a fix step, then re-enter the fanout step) come from the graph
rather than a new scheduler. That is the "loops for free" the user asked about.
"Free" means no new scheduler or retry engine: the pipeline author still writes
the `on_fail` edges that form the loop, as with any other step.

The same words can also be read as a new top-level CLI command that runs one
fanout and writes a report. That reading is recorded as option C below. The
working assumption for this draft is the parent-pipeline reading, because it is
the only one that gives the parent loop and the "loops for free" property.

## Illustrative shape (not decided)

The parent file is an ordinary pipeline. A fanout step references a child
pipeline and declares its entries inline. There is no separate manifest:

```yaml
# fabriek/meta-qa.yaml
steps:
  - name: qa
    fanout:
      pipelines:
        - pipeline: ../api/fabriek/qa-pipeline.yaml
          runs:
            - plan: planning-docs/042-auth.md
        - pipeline: ../web/fabriek/qa-pipeline.yaml
          runs:
            - plan: planning-docs/043-web.md
      base_ref: HEAD
    produces: qa-fanout-report.md
    on_pass: integration
    on_fail: triage
```

For the in-repo case the `pipelines:` list has one item with several `runs`
selecting the sources:

```yaml
steps:
  - name: qa
    fanout:
      pipelines:
        - pipeline: fabriek/qa-pipeline.yaml
          runs:
            - plan: planning-docs/042-auth.md
            - aidlc-unit: unit-7
```

The child pipeline is a normal `pipeline.yaml`. The `pipelines:`, `pipeline:`,
and `runs:` names are illustrative; Functional Design pins the exact schema and
defaults.

## Why this is a separate unit

The current fanout implementations are **process orchestrators that sit outside
a run**:

- `engine/fanout.py` plans and creates worktrees, spawns one stock `fabriek`
  child per source, parses token-bound outcome lines, and prints a table. It
  owns the process's SIGTERM handling and the landing-page keep-alive.
- `engine/repo_fanout.py` does the same one level up: one nested in-repo
  orchestrator per repo, one flat table, one aggregate exit code.

Neither is callable as a pipeline step. There is no fanout step kind, no
fanout verdict in the parent graph, no fanout report artifact in the parent
run, and no supported way to put a fanout inside a checkpointed, resumable run.
The parent run already owns a backend session, a live graph server, a
checkpoint, and step routing; a meta-loop has to fit into that lifecycle rather
than replace it.

Cross-repo QA is the concrete consumer. Today the closest thing is the manual
`/qa-regression` command, which runs pytest and QA scenarios that exercise the
fanout CLI and assert on its output. That is an operator script, not a pipeline
step, and it produces no parent verdict or report artifact.

## Desired end state

1. **A pipeline can declare a fanout step.** The step uses the existing
   `steps:` syntax, references a child `pipeline.yaml`, and declares its
   entries inline. One repo entry is the in-repo case; multiple entries are
   the cross-repo case. The step runs from the parent run's repository
   context, not from a throwaway child worktree.
2. **The step returns the existing aggregate rule.** Success means every repo
   reported success with at least one entry and every entry passed. Empty
   fanout, skipped entries, aborted entries, failed entries, and a repo with no
   entries all mean failure. The parent graph routes on that verdict with the
   existing `on_pass` / `on_fail` machinery.
3. **The step writes a report.** The report lists every repo, source, branch,
   state, duration or age, viz link when one exists, and failure detail. It is
   available to later steps and to `fabriek report`, and it is written where
   the parent run can find it after the process exits.
4. **In-repo and cross-repo share one launcher seam, one entry model, and one
   execution path.** The step calls the same structured API for both modes, and
   both modes declare entries in the fanout step. They differ only in resolved
   child pipeline paths. The existing `fabriek` command remains the operator
   entry point; the separate `fabriek fanout <manifest>` command and the
   `repos:` manifest are removed in v3.0.
5. **Existing components are reused, not copied.** Worktree planning, child
   argv construction, token-bound outcome parsing, the fanout aggregate model,
   the progress model, and the reporting readers are reused. The two existing
   process orchestrator modules are removed; their reusable pure components
   move into the one path. A second orchestration implementation, a third path,
   a wrapper, or a thin adapter is a unit failure.
6. **The parent run stays the only top-level owner.** A fanout step does not
   install process signal handlers or start a second landing-page server. Child
   runs may still serve their own graph pages. The parent page or the report is
   the aggregate surface.
7. **Remote backends remain correct.** If the parent run uses a backend whose
   workspace lives remotely, the fanout step must see an exported workspace
   before it reads the repo. The pre-host-action export seam already planned for
   `commit` is the precedent; whether it covers a fanout step is a Functional
   Design decision.
8. **No new retry engine.** V1 gets meta-level retry only if the parent graph
   already expresses it. No dependency graph between fanout entries, no
   automatic re-run of failed repos, no cross-repo conflict recovery.

## What exists today

The v3.0 direction retires the `repos:` manifest and the separate
`fabriek fanout <manifest>` command. The rows below are components to reuse,
adapt, or retire.

| Component | Location | What it already gives us |
| --- | --- | --- |
| In-repo planner | `engine/fanout.py:294` `plan_fanout` | Pure planning: base commit, pipeline re-rooting, child argv, worktree names. |
| In-repo worktrees | `engine/fanout.py:498` `create_worktree` | Create or reuse a worktree; ownership errors instead of moving or deleting. |
| In-repo execution | `engine/fanout.py:808` `_execute` | Create all worktrees, spawn children, pump streams, emit final rows, aggregate exit. |
| Child protocol | `engine/fanout.py:587` `_child_env`, `:646` `consume_stream`, `:698` `_pump` | Token-bound child env and exact outcome-line parsing, independent of exit codes. |
| In-repo CLI | `engine/fanout.py:1062` `_run_fanout` | Page activation, history server, landing URL, auto-open, keep-alive. |
| Cross-repo manifest | `engine/repo_fanout.py:207` `load_manifest` | Strict pydantic schema, duplicate-key rejection, path expansion, repo validation. |
| Cross-repo planning | `engine/repo_fanout.py:264` `build_child_argv`, `:275` `build_child_env` | One nested orchestrator per repo, worktree-prefix namespacing, parent-token env. |
| Cross-repo execution | `engine/repo_fanout.py:449` `execute_repos` | Spawn all repo children, pump their token lines, return structured rows and exit code. |
| Cross-repo aggregate | `engine/repo_fanout.py:522` `_aggregate_repo_exit` | The success rule to reuse for the step verdict. |
| Launcher shapes | `engine/repo_fanout.py:415` `LocalFanoutLauncher`; `core/fanout/launcher.py:40` `FanoutLauncher` | A partial local launcher and an unused protocol with `launch` / `observe` / `cancel`. |
| Aggregate model | `core/fanout/model.py:129` `Fanout` | Repo/entry states, terminal transitions, snapshot, outcome, exit code. |
| Progress model | `engine/fanout_progress.py:69` `FanoutProgress` | Planned/running/final rows, synthetic orchestrator rows, summary counts. |
| History page | `engine/fanout_progress.py:270` `start_history` | The `/fanout/<id>` landing page backed by a history server. |
| Reporting | `reporting/sources.py`, `metrics.py`, `render.py` | Run discovery, repo stats, markdown rendering. |
| Step graph | `engine/graph.py:140` `build_graph`, `engine/stages.py:402` `_recorded_node` | One node per step, attempt recording, routing, checkpoint integration. |
| Step outcome rule | `core/orchestration/step_executor.py:22` `outcome_from_update` | The single mapping from step update to FAILED / UNVERIFIABLE / PASSED. |
| Step schema | `core/config.py:437-681` `StepConfig` | Exactly one of agent/action/command/brief; artifact, verdicts, routing, mounts. |
| Host-action export | `planning-docs/091` (approved) | Export the backend workspace before a marked host action reads it. |

## What must be built

1. **A step-level fanout entry point.** A callable that accepts a child
   pipeline reference, inline entries, a base ref, worktree root/prefix,
   shared flags, a backend selection, and an output sink; returns structured
   rows plus an aggregate outcome. It must not install signal handlers, start
   a server, or call `sys.exit`.
2. **One mode-neutral launcher seam and one execution path.** The in-repo and
   cross-repo orchestrator modules are removed and replaced by one launcher.
   Their reusable pure components move into it; adapters are not acceptable.
   The existing `FanoutLauncher` protocol is the natural starting point, but it
   must be checked against the real needs: rows, entry states, viz URLs, failure
   details, cancellation, and observation.
3. **A fanout step body that can call the seam.** The schema must reference the
   child `pipeline.yaml` and its inline entries, and execution must run on the
   host, not inside the sandbox. The parent pipeline uses the existing
   `steps:` syntax; v1 may accept only a subset. The chosen shape must
   integrate with `_recorded_node` and `outcome_from_update`.
4. **Normal step output for the report.** The fanout step uses the existing
   `produces` or `artifact` + `verdicts` semantics. The report content is the
   entry summary (repo, source, branch, state, timings, viz URL, failure tail),
   but there is no special report field, JSON summary, or report store.
5. **Parent-owned progress.** The parent graph node is the aggregate surface.
   The step does not start a fanout landing page or a history server; child
   runs keep their own graph pages. If later work adds a parent-owned fanout
   view, it must reuse the parent server rather than create a competing
   top-level one.
6. **A root contract for nested runs.** The step must resolve the main checkout
   root, the entry paths, and the worktree root deterministically. In v1 the
   parent must not itself be a fanout child worktree; the step refuses that case
   because nested fanout is out of scope.
7. **A cancellation path.** The launcher must terminate child processes with the
   existing grace behavior when the parent step is interrupted or cancelled,
   without owning the parent's signal handlers.
8. **Tests that pin the seam.** The step verdict rule, report contents, child
   env, outcome parsing, cancellation, and the new one-workflow pipeline schema
   all need coverage. Tests must also prove the step uses the one launcher and
   that the old in-repo and cross-repo orchestration entry points are no longer
   live paths. The removed manifest and the removed separate fanout CLI need no
   backward-compatibility tests.

## Architecture options for Functional Design

User direction 2026-12-07 rules out option C (a new top-level command) and
option D (extending the manifest). The v3.0 direction also removes the
manifest entirely: option A's input is inline entries plus a child pipeline
reference, not `manifest:`. Option A is the working shape, but the existing
fanout feature is extended rather than a new mode added. Option B remains an
alternative only if it can express the graph node and keep the parent
pipeline readable.

### Option A: a `fanout:` step kind (working assumption)

Add `fanout` as a fifth mutually exclusive step body in `StepConfig`. The step
references a child `pipeline.yaml` and declares its entries inline, plus its
own options (base ref, worktree root/prefix, shared flags, backend, report
path). One repo entry with several runs is the in-repo case; multiple repo
entries are the cross-repo case. The `repos:` manifest is removed.
`build_graph` dispatches it to a host-side `make_fanout_node(runtime, step)`
that calls the launcher seam, writes the report, and returns `step_verdicts`
plus an artifact summary. The parent pipeline uses the existing `steps:`
syntax; v1 may accept only a subset.

- **Strengths**: first-class artifact and verdict semantics; `on_pass` /
  `on_fail` routing; checkpoint and attempt recording; "loops for free"; the
  node already has `Runtime`, so the repo root, state dir, secrets, companions,
  and backend are available.
- **Costs**: a new step kind and its validation; host-side execution in a
  sandboxed engine; the remote-backend export hook must cover this node; the
  viz/progress story needs a decision.

### Option B: a host-side built-in `fanout` action

Add `fanout` to `default_registry` as a host-side action with `params` holding
the child pipeline reference and entries. Reuse the action node and the
pre-host-action export hook from `planning-docs/091`.

- **Strengths**: no new step kind; the host-action export path already exists;
  smaller schema delta.
- **Costs**: actions are `(state, params) -> state` and do not receive `Runtime`
  (state dir, workspace, repo root, backend) without a new context seam; actions
  have no `artifact` / `verdicts` model; `params` is untyped; a report artifact
  is more awkward. The action would need either a runtime-aware registration
  marker or a special case in `make_action_node`, which weakens the reuse claim.

### Option C: a CLI-level `fabriek meta-loop` command

A new subcommand that takes the existing fanout manifest, runs one fanout,
writes a report, and exits with the aggregate code.

**Rejected by the 2026-12-07 user direction**: the user does not want a new
mode; the existing fanout is extended or repurposed instead.

- **Strengths**: smallest implementation; reuses the existing fanout CLI,
  manifest, and reporting; no new step kind; works outside a worktree.
- **Costs**: not a loop in the pipeline sense; no parent graph, no step verdict,
  no `on_pass` / `on_fail`, no checkpoint/attempt record. This is a fanout
  wrapper, not the meta-loop the user described.

### Option D: extend the fanout manifest with `report:`

Add a report section or flag to the existing `fabriek fanout` manifest.

- **Costs**: grows the manifest schema; still no parent loop or step verdict.
  It solves "cross-repo QA plus report" without solving the meta-loop.
- **Rejected by the v3.0 direction**: the `repos:` manifest is removed, so
  there is no manifest to extend. The report belongs to the fanout step.

**Recommendation for Functional Design**: choose A if the parent-graph and
"loops for free" properties are required. The user's "same syntax as
pipeline.yaml for steps" points to a step body, so A is the working assumption.
Choose B only if the report/verdict contract can be kept minimal and the
runtime-context seam is acceptable; choose C only if the user confirms the
intent is a CLI wrapper, not a pipeline step.

## Reference diagrams

Parent pipeline with a cross-repo QA fanout step:

```text
fabriek (meta pipeline)
  |
  +--> brief
  +--> dev
  +--> test
  +--> fanout: qa (pipeline: qa/pipeline.yaml, entries: A, B, C)
  |      |
  |      +--> repo A: child qa pipeline --> entry A1, A2, ...
  |      +--> repo B: child qa pipeline --> entry B1, B2, ...
  |      +--> repo C: child qa pipeline --> entry C1, C2, ...
  |      |
  |      +--> aggregate: every repo success + every entry passed?
  |      +--> report: repo, source, branch, state, duration, viz, failure
  |
  +--> report/triage (agent, optional)
  +--> commit
```

Nested-run root problem:

```text
main checkout /dev/repo
  |
  +--> fanout worktree /dev/fanout-123 (parent run cwd)
  |      |
  |      +--> fanout step wants child worktrees
  |             |
  |             +--> wrong: /dev/fanout-123/../fanout-child (sibling of worktree)
  |             +--> right: /dev/repo/../fanout-child (sibling of main checkout)
  |
  +--> sibling repo /dev/sibling
         |
         +--> child pipeline path and entry paths must resolve from the
              parent pipeline's repo root, not from the parent run's worktree
```

## Hurdles to resolve in Functional Design

1. **Where the parent runs and how it is started.** Normal runs execute in
   `fanout-<slug>` worktrees. `resolve_repo_root(cwd)` returns the worktree
   root, and `_run_fanout` defaults the worktree root to `repo_root.parent`. A
   meta-loop inside a worktree would create children beside the worktree, not
   beside the main checkout. Entry paths and the child pipeline path should
   resolve from the parent pipeline's repo root, which may be a worktree. With
   one workflow type, `fabriek <pipeline>` is the entry point; a fanout step is
   a node, not a separate mode. The parent pipeline should run once, not be
   fanned out per source; `_runs_in_place` must be updated so a pipeline that
   contains fanout steps is not classified as the old source fanout. Decide
   whether the parent is a top-level invocation or a normal pipeline run inside
   a loop worktree, and how the step resolves the main checkout from a
   worktree.
2. **In-process library vs subprocess.** Calling the existing orchestrators
   in-process gives structured rows and avoids signal/page ownership. Spawning
   `fabriek fanout` as a subprocess reuses the CLI but reintroduces exit-code
   parsing, token classification, and a second history server. The launcher seam
   should be an in-process library API.
3. **Token roles.** `TOKEN_ENV` marks a single-run child; `PARENT_TOKEN_ENV`
   marks an orchestrator. A meta-loop child is both a run and a parent. The
   fanout step must give its children fresh tokens, must not reuse the parent
   run's token, and must not let the parent's outcome be emitted by a child.
   The existing `_child_env` behavior is the model, but the step-level path must
   be explicit.
4. **Signal ownership.** `_execute` and `execute_repos` install SIGTERM
   handlers and own termination. A pipeline step must not. The launcher must
   expose a cancellation method and leave signal handling to the parent run.
5. **Viz and history ownership.** A parent run already serves its graph. The
   fanout landing page needs `FanoutProgress` and a history server. V1 options:
   (a) reuse the parent's history server if it exists, (b) start one
   parent-owned fanout page and suppress the step's own, (c) suppress the fanout
   page and put everything in the report. Only one top-level invocation should
   own a page.
6. **Backend selection and export.** Today one backend is selected per fanout
   invocation and mixed repo backends are rejected. Decide whether the step
   inherits the parent's backend, selects its own, or rejects a mismatch. If the
   parent backend is remote, the step must trigger the pre-host-read export from
   `planning-docs/091` before reading the repo; the current hook is wired for
   host actions, not a new step kind.
7. **Report contract.** Decide the schema, the file name, the location
   (workspace vs `state_dir`), whether the file is declared with `produces` or a
   new field, whether the summary is stored in `artifacts`, and how
   `fabriek report` discovers it. The existing `RunRecord` has no fanout
   aggregate record.
8. **Step verdict mapping.** The existing aggregate is the rule: every repo
   success with non-empty entries and every entry passed. Map it to
   `step_verdicts[step.name] = "pass" | "fail"` or `failed: True`. Decide
   whether a repo failure is `fail` (routing to `on_fail`) or `unverifiable`
   when the repo could not be started at all.
9. **Entry selection and loader flags.** In-repo fanout takes document loader
   flags and positional sources. In the v3.0 model the fanout step declares its
   entries inline and uses the existing per-repo loader vocabulary; a one-repo
   entry with several runs is the in-repo case. If the step keeps source
   arguments instead, the schema needs a typed way to express them; do not
   invent a second flag vocabulary.
10. **Secrets and env.** Children resolve their own pipeline secrets and run
    with a scrubbed env. The parent's resolved secrets are not forwarded.
    Keep that least-privilege behavior and document it.
11. **Resume and interruption.** The parent graph can resume at a step, but a
    fanout step that dies mid-flight leaves child processes. V1 should make the
    step re-runnable, rely on each child's own checkpoint, and terminate
    children on cancellation. No fanout-level resume state.
12. **Concurrency.** Existing fanout spawns every repo and entry at once with
    no cap. Multiple fanout steps in one parent are sequential by graph order.
    A concurrency cap is future work; do not add one in v1 unless a real need
    appears.
13. **Empty and partial failures.** A repo with no entries and a failure gets a
    synthetic `(orchestrator)` row today. Reuse that so the report is never
    silently empty. An empty fanout is a failure, not a pass.
14. **Nested meta-loops.** Out of scope for v1. State it explicitly so a
    fanout step cannot recursively contain a meta-loop.

## Non-goals for this unit

- No meta-level retry engine, dependency graph, or scheduler.
- No fanout-of-fanout / nested meta-loop.
- No separate fanout manifest, no separate `fabriek fanout <manifest>` command,
  and no new top-level meta-loop document. There is one workflow type:
  `pipeline.yaml`.
- The only new step type is `fanout`; no second document format and no second
  CLI mode.
- Backward compatibility with the v2 manifest, the v2 separate fanout CLI, and
  the v2 source-fanout invocation is not required.
- No auto-discovery of repos or sources.
- No push, merge, rebase, or landing.
- No cross-backend mixed fanout; one backend per fanout invocation.
- No fanout-level resume or crash recovery.
- No new dashboard or status UI; the parent graph and normal step output are
  the aggregate surface.

## Open questions for Functional Design

> The Requirements Analysis stage resolved the main questions in
> `aidlc-docs/inception/requirements/unit-16-requirements.md` (Q1-Q11). The
> list below is retained as the Functional Design backlog; where an item
> conflicts with the requirements document, the requirements document wins.

1. **Step body vs host action**: the user's "same syntax as pipeline.yaml for
   steps" points to a step body (A). Confirm that over a host action (B) before
   committing.
2. **Entry shape**: how does the fanout step declare its entries? Proposed:
   inline `entries:` with a repo path and optional runs, plus one child
   `pipeline:` reference. Confirm this over a matrix or a referenced child
   pipeline that declares its own entries.
3. **Child pipeline scope**: is the referenced `pipeline.yaml` a complete
   workflow run once per entry, or a step fragment inlined into the parent?
   Working assumption: a complete workflow.
4. **Child pipeline granularity**: one child pipeline per fanout step, or a
   per-entry pipeline reference? The old manifest allowed a per-repo pipeline;
   the v3.0 simplification is one child pipeline per step. Confirm.
5. **Step syntax subset**: which existing pipeline.yaml fields are allowed on
   the meta-loop pipeline and the fanout step in v1? For example, are `brief`,
   `mounts`, `secrets`, and `produces` in or out?
6. **Entry point and root**: no new mode; the parent pipeline runs once via the
   one workflow CLI. Still open: how the CLI distinguishes a pipeline with a
   fanout step from the old per-source fanout, and how the parent resolves the
   main checkout when invoked from a worktree.
7. **What "report" means**: a file artifact for later steps, a `fabriek report`
   entry, or both? Does the parent run record need a fanout aggregate row?
8. **Verdict on infrastructure failure**: is an unstartable repo a `fail` or an
   `unverifiable`/environment verdict? Existing fanout treats it as failure.
9. **Page behavior**: should the meta-loop expose a fanout landing page, or is
   the report enough for v1?
10. **Backend inheritance**: must the fanout step use the parent's backend, or
    may it select independently? What happens when a child pipeline declares a
    different backend?
11. **Report location**: parent `state_dir`, parent workspace, or both? What is
    the stable path a later step should read?
12. **Compatibility**: does the step kind need to work when the parent is a
    fanout child (a run inside a worktree), or is that deferred?

## Relationship to other units

- **Unit 7 (shared core, pluggable backend seam)**: the step must use the
  shared `Runtime` and backend session lifecycle rather than bypassing them or
  pushing engine orchestration into `core`.
- **Unit 14 (public plugin API)**: the launcher seam is internal; it must not
  become a public plugin contract. Do not add public types without a separate
  decision.
- **Unit 15 (Kubernetes/AKS external plugin)**: a remote backend makes the
  export-before-host-read problem real. Unit 16 must not depend on unit 15, but
  its step must not silently read a stale workspace when a remote backend is in
  use.
- **planning-docs/067, 077, 082, 090**: the existing fanout CLI, cross-repo
  manifest, unified landing page, and running-step display. Unit 16 reuses
  their machinery but retires the separate manifest and the separate fanout
  CLI; backward compatibility is not required in v3.0.
- **planning-docs/091**: approved; its host-action export hook is the precedent
  for any host-side read in a fanout step. If option A is chosen, Functional
  Design must decide whether to generalize the hook beyond actions.
- **Unit 8 (superseded)**: historical fanout driver intent. Its deterministic
  driver and conflict policy are not revived here; only the "parallel runs,
  one aggregate surface" idea carries forward.

## Sources

- `src/fabriek/engine/cli.py` (`_runs_in_place`, dispatch, `_run_single`)
- `src/fabriek/engine/fanout.py` (in-repo fanout)
- `src/fabriek/engine/repo_fanout.py` (cross-repo fanout)
- `src/fabriek/engine/fanout_progress.py` (progress and history page)
- `src/fabriek/core/fanout/model.py` (aggregate and entry states)
- `src/fabriek/core/fanout/launcher.py` (unused launcher protocol)
- `src/fabriek/core/config.py` (`StepConfig`)
- `src/fabriek/core/orchestration/step_executor.py` (`outcome_from_update`)
- `src/fabriek/engine/graph.py`, `src/fabriek/engine/stages.py` (nodes and runtime)
- `src/fabriek/engine/actions.py` (host-side actions)
- `src/fabriek/reporting/` (run records, metrics, markdown)
- `docs/cli.md`, `docs/pipeline.md`
- `planning-docs/067-fanout-cli-command.md`,
  `planning-docs/077-cross-repo-fanout.md`,
  `planning-docs/082-unified-fanout-landing-page.md`,
  `planning-docs/090-fanout-running-step-display.md`,
  `planning-docs/091-pre-host-action-backend-export.md`
- `.opencode/commands/qa-regression.md` (current manual cross-repo QA shape)

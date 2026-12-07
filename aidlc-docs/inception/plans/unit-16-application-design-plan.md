# Application Design Plan - Unit 16 (Fanout Step Type)

**Stage**: INCEPTION - Application Design

**Status**: QUESTIONS PENDING - AWAITING USER ANSWERS (2026-12-07T18:28:25Z).

**Inputs**:
- `aidlc-docs/inception/requirements/unit-16-requirements.md` (approved 2026-12-07T17:48:05Z)
- `aidlc-docs/inception/plans/unit-16-execution-plan.md` (approved 2026-12-07T18:28:25Z)
- `aidlc-docs/unit-16-intent-meta-loop.md` (intent and direction history)

**Scope note**: Unit 16 is a core pipeline and engine change. Application
Design names the components, interfaces, dependency direction, and service
orchestration. Functional Design owns detailed domain behavior, invariants, and
edge-case rules. The single execution path replaces the old in-repo and
cross-repo orchestrator modules; those modules are removed, not adapted.

## Artifact Handling

Unit 15 Application Design is in progress concurrently and owns the root files
under `aidlc-docs/inception/application-design/` plus
`aidlc-docs/inception/plans/application-design-plan.md`. Unit 16 must not
overwrite them.

Unit 16 artifacts will be written under:

- `aidlc-docs/inception/application-design/unit-16/components.md`
- `aidlc-docs/inception/application-design/unit-16/component-methods.md`
- `aidlc-docs/inception/application-design/unit-16/services.md`
- `aidlc-docs/inception/application-design/unit-16/component-dependency.md`
- `aidlc-docs/inception/application-design/unit-16/application-design.md`

This plan is `aidlc-docs/inception/plans/unit-16-application-design-plan.md`.

## Design Plan Checklist

- [ ] Q-AD1 answered: single execution path ownership
- [ ] Q-AD2 answered: launcher seam shape
- [ ] Q-AD3 answered: step node integration
- [ ] Q-AD4 answered: output and report contract
- [ ] Q-AD5 answered: cancellation and signal ownership
- [ ] Q-AD6 answered: backend export call owner
- [ ] Q-AD7 answered: report contents and failure detail
- [ ] Generate `components.md`
- [ ] Generate `component-methods.md`
- [ ] Generate `services.md`
- [ ] Generate `component-dependency.md`
- [ ] Generate `application-design.md`
- [ ] Validate every FR-16.x and NFR-16.x
- [ ] Present the Application Design approval gate

## Decisions Taken From Requirements (Not Re-Asked)

These are fixed by the approved requirements and are not open questions:

- One workflow type, `pipeline.yaml`. A fanout is a step type.
- Child pipelines are complete workflow runs, one per entry, executed by stock
  `python -P -m fabriek <child-pipeline>` processes.
- Child pipeline paths resolve the child repository and worktree root; they are
  validated before worktrees are created.
- One worktree and branch per entry, with the existing worktree and branch
  conflict rules.
- The aggregate rule is the existing one: pass only when every child spec is
  resolved, every repo has at least one entry, and every entry PASSED.
- Multiple sequential fanout steps are allowed; nested fanout is not.
- No fanout-level resume, no concurrency cap, no push/merge/rebase/landing, no
  parent secret forwarding, and no separate fanout landing page.
- The parent run backend is used for every child; a child pipeline selecting a
  different backend is rejected.
- The CLI migration error replaces the old `fabriek fanout <manifest>` command.
- The old `engine/fanout.py` and `engine/repo_fanout.py` modules are removed;
  no adapter or compatibility shim keeps them alive.

## Domain Exposition Questions

### Q-AD1. Single execution path ownership

The old in-repo and cross-repo orchestrator modules are removed. A new single
execution path must own worktree planning, child argv and environment
construction, process spawning, stream pumping, row collection, cancellation,
and the aggregate result.

A) Put pure fanout domain types and the launcher protocol in `core/fanout`, put
   execution in a new `engine/fanout/` package or `engine/fanout_step.py`, and
   put the pipeline node in `engine/stages.py`. The node depends on the
   launcher protocol; the execution package owns git and process work. The old
   `engine/fanout.py` and `engine/repo_fanout.py` modules are deleted.
   (Recommended)

B) Put the execution path directly in `engine/stages.py`, with no new execution
   module.

C) Put the execution path in `core/fanout`, accepting git and process work in
   core.

D) Other (please describe after [Answer]: tag below)

[Answer]:

### Q-AD2. Launcher seam shape

`core/fanout/launcher.py` defines a `FanoutLauncher` protocol with launch,
observation, cancellation, and handles, but no production code uses it today.

A) Promote the protocol to the real seam. The request carries resolved child
   pipeline specs, entries, repo roots, worktree roots, base refs, and parent
   context. The handle exposes entry state, rows, and cancellation. The engine
   implements it; the node depends only on the protocol. (Recommended)

B) Call a concrete executor class directly from the node; keep the protocol
   only as a test double.

C) Remove the protocol and use a concrete executor with no interface.

D) Other (please describe after [Answer]: tag below)

[Answer]:

### Q-AD3. Step node integration

The pipeline graph must route a fanout step through the normal step lifecycle:
attempt recording, `StepAttempt`, outcome mapping, `on_pass` and `on_fail`
routing, and resume skipping.

A) Add `make_fanout_node` in `engine/stages.py`, wrapped by `_recorded_node`
   like the other step kinds. The node receives `Runtime`, calls the executor
   through the launcher protocol, and returns a normal state update. The
   aggregate result becomes the step outcome. (Recommended)

B) Special-case the fanout step in `graph.py`, outside the normal stage node
   factory and recorded-node wrapper.

C) Reuse the action node and hide the orchestration inside an action.

D) Other (please describe after [Answer]: tag below)

[Answer]:

### Q-AD4. Output and report contract

Current step semantics distinguish `produces` (hygiene-tracked file declaration,
no verdict parsing) from `artifact` plus `verdicts` (hygiene-tracked and
verdict-parsed from an agent's final response). A fanout step has no agent final
response; its verdict is the aggregate fanout result.

A) Accept `produces` only. The fanout node writes the deterministic report to
   the declared workspace-relative path. Reject `artifact` and `verdicts` for a
   fanout step because there is no agent output to parse; the aggregate verdict
   is the step verdict. (Recommended)

B) Accept `artifact` plus `verdicts`. The node writes the report to the
   declared artifact path and synthesizes the aggregate verdict; the `verdicts`
   mapping is validated but not parsed from agent output.

C) Accept no declared output. The report exists only in the run record and
   state directory.

D) Other (please describe after [Answer]: tag below)

[Answer]:

### Q-AD5. Cancellation and signal ownership

A parent pipeline already owns signal handling and run interruption. The old
fanout orchestrators installed their own SIGTERM handlers, which must not be
nested inside a pipeline run.

A) The executor exposes a library `cancel()` operation. The parent engine owns
   SIGTERM and KeyboardInterrupt, calls `cancel()`, and terminates children with
   the existing grace period. No nested signal handlers are installed.
   (Recommended)

B) The executor installs its own SIGTERM handler and owns child termination.

C) Each child process handles its own cancellation; the parent does not
   coordinate.

D) Other (please describe after [Answer]: tag below)

[Answer]:

### Q-AD6. Backend export call owner

For a remote parent backend with workspace export, the parent repository must
be exported to the local workspace before the fanout step reads child pipeline
paths, git state, or worktree roots.

A) The fanout node calls `runtime.before_host_action()` before the executor
   reads the parent repository. The executor assumes the local workspace is
   current and fails loudly if the backend cannot export. (Recommended)

B) The executor calls the backend export hook itself, reaching into runtime
   state.

C) Do not call the hook; require a local backend for fanout steps.

D) Other (please describe after [Answer]: tag below)

[Answer]:

### Q-AD7. Report contents and failure detail

The report is the aggregate surface for the step. It must let the operator see
which child failed without opening every child run.

A) Write deterministic ASCII markdown: one row per entry with child spec,
   repository, source, branch, state, age, viz URL, and a short failure tail;
   plus the aggregate summary and verdict. No secrets. (Recommended)

B) Write only the aggregate summary and per-entry states; no failure tails or
   viz links.

C) Write markdown plus a separate JSON summary.

D) Other (please describe after [Answer]: tag below)

[Answer]:

## Answer Instructions

Reply inline with the question numbers and choices, for example:

```
1) A
2) A
3) A
4) A
5) A
6) A
7) A
```

Add a short note after any answer that needs qualification. Answers will be
written back into the `[Answer]:` tags above as the authoritative record.

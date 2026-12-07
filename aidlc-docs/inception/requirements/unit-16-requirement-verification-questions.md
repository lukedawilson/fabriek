# Unit-16 Requirement Verification Questions

Scope note: Unit 16 is the meta-loop for in-repo and cross-repo fanout. The
target is v3.0, so backward compatibility is not required. The input is
`aidlc-docs/unit-16-intent-meta-loop.md`. The first use case is a cross-repo QA
step. V1 is one fanout step invocation with an aggregate success/fail verdict
and a report.

Decisions already made by the user:

- There is one workflow type: `pipeline.yaml`.
- There is no separate fanout concept, no `repos:` manifest, and no separate
  `fabriek fanout <manifest>` command.
- A fanout is a step in a pipeline. The current fanout behavior is the
  degenerate pipeline with one fanout step.
- The parent pipeline runs once and can have ordinary steps before, between,
  and after fanout steps.

Extension opt-in note: the project-level extension configuration already
applies. This file does not re-ask the extension opt-in questions.

Answer note: answer inline in chat with the option letters. The answers will be
written back into the `[Answer]:` tags as the authoritative record.

## Q1. CLI surface

With one workflow type, the old separate fanout command and manifest are gone.
How should the remaining CLI work?

A) `fabriek <pipeline>` runs the pipeline once. The old `fabriek fanout
   <manifest>` command, the `repos:` manifest, and the old per-source fanout
   invocation are removed. A fanout step declares its entries inline.
   (Recommended)

B) `fabriek <pipeline>` runs the pipeline once. Keep `fabriek fanout <pipeline>`
   as a compatibility alias that runs a pipeline with one fanout step, but
   remove the manifest.

C) Keep the old per-source fanout invocation for pipelines without a fanout
   step. A pipeline with a fanout step runs once.

D) Other (please describe after [Answer]: tag below)

[Answer]: A

## Q2. Fanout step entry shape

The user said the manifest disappears and a fanout step may reference other
`pipeline.yaml` files. How does a fanout step declare its children?

A) A `pipelines:` list in the fanout step. Each item is `pipeline: <path>`
   plus `runs: [...]`; the pipeline path resolves the repo and worktree root.
   No separate entries block. (Recommended)

B) One child pipeline reference for the whole step, plus an inline `entries:`
   list of repo paths and runs.

C) A matrix (`over:`) of values plus one child pipeline template.

D) The child pipeline file declares its own entries; the parent step only
   references the child pipeline.

E) Other (please describe after [Answer]: tag below)

[Answer]: A

## Q3. Child pipeline granularity

The old manifest allowed a per-repo pipeline. With the manifest gone, the
choice moves into the fanout step.

A) Per-entry `pipeline:` reference; each child spec can point at a different
   `pipeline.yaml`. (Recommended, and matches the user's wording.)

B) One child pipeline per fanout step; every entry runs it. Different workflows
   use separate fanout steps.

C) The child pipeline is selected by the entry's repo, preserving the old
   manifest behavior.

D) Other (please describe after [Answer]: tag below)

[Answer]: A

## Q4. Child pipeline scope

What does the referenced `pipeline.yaml` mean?

A) A complete workflow run once per entry, with its own steps, extensions,
   backend, and state. (Recommended)

B) A step fragment inlined into the parent; it shares the parent runtime and
   backend.

C) A single step, not a pipeline.

D) Other (please describe after [Answer]: tag below)

[Answer]: A

## Q5. Fanout step fields

The parent pipeline keeps the existing step schema. The fanout step is a new
step body.

A) The fanout step body is a mapping with a `pipelines:` list of child
   pipeline specs. Each spec supports `pipeline` and `runs`; the step supports
   `base_ref`, `worktree_root`, `worktree_prefix`, `env`, `report`, and the
   routing fields `on_pass`, `on_fail`, `on_unverifiable`, `on_env`. It rejects
   `agent`, `command`, `action`, `brief_inputs`, `mounts`, `secrets`,
   `network`, `egress`, `setup`, and `timeout`. (Recommended)

B) The fanout step accepts every common step field and rejects the irrelevant
   ones at runtime.

C) The fanout step is a top-level block outside `steps:`, not a step body.

D) Other (please describe after [Answer]: tag below)

[Answer]: A, with the Q6 correction: no special `report` field. The step uses
the normal step output fields (`produces`, or `artifact` + `verdicts`). The
step-specific fields are `pipelines`, `base_ref`, `worktree_root`,
`worktree_prefix`, `env`, and the routing fields.

## Q6. Report contract

"Success/fail plus report" is the required surface. The report must be
available to later steps and after the process exits.

A) Write a markdown report and a JSON summary to the parent run workspace.
   Record the report path and aggregate summary in the parent run record so
   `fabriek report` can surface it. No separate `state_dir` copy. (Recommended)

B) Write a markdown report to the parent workspace only. Later steps and
   `fabriek report` read the file directly.

C) Store the report only in the run record or `state_dir`, with no workspace
   file.

D) Write the report to both the workspace and `state_dir`, with the run record
   pointing at the `state_dir` copy.

E) Other (please describe after [Answer]: tag below)

[Answer]: Other (corrected premise): there is no special report contract. The
fanout step is a normal step, so its report uses the same output semantics as
any other step: declare `produces` for a hygiene-tracked report, or `artifact` +
`verdicts` for a verdict-parsed report, and the engine writes the aggregate
report there. No separate `report` field and no special JSON summary or
run-record contract beyond what any step already records.

## Q7. Verdict mapping

The existing aggregate rule is success only when every repo reported success
with at least one entry and every entry passed. The parent graph routes on
`on_pass`, `on_fail`, `on_unverifiable`, and `on_env`.

A) Pass only when the existing aggregate rule passes. Every other case is fail
   and routes to `on_fail`. (Recommended)

B) Distinguish fail from unverifiable. A child entry failure is fail. A repo
   that could not start, an invalid child pipeline, or an orchestrator failure
   is unverifiable, routing to `on_unverifiable` when available.

C) Treat every non-pass as unverifiable so the parent can retry or ask for
   help.

D) Other (please describe after [Answer]: tag below)

[Answer]: A

## Q8. Aggregate page

A parent run already serves its graph. The existing fanout landing page needs a
history server and `FanoutProgress`.

A) No separate fanout landing page in v1. The parent graph shows the fanout
   step, the report is the aggregate surface, and child runs keep their own
   graph pages. (Recommended)

B) A parent-owned fanout page that reuses the parent history server and shows
   the same rows as the existing landing page.

C) The step starts its own fanout landing page, as the old `fabriek fanout` did.

D) Other (please describe after [Answer]: tag below)

[Answer]: A

## Q9. Backend selection

One backend is selected per run today. The parent pipeline also has a backend
selection.

A) The fanout step uses the parent run's backend selection for every child run
   and rejects a child pipeline that selects a different backend. (Recommended)

B) The fanout step selects one backend independently of the parent, from a step
   option or the child pipeline default, and rejects mixed backends.

C) Each child pipeline selects its own backend, and mixed backends are allowed.

D) Other (please describe after [Answer]: tag below)

[Answer]: A

## Q10. V1 scope boundaries

The intent defers meta-level retry, nested meta-loops, fanout resume,
concurrency limits, and push, merge, and landing.

A) Confirm the v1 boundaries: multiple sequential fanout steps allowed; no
   nested fanout (a child pipeline may not contain a fanout step); no
   fanout-level resume or crash recovery; no concurrency cap; no push, merge,
   rebase, or landing. The parent graph may express retry through `on_fail`.
   (Recommended)

B) Allow nested fanout in v1.

C) Add fanout-level resume in v1.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Nested fanout (B) adds significant complexity: recursive
orchestration, nested worktree roots, a process that is both a fanout child and
a fanout parent, cancellation and token-role handling, and page ownership. The
user's condition ("unless it adds significant complexity") therefore falls back
to A. Nested fanout is deferred.

## Q11. Remote backend behavior in v1

The step runs on the host and reads the parent repository. If the parent
backend has a remote workspace, the host may see a stale workspace. Plan 091
adds a pre-host-action export hook, but it is approved and not implemented, and
it covers marked host actions, not a new step kind.

A) V1 supports local backends only. A remote parent backend fails loudly with a
   clear message before the fanout starts. The step does not read a stale
   workspace and does not depend on plan 091. (Recommended)

B) V1 must work with remote backends. It depends on generalizing the plan 091
   export hook to the fanout step before the step can be used with a remote
   backend.

C) V1 reads the local workspace even when the parent backend is remote. The
   operator is responsible for keeping it current.

D) Other (please describe after [Answer]: tag below)

[Answer]: B, updated: plan 091 is implemented. The `before_host_action` export
hook exists in `src/fabriek/engine/stages.py` and `LiveBackendSession`. The
fanout step runs on the host and must call the existing export hook before
reading the parent repository, so remote backends with `workspace_export` work.
The hook currently covers marked host actions; the implementation must extend
the call to the fanout step. A backend that cannot export fails loudly.

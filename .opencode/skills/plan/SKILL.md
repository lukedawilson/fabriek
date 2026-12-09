---
name: plan
description: Use for writing planning docs under planning-docs/ (frontend, backend, or full-stack) with an exact file list, a dead-code removal section, a concurrency/TLA+ check when the work touches concurrency, and a two-subagent plan-review loop before the doc is handed over.
---

# Plan

Write a planning doc that follows this repo's planning-docs convention, and
validate it through a two-subagent review loop before handing it over.

**Announce at start:** "I'm using the plan skill to write and validate the planning doc."

## 1. Gather context

- The prompt is whatever the command invocation passed. Combine it with the
  conversation so far: the requirement may live in earlier turns.
- Read AGENTS.md. Planning docs are written ready: no DRAFT or not-ready
  markers, no placeholders, ASCII only (no em dash).
- Read the two newest plans in the target tier directory to match its
  conventions.

## 2. Determine the tier and load the rules

- The tier is frontend, backend, or full-stack, from the prompt. If it is not
  obvious, confirm with the user in one line before proceeding.
- Load the binding rules for the tier before writing. Rule sets are
  repo-specific; identify them from AGENTS.md and the repo's `.opencode/`
  tree, then read them in full:
  - Frontend or full-stack: the repo's frontend development rules, typically
    a `.opencode/skills/frontend-development/SKILL.md` skill plus the frontend
    lint sources it names (the load-frontend-rules set).
  - Backend or full-stack: the repo's backend coding standards, typically
    `coding-standards-ddd.yaml` at the repo root (the load-backend-rules set).
  - If the repo defines no rule set for the tier, state that in the plan's
    Assumptions and follow the repo's own conventions instead.
- Other directories (infra, spikes, user-journeys, selection docs) are not unit
  tiers; if the prompt targets one, follow that directory's existing convention.

## 3. Research the change against the tree before writing

Every fact the plan states must be checked against the repo before it is
written. Two tests per claim: could the dev agent find this by reading the
code? Will it actually go and look? Anything it could find, you find now:

- Every file path, type, method, and line reference: verify with grep/ls/read.
- Every claim about live behavior (transport state, annotation ids, serving
  routes, publishing semantics): verify against the code, or against a probe
  you can run locally. Unverifiable claims are not facts: they go in the
  Assumptions section as Unverified.
- When the unit removes a feature, machinery, or a surface: run the sibling
  sweep now (error-code members whose only readers are the removed path,
  always-null parameters, import-time registrations, tests, docs, qa fixtures,
  and scripts referencing it) and enumerate the results in the Dead code
  section with file:line.

### 3a. Complexity checkpoint

Before writing the full plan, compare the one-sentence requirement with what
the research found. If the work needs any of the following, stop and present a
complexity checkpoint inline before writing the plan:

- a new service, container, background job or scheduler
- a new secret store, credential, admin session or auth path
- a new proxy branch, controller, write guard, settings merge or data transform
- a migration, backfill, destructive cleanup or compatibility shim
- a new probe, fixture, capture harness or live external system
- more than two new subsystems, or a plan longer than roughly 150 lines

The checkpoint must state:

1. the requirement in one sentence, as the user said it
2. the smallest version that satisfies that sentence
3. every extra piece the research found, why it exists, and what it costs
4. the options: ship the smallest version, accept the extra, split the work, or stop
5. a recommendation, with the smallest version named first

Do not write the full plan until the user chooses. If the user chooses the
smallest version, delete the extra scope rather than carrying it forward.

A plan that turns a simple-sounding request into a house of cards is a planning
failure, not thoroughness.

### 3b. Concurrency check

During research, decide whether the plan introduces or changes concurrency.
Treat any of these as present:

- more than one actor, process, thread, worker, or service;
- shared mutable state, locks, leases, semaphores, leader election, or other
  coordination;
- a check-then-act sequence on an external resource;
- retries, cancellation, timeouts, orphan recovery, or idempotency that change
  observable state;
- a queue, scheduler, background worker, fan-out, or reconciliation loop;
- a resource lifecycle with create, reference, drain, delete, or recovery
  phases;
- a state machine whose transitions are not strictly serialized by one caller.

If none, the plan records `Concurrency: none` with evidence. If present, the
plan must include a `## Concurrency model` section. Do not ask the user whether to run TLA+. The check is automatic and one part.

## 4. Write the plan

- Location: `planning-docs/<tier>/<NNN>-<slug>.md` where NNN is the highest
  existing number in that directory plus one, zero-padded to three digits.
  List the directory; never guess the number.
- The doc is written ready. If a decision needs a user answer, ask first, then
  write the answer in. No placeholders survive.
- If a value the plan needs exists in a reachable system (a live site, a
  database, an API the session can query), fetch it and write the fetched
  value in. Defaults are only for values that exist nowhere: never default an
  existing value away, and never write "designer/user fills later" for data
  you could have read.
- A user decision covers exactly the field or surface it names. Extending it
  to an adjacent field or surface requires fresh evidence or a fresh answer,
  recorded as its own decision.
- ASCII only: no em dash, no non-ASCII characters.
- Sections, in order:

```markdown
# <Title> - Plan

**Goal:** one or two sentences.

**Size:** Small | Medium | Large, and one line on why.

**Tech stack:** the layers and files the unit touches.

## Evidence
What was observed that motivates this unit, with file:line or probe citations.

## Files
**Create:** `exact/path` (what it is)
**Modify:** `exact/path` (what changes and where)
**Delete:** `exact/path` (why it is dead)
**Read (context only):** `exact/path` (why the dev agent needs it)

## Design
Numbered sections, one per decision. Rejected alternatives stated with the
reason, so the dev agent does not re-litigate them.

## Concurrency model
Present only when the plan introduces or changes concurrency. Otherwise write
`Concurrency: none - <evidence>`. Name the actors, shared mutable state, locks or leases,
the state machine, check-then-act and TOCTOU paths, and the invariants that
must hold.

## Dead code to remove
Present only when the unit removes something. First paragraph:

The dev agent MUST run its own sweep, not only verify the entries below: for
every removed symbol, grep for siblings of the same kind (error-code members
whose only readers were the removed path, call sites passing an always-null
parameter, import-time registrations the removed feature no longer reaches,
tests, docs, qa fixtures, and scripts referencing it). This list is a floor,
not the set.

Then the enumerated entries with file:line from the step-3 sweep.

## Assumptions
- Verified: `<claim>` - checked against `<file:line or probe>`
- Unverified: `<claim>` - resolved in the Verification plan or accepted by the user

## Tests
Which test files and suites change, and what each new test asserts.

## Verification plan
What proves the unit landed: mechanical gates, probes, live checks. Every
Unverified assumption must be resolved here or explicitly accepted by the
user.

## Out of scope
What the unit deliberately does not do.

## Sequencing
Order relative to other units; how the unit is run (for backend and
full-stack units consumed by the fabriek, check AGENTS.md for the
plan trigger; yosk repos use `./trigger-fabriek.sh --plan <this
file>`).

## Decisions (recorded ready)
Numbered list, each decision stated as made.

## Review findings (recorded ready)
Filled in by the review loop below.
```

## 5. Review loop

Before dispatching the two reviewers, run the concurrency gate:

- If the plan records `Concurrency: none` with evidence, record `TLA+: N/A` in
  `## Review findings` and continue.
- Otherwise run `/verify-fsm --advisory --design <plan-file>` automatically.
  Do not ask the user whether to run it.
- `PASS`: record the verdict, state count, and invariants in
  `## Review findings`; continue.
- `FINDING (blocking)`: stop before the review loop. Present the counterexample
  and the candidate fix location once. Revise the plan after the user's design
  decision, then re-run.
- `UNVERIFIED`: stop before the review loop. Surface the reason once and ask
  whether to accept the risk or stop. Do not silently continue.

Only surface a TLA+ result that is a genuine finding, a missing prerequisite,
or an ambiguity that changes the design. A clean pass is recorded and does not
require a user prompt.

Dispatch two subagents in parallel (the Task tool or the session's subagent
tool), both under the strongest available model (deepseek-v4-pro here), each
with fresh context: send it the plan file path, its checklist, and read access
to the repo, nothing else. Do not include this conversation.

Agent 1, plan structure and coverage:

1. Naming alignment: every file, type, member, and line reference named by
   the plan resolves in the tree. Verify with grep/ls; report only what does
   not exist or does not match the plan's description of it. Naming checks
   only: implementation correctness is not reviewed here.
2. Scope and decisions: every decision is falsifiable and states what changes
   and what deliberately does not; rejected alternatives carry their reasons.
   A decision that would silently change behavior outside the unit's stated
   scope is Important.
3. Removal completeness: for every symbol the plan removes, are the siblings
   covered, enumerated with file:line or handed to the dev agent's mandatory
   sweep?
4. Coverage: every decision has something that implements it (Files),
   something that proves it landed (Verification plan), and a test where the
   plan commits to one; every Unverified assumption is resolved in the
   Verification plan or explicitly accepted.

Agent 2, assumptions and blind spots:

1. Assumption check: every claim about live behavior either matches the code
   or is marked Unverified with a Verification plan item. Flag claims stated
   as fact that cannot be shown to have been checked.
2. Blind spots: read the plan cold; name what the dev agent will stumble on
   that the plan does not answer. Each finding must state the consequence.
   Stay at plan level: gaps in scope, sequencing, or decisions. Do not flag
   implementation mechanics (parameter ordering, test seams, catch clauses,
   code-review correctness); the implementing agent resolves those.
3. Content fidelity: when the plan rebuilds, migrates, or remediates something
   that has existing content, query the current system and diff the plan's end
   state against its populated fields. Any field left emptier than it started
   is Critical.

Severity and stop rule:

- Critical: the plan names something that does not exist, states behavior the
  code contradicts, or requires something the system cannot do.
- Important: incomplete removal surface, an unverified assumption that changes
  the work, a decision with no test coverage.
- Minor: wording and format. Fix inline; no re-review.
- Implementation-level detail (parameter ordering, test seams, catch
  clauses, code-review correctness): not a finding for this loop. The
  implementing agent resolves it. Surface it to the user only when it
  contradicts a plan decision.
- Apply fixes to the plan, record every finding (severity, what changed, or
  why rejected) in Review findings, then re-review only if the last round had
  Critical or Important findings.
- If an applied review fix changes the concurrency model (actors, shared
  state, locks or leases, guards, transitions, or resource lifecycle),
  invalidate the TLA+ result and re-run the gate before the next review round
  or handover. Record the new verdict; a PASS from before the change is stale.
- Stop when a round returns no Critical or Important findings, or after 3
  rounds. At 3 rounds with findings remaining, stop and report to the user
  instead of patching further; the plan likely needs scope renegotiation.

The loop is plain conversation orchestration: no state file beyond the plan's
own Review findings section.

## 6. Hand over

Before handover, confirm the TLA+ verdict is current for the final plan. If a
review fix changed the concurrency model, re-run the gate and record the new
verdict.

Present the validated plan to the user. Do not run the fabriek, do
not implement, do not commit; the user decides the next step.

## Relationship to other skills

- brainstorming produces designs in docs/superpowers/specs/; writing-plans
  produces implementation plans in docs/superpowers/plans/. This skill is the
  planning-docs/ convention only. Do not route planning-docs work through
  those skills, and do not write docs/superpowers plans from this skill.

# Concurrency and TLA+ Verification

## Overview

This extension detects concurrency in a unit, records the surface explicitly,
and requires a deliberate TLA+ decision before Functional Design is approved.
It is a cross-cutting gate, not a new stage.

The gate has two parts:

1. **Application Design signal.** Record the concurrency surface in the
   application design artifact. This is evidence gathering only. Do not run
   TLA+ yet.
2. **Functional Design gate.** Write a concurrency analysis, ask the user to
   run TLA+, defer explicitly, or mark it not applicable, then run the
   verifier when chosen. A TLA+ finding blocks approval.

Use `/verify-fsm --advisory --design <functional-design-documents>` for the
design-time run. The command extracts the finite state machine from the design
documents, writes TLA+, and runs TLC. It does not need implementation source.

## When this extension applies

The gate applies to every unit from 2026-12-09 onward that executes
Functional Design. When Application Design was skipped, derive the
concurrency surface during Functional Design from the approved requirements
and intent; do not require the skipped Application Design artifact.

Classify the unit as `present` when any of these is true:

- more than one actor, process, thread, worker, or service mutates shared state;
- a lock, lease, semaphore, named lock, leader election, or distributed
  coordination is used;
- a check-then-act sequence acts on an external resource;
- retries, cancellation, timeouts, orphan recovery, or idempotency change the
  observable state;
- a fanout, queue, scheduler, background worker, or reconciliation loop is
  involved;
- a resource lifecycle has create, reference, drain, delete, or recovery
  phases;
- a state machine has transitions that are not strictly serialized by one
  caller.

Classify as `none` only with evidence that none of the above applies. A
classification of `none` must name the actors, shared state, and resource
lifecycles considered.

## Application Design: concurrency surface

Before the Application Design stage review and approval, add this section to
`application-design.md`:

```markdown
## Concurrency surface

- Actors:
- Shared mutable state:
- Locks, leases, or coordination:
- Check-then-act sequences:
- External resource lifecycles:
- Classification: none | present
- Evidence:
```

The section is mandatory even when the classification is `none`. It is the
input to the Functional Design gate. Do not run TLA+ at this stage.

## Functional Design: concurrency analysis and gate

After the Functional Design artifacts are generated, and before the stage
review and approval:

1. Create `aidlc-docs/construction/<unit-name>/concurrency-analysis.md` from
   `aidlc-docs/construction/concurrency-analysis-template.md`.
2. Re-evaluate the concurrency surface against the domain entities, business
   rules, and business logic model. Record the evidence.
3. If the classification is `none`, record the evidence, set Decision to
   `not applicable`, and continue. A `none` classification is not a missing
decision.
4. If the classification is `present`, ask the user with the `question` tool:
   - **Run TLA+ now (recommended)**
   - **Defer with an owner, reason, and follow-up**
   - **Not applicable, with a reason**
   There is no silent default. A missing answer blocks the stage.
5. If the user chooses to run, invoke:

   ```text
   /verify-fsm --advisory --design <domain-entities.md> <business-rules.md> <business-logic-model.md> <concurrency-analysis.md>
   ```

   Record the command, input files, output directory, verdict, distinct state
   count, invariants, findings, and any accepted risk in the analysis.
6. A `FINDING` is blocking. The Functional Design cannot be approved while the
   finding is unresolved. Present the finding under
   `## Concurrency/TLA+ Findings` and offer only Request Changes.
7. `UNVERIFIED` is blocking unless the user explicitly accepts the risk. Record
   the owner, reason, follow-up, and expiry or milestone.
8. `PASS` continues to the stage review and approval.
9. A defer requires an owner, reason, and follow-up. Record it as accepted
   risk. A defer without all three is blocking.

If the Functional Design later changes actors, shared state, locks, guards,
transitions, retry or cancellation behavior, or a resource lifecycle, the
analysis is stale. Re-run or update it before approval.

## Blocking findings

- The Application Design artifact has no `## Concurrency surface` section.
- The classification is missing or unsupported by evidence.
- The Functional Design artifact has no `concurrency-analysis.md`.
- A `present` classification has no run, defer, or not-applicable decision.
- A run has no recorded verdict.
- A `FINDING` is unresolved.
- An `UNVERIFIED` result has no explicit accepted risk with owner and
  follow-up.
- A defer has no owner, reason, or follow-up.
- A design change after the analysis has not been re-evaluated.

Blocking findings are listed under a `## Concurrency/TLA+ Findings` heading in
the stage completion. Do not present an Approve or Continue option while a
blocking finding remains. Resolve it by amending the design or the TLA+ model,
then re-run the relevant check. Record the resolution in `aidlc-docs/audit.md`.

## Default enforcement

- The Application Design stage review profile checks the `Concurrency surface`
  section and its evidence.
- The Functional Design stage review profile checks the analysis, the decision,
  the TLA+ verdict, accepted risks, and stale-analysis risk.
- The Stage Review Gate must be `PASS` or `PASS WITH MINOR`. A `CHANGES
  REQUIRED` result offers only Request Changes.
- A pre-extension unit records `N/A - Concurrency/TLA+ Gate not applicable
  (pre-extension unit)` and is not retrofitted. The stage review profiles skip
  only the concurrency-specific checks and blockers for that unit.

## Rules

### CONC-01: Application Design concurrency surface

The Application Design artifact includes a `## Concurrency surface` section
with actors, shared state, coordination, check-then-act paths, external
resource lifecycles, a `none` or `present` classification, and evidence.

Verification: the section exists and names the evidence for the
classification.

### CONC-02: Functional Design concurrency analysis

Functional Design creates `<unit>/concurrency-analysis.md` from the template
and re-evaluates the surface against the domain model and business rules.

Verification: the artifact exists, the classification matches the evidence, and
the stage review records it.

### CONC-03: Explicit decision

A `present` classification records one of: run TLA+ now, defer with owner,
reason, and follow-up, or not applicable with a reason. No silent skip is
allowed.

Verification: the decision field is populated and the user's choice is logged
in `aidlc-docs/audit.md`.

### CONC-04: TLA+ invocation and verdict

If the decision is run, invoke `/verify-fsm --advisory --design` on the
Functional Design documents and `concurrency-analysis.md`, and record the
structured verdict, state count, invariants, and findings.

Verification: the analysis contains the command, inputs, output directory, and
a `PASS`, `FINDING`, or `UNVERIFIED` verdict.

### CONC-05: Blocking and risk acceptance

`FINDING` blocks approval. `UNVERIFIED` blocks approval unless the user
explicitly accepts the risk with an owner, reason, and follow-up. A defer
without all fields blocks approval.

Verification: blocking findings are under `## Concurrency/TLA+ Findings`, and
any accepted risk has all required fields.

### CONC-06: Change and traceability

A change to actors, shared state, locks, guards, transitions, retry or
cancellation behavior, or a resource lifecycle invalidates the analysis and
requires a re-run or recorded update before approval.

Verification: the analysis references the current Functional Design revision
and records any re-run or refresh.

## Template

Use `aidlc-docs/construction/concurrency-analysis-template.md`.

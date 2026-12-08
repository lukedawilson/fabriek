# Stage Review Gate

## Overview

**MANDATORY cross-cutting gate for every executing AI-DLC stage.**

Every stage completion message MUST be preceded by an independent agent review. The review is tailored to the stage by a profile under `profiles/`. The review is blocking: the user approval gate MUST NOT be presented until the review status is `PASS` or `PASS WITH MINOR`.

This gate is not a new workflow stage. It is an activity attached to each existing stage, in the same way the security baseline attaches constraints to every stage.

The review exists to catch what document structure review misses: a control that is named but not wired, a capability that was silently removed, a user journey that was never designed, a security boundary that only exists in prose, and a test that proves a fake rather than the product.

## When the gate runs

Run the gate after the stage artifacts are complete and before the stage completion message is written.

| Stage | Review moment |
|---|---|
| Reverse Engineering | After the reverse-engineering artifacts are complete and before Requirements; record `N/A - intent ledger created at Requirements` |
| Requirements Analysis | After the requirements document, question answers, and intent ledger are complete |
| User Stories | After the story plan and generated stories are complete |
| Workflow Planning | After the execution plan and phase decisions are complete |
| Application Design | After all design artifacts and traceability are complete |
| Units Generation | After the unit plan and unit definitions are complete |
| Functional Design | After domain, business rule, business logic, and frontend artifacts are complete |
| NFR Requirements | After NFR requirements and tech stack decisions are complete |
| NFR Design | After NFR design artifacts are complete |
| Infrastructure Design | After infrastructure and deployment artifacts and evidence findings are complete |
| Code Generation | After Part 2 implementation, tests, and plan certification are complete |
| Build and Test | After all gate evidence and e2e results are recorded |

For a skipped stage, record `N/A - stage skipped` in the state. Do not run a review for a stage that did not execute.

## Applicability to existing units

Before dispatch, read the unit's entry in `aidlc-docs/aidlc-state.md` and the execution plan. The gate applies to units whose requirements were approved on or after 2026-12-08. A unit that predates the extension and is recorded as `not retrofitted` is exempt: record `N/A - Stage Review Gate not applicable (pre-extension unit)` in state and audit, then continue without a review. Do not invent an intent ledger for a pre-extension unit. A new unit, or a pre-extension unit that explicitly adopts the extension, requires the ledger and the review. The applicability decision is per unit and must be recorded.

Keep it DRY has its own blocking review in `construction/reuse-analysis.md`. That review satisfies the stage review requirement for the Keep it DRY stage. Record the review artifact path and session in the stage review record; do not run a duplicate review.

## Reviewer isolation

The reviewer MUST be a fresh agent with no conversation history.

The reviewer receives:

- the stage rule file
- the stage profile
- the stage artifacts
- the current requirements and intent ledger; a Requirements Analysis review uses the draft requirements, and a pre-ledger stage records `N/A - intent ledger created at Requirements`
- the upstream approved design artifacts
- for Code Generation, the diff, tests, and runtime evidence
- for Build and Test, the gate output, logs, and e2e evidence

Each reviewer MUST NOT edit artifacts, commit, push, or merge. Each reviewer writes only its own review artifact.

The main agent MUST NOT review its own work. A review performed in the main conversation does not satisfy this gate.

## Review depth

The execution plan risk rating sets review depth.

| Risk | Reviewers | Behavior |
|---|---|---|
| Critical | Two | One domain reviewer and one adversarial reviewer; both artifacts must pass |
| High | Two | One domain reviewer and one adversarial reviewer focused on omissions, contradictions, security, and false proof; both artifacts must pass |
| Medium | One | One reviewer using the stage profile |
| Low | One | One reviewer using the stage profile with a short evidence pass |

For Requirements Analysis, the execution plan does not exist yet. Use a provisional risk assessed from the intent analysis and record it in both review artifacts. Workflow Planning reconciles the provisional rating with the final execution-plan risk. For Critical and High, the reviewer artifacts are separate: `stage-review-<stage>-domain.md` and `stage-review-<stage>-adversarial.md`. A single shared file is invalid because one reviewer can overwrite the other.

The adversarial reviewer receives the same artifacts and an explicit instruction to try to break the stage's claims. It reports findings, not a second opinion on style.

## Required artifacts

The gate uses three artifacts.

| Artifact | Location | Purpose |
|---|---|---|
| Intent ledger | `aidlc-docs/inception/requirements/<unit>-intent-ledger.md` | Frozen intent baseline and every later change |
| Stage review | `aidlc-docs/construction/<unit>/stage-review-<stage>.md`, or separate `-domain.md` and `-adversarial.md` files for Critical and High risk | Findings, evidence, and gate recommendation |
| Execution plan | `aidlc-docs/inception/plans/execution-plan.md` | Risk rating and stage review depth |

Use `aidlc-docs/inception/requirements/intent-ledger-template.md` and `aidlc-docs/construction/stage-review-template.md`.

When a project has no unit number, use `intent-ledger.md` and `stage-review-<stage>.md` in the same directories.

## Intent ledger

The intent ledger is created with the Requirements Analysis stage and updated at every later stage. It is the durable answer to "did the final design preserve what the user asked for?"

The ledger MUST contain:

- a stable intent ID for every user requirement, constraint, and explicit exclusion
- the exact user wording, quoted
- the source location
- the current status
- the stage where the status last changed
- the approval reference for a removal, narrowing, or deferral
- the follow-up owner for deferred or removed work

Allowed statuses:

| Status | Meaning |
|---|---|
| preserved | The intent is present in the current design or code |
| extended | The intent is present and a compatible extension was added |
| deferred-approved | The user explicitly approved moving the intent to a named follow-up |
| removed-approved | The user explicitly approved removing the intent |

`contradicted` and `pending` are invalid at a final gate. They are valid only as intermediate findings during a review.

A removal, narrowing, or deferral without an explicit user approval reference is a Critical finding. A final design that silently drops key functionality is the exact failure this ledger prevents.

Every stage review MUST include a `Ledger delta` section. The delta is either `No changes.` or the rows whose status, wording, or approval evidence changed since the previous stage. The reviewer checks that the delta matches the artifact changes.

## Review procedure

1. Determine the stage and profile.
2. Read the execution plan risk rating and select review depth.
3. Dispatch the reviewer or reviewers using `.opencode/commands/stage-review.md` or the equivalent subagent prompt.
4. The reviewer or reviewers read the artifacts and write separate review artifacts: `stage-review-<stage>.md` for one reviewer, or `stage-review-<stage>-domain.md` and `stage-review-<stage>-adversarial.md` for Critical and High risk.
5. The main agent dispositions every finding. Critical and Important findings are fixed before the gate.
6. A focused re-review checks only the findings and the changed sections. Do not rerun the whole review.
7. Update the intent ledger with the `Ledger delta` and any approved change.
8. Record the review status, session, profile, and artifact path in `aidlc-docs/aidlc-state.md`.
9. Append the review dispatch, findings, dispositions, and user approval to `aidlc-docs/audit.md`.
10. Present the stage completion message with the review status.

## Gate status and severity

Each review artifact has one status. When two reviewers run, both must be `PASS` or `PASS WITH MINOR`; a `CHANGES REQUIRED` from either reviewer blocks the gate.

| Status | Gate behavior |
|---|---|
| PASS | Present the normal completion gate |
| PASS WITH MINOR | Present the gate; list the minor findings and their disposition |
| CHANGES REQUIRED | Do not present the Continue option; present Request Changes only |

Finding severity:

| Severity | Meaning | Gate effect |
|---|---|---|
| Critical | Missing intent, contradiction, security or data-loss boundary, unverifiable claim, or a stage artifact that cannot support the next stage | Blocking |
| Important | Incomplete evidence, missing test, missing failure path, or a design decision without a proof | Blocking |
| Minor | Wording, naming, formatting, or a non-material improvement | Non-blocking, but recorded |

Critical and Important findings MUST be fixed or explicitly accepted by the user as a recorded risk. A recorded acceptance is not a PASS for a missing intent item; the item must be deferred-approved or removed-approved in the ledger.

## Gate behavior

When the review status is `CHANGES REQUIRED`:

- the completion message MUST list every Critical and Important finding with its evidence
- the completion message MUST NOT offer "Continue to Next Stage"
- the only options are "Request Changes" and, where applicable, "Accept Recorded Risk"
- the main agent MUST NOT edit the review artifact to remove a finding

When the review status is `PASS` or `PASS WITH MINOR`, the completion message includes:

- review status
- review artifact path
- reviewer session or identifier
- counts by severity
- any accepted risks
- the intent ledger status summary

The user gate remains the normal two-option gate defined by the stage rule. The review gate is an additional precondition, not a replacement for user approval.

## Review findings

Every finding MUST include:

- a stable ID
- severity
- artifact path and section or line
- the evidence, quoted or cited
- the required change
- the test, probe, or check that would fail if the change is absent

A finding without evidence is not a finding. A finding that cannot be falsified is a preference and MUST be downgraded to Minor or removed.

The reviewer MUST check for these cross-stage failure modes:

- a capability present in the requirements and absent from the design or code
- a capability present in the design and absent from the tests
- a requirement that was narrowed to match the implementation
- a security control named in prose but not wired at the boundary
- a fake or test double that accepts behavior the real system rejects
- a claim in a summary, changelog, or completion message that the evidence does not prove
- a final design that preserves the words of the intent while removing the behavior

## Anti-doom-loop rules

- Maximum two review rounds per stage. If Critical or Important findings remain after the second round, stop and present the unresolved findings to the user.
- Do not reopen an approved upstream stage unless the current stage found a material contradiction. Record it in the ledger and ask for a decision.
- Do not use the review to restate the stage in different words.
- Do not block on style, naming, or formatting.
- Do not run the whole review again after a focused fix. Check the finding and the changed section only.
- Do not let a passing test suite excuse a missing intent item. The final Build and Test review MUST compare the ledger against the shipped behavior.

## Stage profiles

Use exactly one profile per executing stage:

- `profiles/reverse-engineering.md`
- `profiles/requirements.md`
- `profiles/user-stories.md`
- `profiles/workflow-planning.md`
- `profiles/application-design.md`
- `profiles/units-generation.md`
- `profiles/functional-design.md`
- `profiles/nfr-requirements.md`
- `profiles/nfr-design.md`
- `profiles/infrastructure-design.md`
- `profiles/code-generation.md`
- `profiles/build-and-test.md`

The profile defines the focus, evidence, mandatory checks, and blocking findings for that stage. The common rules in this file always apply.

## State and audit

Record per stage in `aidlc-docs/aidlc-state.md`:

- review status
- review artifact path
- reviewer session or identifier
- profile name
- review depth and risk
- unresolved accepted risks

Append to `aidlc-docs/audit.md`:

- the exact dispatch prompt or command
- reviewer session
- findings with severity and disposition
- user decisions on accepted risks or intent changes
- final review status

## Completion message addition

Before the normal stage completion message, add:

```text
Stage review: PASS | PASS WITH MINOR | CHANGES REQUIRED
Review artifact(s): aidlc-docs/construction/<unit>/stage-review-<stage>[-domain|-adversarial].md
Intent ledger: <preserved> preserved, <extended> extended, <deferred> deferred-approved, <removed> removed-approved
Open findings: <counts by severity>
```

When the status is `CHANGES REQUIRED`, show the findings and present only Request Changes.

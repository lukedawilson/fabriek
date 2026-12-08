# Stage Review

Run the mandatory AI-DLC stage review before a stage completion gate.

**Usage:** `/stage-review <stage> [unit]`

Valid stages: `reverse-engineering`, `requirements`, `user-stories`, `workflow-planning`, `application-design`, `units-generation`, `functional-design`, `nfr-requirements`, `nfr-design`, `infrastructure-design`, `code-generation`, `build-and-test`.

## First action

Read the rule and the stage profile in full:

- `.aidlc/aidlc-rules/aws-aidlc-rule-details/extensions/review/stage-review/stage-review.md`
- `.aidlc/aidlc-rules/aws-aidlc-rule-details/extensions/review/stage-review/profiles/<stage>.md`

Do not review from memory. Do not skip the profile.

## Applicability check

Before dispatch, read the unit's entry in `aidlc-docs/aidlc-state.md` and the execution plan. If the unit predates the extension and is recorded as `not retrofitted`, report `N/A - Stage Review Gate not applicable (pre-extension unit)`, record that in state and audit, and stop. Do not invent an intent ledger for a pre-extension unit.

## Inputs

- stage artifacts for the current stage
- current requirements and the intent ledger at `aidlc-docs/inception/requirements/<unit>-intent-ledger.md`, or `aidlc-docs/inception/requirements/intent-ledger.md` for a project-scoped workflow; a Requirements Analysis review uses draft requirements, and Reverse Engineering records `N/A - intent ledger created at Requirements`
- upstream approved design artifacts
- for Code Generation, the diff, tests, and runtime evidence
- for Build and Test, the gate output, logs, and e2e evidence
- the execution plan risk rating; for Requirements Analysis use a provisional risk assessed from the intent analysis, and for Workflow Planning use the plan's assessed risk

If the intent ledger is missing or stale, stop. Report a Critical finding. Do not invent the baseline. The only exceptions are Reverse Engineering (`N/A - intent ledger created at Requirements`) and a pre-extension unit covered by the applicability check.

## Procedure

1. Determine review depth from the risk rating. Critical and High use two reviewers; Medium and Low use one.
2. Dispatch one fresh reviewer for Medium or Low risk. Dispatch one domain reviewer and one adversarial reviewer for Critical or High risk.
3. Give each reviewer the rule, profile, artifacts, ledger or ledger-applicability note, and a read-only instruction. Do not include this conversation.
4. Each reviewer writes a separate artifact from `aidlc-docs/construction/stage-review-template.md`: `stage-review-<stage>.md` for one reviewer, or `stage-review-<stage>-domain.md` and `stage-review-<stage>-adversarial.md` for two. A shared output file is invalid.
5. Read every review artifact. Do not edit them.
6. Disposition every finding. Fix Critical and Important findings before the gate.
7. Run a focused re-review of the findings and changed sections. Do not rerun the whole review.
8. Update the intent ledger delta and any approved intent change.
9. Update `aidlc-docs/aidlc-state.md` and append the review to `aidlc-docs/audit.md`.
10. Report the status and the artifact path.

## Rules

- Maximum two review rounds per stage.
- The reviewer never edits, commits, pushes, or merges.
- The main agent never reviews its own work.
- Critical and Important findings block the gate.
- A passing test suite cannot excuse a missing intent item.
- A missing or stale ledger is Critical.
- Do not reopen an approved upstream stage unless the current stage found a material contradiction.

## Output

Report:

```text
Stage review: <status>
Review artifact(s): <path or paths>
Intent ledger: <counts by status>
Open findings: <counts by severity>
Next action: <present gate or request changes>
```

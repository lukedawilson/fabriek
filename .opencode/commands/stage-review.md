# Stage Review

Run the mandatory AI-DLC stage review before a stage completion gate.

**Usage:** `/stage-review <stage> [unit]`

Valid stages: `requirements`, `application-design`, `units-generation`, `functional-design`, `nfr-requirements`, `nfr-design`, `infrastructure-design`, `code-generation`, `build-and-test`.

## First action

Read the rule and the stage profile in full:

- `.aidlc/aidlc-rules/aws-aidlc-rule-details/extensions/review/stage-review/stage-review.md`
- `.aidlc/aidlc-rules/aws-aidlc-rule-details/extensions/review/stage-review/profiles/<stage>.md`

Do not review from memory. Do not skip the profile.

## Inputs

- stage artifacts for the current stage
- approved requirements and the intent ledger at `aidlc-docs/inception/requirements/<unit>-intent-ledger.md`, or `aidlc-docs/inception/requirements/intent-ledger.md` for a project-scoped workflow
- upstream approved design artifacts
- for Code Generation, the diff, tests, and runtime evidence
- for Build and Test, the gate output, logs, and e2e evidence
- the execution plan risk rating

If the intent ledger is missing or stale, stop. Report a Critical finding. Do not invent the baseline.

## Procedure

1. Determine review depth from the execution plan risk rating.
2. Dispatch one fresh reviewer for Medium or Low risk. Dispatch one domain reviewer and one adversarial reviewer for High risk.
3. Give each reviewer the rule, profile, artifacts, ledger, and a read-only instruction. Do not include this conversation.
4. The reviewer writes `aidlc-docs/construction/<unit>/stage-review-<stage>.md` from `aidlc-docs/construction/stage-review-template.md`.
5. Read the review artifact. Do not edit it.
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
Review artifact: <path>
Intent ledger: <counts by status>
Open findings: <counts by severity>
Next action: <present gate or request changes>
```

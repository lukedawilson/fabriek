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

- stage artifacts for the current stage; for functional design on a contracted unit include `functional-design/domain-contract.json`, the generated `domain-contract:entity-inventory`, `domain-contract:erd`, and `domain-contract:ownership` blocks in `domain-entities.md` and `erd.md`, and the recorded contract review checks
- current requirements and the intent ledger at `aidlc-docs/inception/requirements/<unit>-intent-ledger.md`, or `aidlc-docs/inception/requirements/intent-ledger.md` for a project-scoped workflow; a Requirements Analysis review uses draft requirements, and Reverse Engineering records `N/A - intent ledger created at Requirements`
- upstream approved design artifacts
- for Code Generation, the diff, the full new production surface, tests, runtime evidence, and for contracted units the recorded domain-contract checks and `## Domain contract scope` section
- for Build and Test, the gate output, logs, and e2e evidence
- the execution plan risk rating; for Requirements Analysis use a provisional risk assessed from the intent analysis, and for Workflow Planning use the plan's assessed risk

If the intent ledger is missing or stale, stop. Report a Critical finding. Do not invent the baseline. The only exceptions are Reverse Engineering (`N/A - intent ledger created at Requirements`) and a pre-extension unit covered by the applicability check.

## Procedure

1. Determine review depth from the risk rating. Critical and High use two reviewers; Medium and Low use one.
2. Dispatch one fresh reviewer for Medium or Low risk. Dispatch one domain reviewer and one adversarial reviewer for Critical or High risk.
3. Give each reviewer the rule, profile, artifacts, ledger or ledger-applicability note, and a read-only instruction. Do not include this conversation.
4. For Functional Design on a contracted unit, require the reviewer to check `functional-design/domain-contract.json` against `tools/domain-contract.schema.json` and the internal consistency rules, verify the generated `domain-contract:entity-inventory`, `domain-contract:erd`, and `domain-contract:ownership` blocks are fresh, check `Type.Member` and type-section `Member(...)` claims, and verify ownership, justifications, entry points, and service/entity balance; reject a missing, invalid, or stale contract or block. There is no executable domain-contract validator yet, so this is a reviewer check recorded with file evidence in the review artifact, not a CLI run. Legacy pre-extension units are exempt; a legacy unit that added a contract is checked the same way.
5. Each reviewer writes a separate artifact from `aidlc-docs/construction/stage-review-template.md`: `stage-review-<stage>.md` for one reviewer, or `stage-review-<stage>-domain.md` and `stage-review-<stage>-adversarial.md` for two. A shared output file is invalid.
6. Read every review artifact. Do not edit them.
7. Disposition every finding. Fix Critical and Important findings before the gate.
8. Run a focused re-review of the findings and changed sections. Do not rerun the whole review.
9. Update the intent ledger delta and any approved intent change.
10. Update `aidlc-docs/aidlc-state.md` and append the review to `aidlc-docs/audit.md`.
11. Report the status and the artifact path.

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

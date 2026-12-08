# <Unit or Project> Intent Ledger

**Status:** LIVING
**Created:** <YYYY-MM-DD>
**Owner:** <stage owner>
**Current stage:** <stage>

This ledger is the frozen intent baseline and the record of every later change. It is created with Requirements Analysis and reviewed at every stage gate.

## Rules

- Every user requirement, constraint, and explicit exclusion gets a stable ID.
- The exact user wording is quoted. Do not paraphrase it into a design term.
- Allowed statuses are `preserved`, `extended`, `deferred-approved`, and `removed-approved`.
- `contradicted` and `pending` are review findings only. They are invalid at a final gate.
- A removal, narrowing, or deferral requires an explicit user approval reference and a follow-up owner.
- A stage review must include a `Ledger delta` section. `No changes.` is valid.

## Intent baseline

| ID | User wording | Source | Status | Last changed | Approval reference | Follow-up owner |
|---|---|---|---|---|---|---|
| I-01 | <exact quote> | <file and section> | preserved | Requirements | N/A | N/A |

## Change log

| Date | ID | Change | User approval | Follow-up owner |
|---|---|---|---|---|
| <YYYY-MM-DD> | <I-xx> | <narrowed, deferred, removed, extended> | <exact quote and location> | <owner or N/A> |

## Stage delta

| Stage | Delta | Reviewer | Review artifact |
|---|---|---|---|
| Requirements | Baseline created | <session> | <path> |

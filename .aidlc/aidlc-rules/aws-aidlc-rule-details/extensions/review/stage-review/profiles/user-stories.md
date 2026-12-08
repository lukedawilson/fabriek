# User Stories Review Profile

## Focus

- User value: each story names an actor, a need, and an observable outcome.
- Coverage: every requirement and intent item is represented, and every story maps back to one.
- Acceptance: each story has testable acceptance criteria, including failure, empty, permission-denied, and cancellation cases where relevant.
- Scope: stories do not invent product scope or implementation detail.
- Contradictions: stories do not narrow or contradict the requirements or intent ledger.

## Evidence

- `aidlc-docs/inception/user-stories/` artifacts
- approved requirements and the intent ledger
- the original user request and approved scope
- the execution plan risk rating

## Mandatory checks

- Every user-facing requirement has at least one story.
- Every story maps to at least one requirement or intent item.
- Every story has an actor, an outcome, and observable acceptance criteria.
- Failure and boundary journeys are represented where the requirements imply them.
- No story silently removes or narrows an intent item.
- The ledger delta is present and consistent with the stories.

## Blocking findings

- A requirement or intent item with no story.
- A story with no requirement or intent source.
- An acceptance criterion that cannot be tested.
- A story that contradicts the requirements or ledger.
- A missing user journey that the intent explicitly requires.

## Reviewer output

Produce `stage-review-user-stories-domain.md` when this stage uses two reviewers, otherwise `stage-review-user-stories.md`, with coverage and contradiction tables.

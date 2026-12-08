# Requirements Analysis Review Profile

## Focus

- Intent fidelity: every user requirement, constraint, and exclusion is captured in the user's own vocabulary.
- Actors, outcomes, and boundaries: who uses the result, what changes for them, and what is explicitly out of scope.
- Testability: every acceptance criterion can be observed or measured.
- Contradictions between requirements, question answers, and the intent ledger.
- Missing security, privacy, data retention, compatibility, and operational constraints that the intent implies.

## Evidence

- `aidlc-docs/inception/requirements/*requirements*.md`
- the requirement verification questions and answers
- the intent ledger
- the original user request and any approved intent changes
- the provisional risk derived from the intent analysis; Workflow Planning reconciles it with the final execution-plan risk
- the draft requirements created so far; this review runs before the requirements approval gate

## Mandatory checks

- Every intent ledger row maps to at least one requirement.
- Every functional requirement has an observable acceptance condition.
- Every non-functional requirement has a measurement or a stated verification method.
- Every question answer that changed scope is reflected in the requirements and ledger.
- Every removal, narrowing, or deferral has an explicit approval reference and a follow-up owner.
- No requirement contradicts another without a recorded resolution.

## Blocking findings

- An intent item with no requirement, or a requirement that matches no intent.
- An acceptance criterion that cannot be tested.
- A material security, data, or compatibility constraint omitted from the requirements.
- A scope removal or narrowing with no recorded user approval.
- A contradiction between artifacts that the stage leaves unresolved.

## Reviewer output

Produce `stage-review-requirements.md` with a `Ledger delta` table and a finding for every uncovered or contradictory intent item.

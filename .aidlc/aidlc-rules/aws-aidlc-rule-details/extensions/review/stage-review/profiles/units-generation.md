# Units Generation Review Profile

## Focus

- Unit boundaries follow ownership and delivery slices, not file counts.
- Dependencies between units are explicit and acyclic.
- Every unit has a testable outcome and a clear completion condition.
- Cross-unit work is not hidden in a shared utility or a later undefined unit.
- The unit plan covers all requirements and the intent ledger.

## Evidence

- unit-of-work plan and unit definitions
- dependency map
- requirements, application design, and intent ledger
- execution plan risk rating

## Mandatory checks

- Every requirement belongs to at least one unit.
- Every unit has acceptance evidence and a dependency list.
- No unit is a duplicate of another.
- No dependency cycle exists.
- Every deferred intent has a named follow-up unit or is explicitly out of scope.

## Blocking findings

- A requirement with no unit.
- A unit whose completion cannot be tested.
- A dependency cycle.
- A shared unit that owns behavior from multiple domains without a boundary.
- An intent item deferred without an approved follow-up.

## Reviewer output

Produce `stage-review-units-generation.md` with a requirement-to-unit matrix and a dependency-cycle check.

# Functional Design Review Profile

## Focus

- Domain invariants and state transitions, including invalid transitions.
- Entity relationships and identity, including dependent and aggregate entities.
- Business rules that are complete, unambiguous, and enforceable.
- User journeys: happy path, empty state, error, permission denied, cancellation, retry, resume, and large or malformed input.
- Functional completeness against requirements and intent.
- Data lifecycle: creation, update, export, retention, deletion, and abandonment.

## Evidence

- `domain-entities.md`, `business-rules.md`, `business-logic-model.md`, `frontend-components.md`
- approved requirements, application design, and intent ledger
- relevant existing code and tests
- execution plan risk rating

## Mandatory checks

- Applicability: read the unit's Concurrency/TLA+ record. If it is `N/A - Concurrency/TLA+ Gate not applicable (pre-extension unit)`, skip the concurrency-specific checks and blockers below.

- Every entity has identity, ownership, lifecycle, and relationship rules.
- Every state has an allowed transition table and a terminal-state rule.
- Every business rule has an enforcement point and a test.
- Every user journey has success, failure, empty, and interruption behavior.
- Every requirement maps to a rule, flow, or journey.
- The `concurrency-analysis.md` artifact exists, records the surface classification and decision, and contains the `/verify-fsm` verdict when a run was chosen.
- Every FINDING is resolved and every UNVERIFIED result has an accepted risk owner and follow-up.
- Any concurrency-relevant design change has been followed by a re-run or refreshed analysis.
- The ledger delta matches the design changes.

## Blocking findings

- A missing invariant or an unenforced rule.
- A state transition with no defined behavior.
- A user journey with no error, empty, cancellation, or retry path where the product supports it.
- A business rule that contradicts the intent or an approved requirement.
- A removed or narrowed capability without explicit approval.
- An entity relationship that cannot support the required lifecycle.
- The concurrency analysis is missing, stale, or contradicts the Functional Design.
- A concurrency/TLA+ finding or unaccepted UNVERIFIED result is unresolved.

## Reviewer output

Produce `stage-review-functional-design.md` with a state-transition matrix, a journey matrix, and a requirement-to-rule coverage table.

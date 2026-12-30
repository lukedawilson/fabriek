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
- for contracted units (units subject to the domain-contract requirement; legacy pre-extension units are exempt): `functional-design/domain-contract.json`, `erd.md`, the generated `domain-contract:entity-inventory`, `domain-contract:erd`, and `domain-contract:ownership` blocks, and the recorded domain-contract review checks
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
- For contracted units, `domain-contract.json` exists, conforms to `tools/domain-contract.schema.json`, and passes internal consistency checks; `domain-entities.md` and `erd.md` contain the `domain-contract:entity-inventory`, `domain-contract:erd`, and `domain-contract:ownership` blocks and their contents match the contract deterministically; every backticked `Type.Member` and declared-type bullet `Member(...)` claim resolves to a declared member or public production field, constant, or enum value; and the ownership, justification, entry-point, and service/entity balance checks in DOMAIN-05 through DOMAIN-07 hold. Legacy pre-extension units are exempt; a legacy unit that added a contract is checked the same way. There is no executable domain-contract validator yet: record the review checks and file evidence in the artifact.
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
- On a contracted unit: a missing `functional-design/domain-contract.json`, a schema or internal consistency failure, a missing or stale generated block in `domain-entities.md` or `erd.md`, a backticked `Type.Member` or type-section `Member(...)` claim that does not resolve to a declared member or public production field, constant, or enum value, or a missing or unsupported service operation justification, invalid placement/entry-point evidence, service-owned entity placement, thin entity-delegation wrapper, or service/entity imbalance. Legacy pre-extension units are exempt; a legacy unit that voluntarily added a contract is checked the same way.

## Reviewer output

Produce `stage-review-functional-design.md` with a state-transition matrix, a journey matrix, and a requirement-to-rule coverage table. For a contracted unit, also include a domain-contract check table covering schema and internal consistency, generated block freshness, stale member references, ownership and justifications, entry points, and service/entity balance, with file evidence.

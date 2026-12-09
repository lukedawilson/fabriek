# Application Design Review Profile

## Focus

- Component boundaries and ownership: which component owns which behavior and data.
- Dependency direction: shared code does not import adapters, and adapters do not own orchestration.
- Seam testability: every boundary can be exercised without a real external system.
- Failure modes at component boundaries, including partial failure, retry, cancellation, and cleanup.
- Fit to requirements and intent: no component exists only to satisfy a diagram.
- Over-design and under-design: unnecessary abstraction versus a missing boundary.

## Evidence

- `components.md`, `component-methods.md`, `services.md`, `component-dependency.md`, `application-design.md`
- approved requirements and intent ledger
- relevant existing code and dependency tests
- execution plan risk rating

## Mandatory checks

- Applicability: read the unit's Concurrency/TLA+ record. If it is `N/A - Concurrency/TLA+ Gate not applicable (pre-extension unit)`, skip the concurrency-specific checks and blockers below.

- Every requirement maps to a component and a public operation.
- Every dependency arrow has a direction that matches the allowed dependency matrix.
- Every adapter boundary has at least one test seam or fake strategy.
- Every cross-component failure has an owner and a propagation path.
- No component exists only for a test or a future that is not in scope.
- The `## Concurrency surface` section exists and names actors, shared state, coordination, check-then-act paths, external resource lifecycles, a `none` or `present` classification, and evidence.
- The intent ledger delta shows no unapproved capability removal.

## Blocking findings

- Shared or core code imports an adapter, engine, view, or reporting layer.
- A boundary has no testable seam.
- Data ownership is ambiguous.
- A component diagram, method table, and dependency table contradict each other.
- A requirement has no component owner.
- A design removes or narrows an intent item without approval.
- The `## Concurrency surface` section is missing or has no evidence for its classification.

## Reviewer output

Produce `stage-review-application-design.md` with a requirement-to-component coverage table and a dependency-direction finding list.

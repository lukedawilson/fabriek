# NFR Design Review Profile

## Focus

- Concrete mechanisms that satisfy each NFR requirement.
- Capacity, scaling, timeout, retry, circuit-breaking, and degradation behavior.
- Failure isolation and blast-radius containment.
- Operational cost, configuration, and support burden.
- Traceability from each mechanism back to an NFR requirement.

## Evidence

- NFR design artifacts
- approved NFR requirements and tech stack decisions
- relevant code, manifests, and tests
- execution plan risk rating

## Mandatory checks

- Every NFR requirement has a mechanism and an owner.
- Every mechanism has a configuration boundary and a failure behavior.
- Every timeout, retry, and limit is explicit.
- Every operational dependency has a health or readiness signal.
- No mechanism silently weakens a security or data boundary.
- The ledger delta shows no unapproved narrowing.

## Blocking findings

- A control named without a mechanism.
- A mechanism that cannot meet the stated budget.
- A failure mode with no defined behavior.
- An operational dependency with no readiness or rollback path.
- A design that changes an approved NFR or intent without approval.

## Reviewer output

Produce `stage-review-nfr-design.md` with an NFR-to-mechanism matrix and a failure-behavior table.

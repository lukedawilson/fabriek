# NFR Requirements Review Profile

## Focus

- Security threat model: assets, actors, trust boundaries, credentials, least privilege, input validation, path handling, secrets, and egress.
- Performance and capacity budgets with units and measurement points.
- Reliability, availability, recovery, and failure behavior.
- Observability, logging, redaction, and audit evidence.
- Compatibility, versioning, dependency, and upgrade constraints.
- Testability of every non-functional requirement.

## Evidence

- `nfr-requirements.md`, `tech-stack-decisions.md`
- approved requirements, design artifacts, and intent ledger
- external-surface and evidence-first constraints
- execution plan risk rating

## Mandatory checks

- Every trust boundary has a named control and a negative test.
- Every credential has an owner, source, lifetime, and failure behavior.
- Every network path has a default-deny statement and an allowed-path test.
- Every performance requirement has a budget, a measurement method, and a failure threshold.
- Every reliability requirement has a failure mode, a timeout, and a recovery behavior.
- Every security control is mapped to a test or probe, not only a design assertion.
- The review includes a threat-model table.

## Blocking findings

- A credential, token, or secret with no explicit source or handling rule.
- A trust boundary with no enforceable control.
- Private, loopback, link-local, metadata, or transition-address egress that is not denied.
- An unbounded wait, retry, or resource growth path.
- A non-functional requirement with no measurement or test.
- A security baseline row marked compliant without evidence.

## Reviewer output

Produce `stage-review-nfr-requirements.md` with a threat-model table, a control-to-test matrix, and a budget table.

# Build and Test Review Profile

## Focus

- Gate evidence: commands, environment, outputs, timestamps, and exit codes.
- Real integration: Docker, LLM, cluster, storage, credentials, and egress where the unit requires them.
- Security and negative tests, not only happy-path tests.
- False-success paths: skipped tests, empty output, swallowed errors, stale caches, and unverified claims.
- Cleanup and preservation behavior after success, failure, and cancellation.
- Final intent diff against the shipped behavior.

## Evidence

- build and test instructions
- pytest, Docker, kind, AKS, and e2e output
- logs, checksums, test counts, and exit codes
- code-generation and stage review artifacts
- intent ledger
- execution plan risk rating

## Mandatory checks

- Every required gate actually ran; a skip is a failure unless the plan explicitly allows it.
- Every integration claim has a real environment result.
- Every security control has a negative test result.
- Every failure path reports failure.
- Every cleanup path removes or preserves resources as designed.
- Every intent ledger row is preserved, extended, deferred-approved, or removed-approved.
- The final intent diff has no `pending` or `contradicted` row.

## Blocking findings

- A required test skipped or not run.
- Unit tests used as proof of an integration path.
- A false-success path.
- A failed security or cleanup test.
- An unresolved intent row.
- A release claim not supported by the recorded evidence.

## Reviewer output

Produce `stage-review-build-and-test.md` with a gate evidence table, a negative-test table, and a final intent diff.

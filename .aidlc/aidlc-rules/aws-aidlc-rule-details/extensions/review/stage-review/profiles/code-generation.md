# Code Generation Review Profile

## Focus

- Production wiring: every new module has a non-test caller reachable from the product entry point.
- Old paths removed or deliberately delegated, not left as parallel implementations.
- Tests prove the production path, not a fake that accepts invalid behavior.
- Negative tests for security, containment, cancellation, cleanup, and failure.
- Claims in summaries, changelogs, and plan checkboxes match the evidence.
- The intent ledger matches the shipped behavior.

## Evidence

- the diff and changed files
- tests and test doubles
- runtime output and gate results
- code-generation plan and checkboxes
- approved requirements, design artifacts, and intent ledger
- execution plan risk rating

## Mandatory checks

- Every new abstraction has a production call site.
- Every replaced path has no remaining production call site or has an explicit delegation.
- Every fake asserts the production request and result types.
- Every security, containment, and data-loss control has a negative test.
- Every plan checkbox has file-level evidence.
- Every release claim cites a test or a probe.
- The ledger delta is empty or approved.

## Blocking findings

- A module used only by tests or other new modules.
- A production entry point still using the old implementation.
- A fake that accepts a request the real system rejects.
- A security control with no negative test.
- A missing cancellation, cleanup, or failure path.
- A summary or changelog claim that the evidence does not prove.
- An intent item silently removed or narrowed.

## Reviewer output

Produce `stage-review-code-generation.md` with a wiring table, a claim-to-evidence table, and a negative-test list.

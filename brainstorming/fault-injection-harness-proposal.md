# Fault-injection harness proposal

## Recommendation

Build the harness as one small test-infrastructure unit.

A full AIDLC unit helps if it means one unit with a requirement, a short design, a task list, and an acceptance matrix. It does not help if it repeats the 102/103 pattern: formal lifecycle model, contract registry, TLA gates, and repeated plan-review rounds. That pattern turned a test component into a subsystem and produced churn.

Use AIDLC for unit boundaries, acceptance criteria, and sequencing. Do not use formal TLA or a public contract layer for this harness.

## Goal

Provide a deterministic, fault-injecting Kubernetes and filesystem boundary that can reproduce the concurrency and lifecycle failures the plugin must survive, so the feature tests fail when a safety invariant is broken.

The harness is test infrastructure. It is not a public API, not a product feature, and not a release gate by itself.

## What it is not

- No new lifecycle engine.
- No TLA+ model or model checker.
- No contract registry or generated specification.
- No public plugin API changes.
- No mock of pure functions, local helpers, or file I/O.
- No attempt to model the full Kubernetes API.

## Scope

One fake gateway at the external boundary, with deterministic fault modes:

- Job create: success, failure, lost response, duplicate create.
- Job and pod deletion: accepted, pending, delayed, completed, lingering pod.
- PVC: UID, prepared marker, replacement with a different UID, quarantine.
- Metadata and archive: unreadable directory, permission failure, partial archive, trailing zero bytes, hard links.
- Egress: alternate IPv4 forms, multicast, reserved/transition addresses, multiple DNS answers.
- Lease and reference: lease loss, stale owner, missing reference, renewal failure.

Scenario tests for the current destructive paths, plus one optional Hypothesis stateful test if it is cheap. Pytest only.

## AIDLC unit shape

One unit, two to three days, one test-infrastructure review.

Requirement: the acceptance matrix below passes against the fake gateway, with the known-bug tests failing before the fix and passing after it.

Design: the fake gateway API, the fault modes, and the deterministic test setup. No formal state machine.

Tasks:

1. Build the fake gateway and fault controls.
2. Add the top four failure tests.
3. Add the remaining matrix tests.
4. Integrate them into the existing test suite for the feature.

Acceptance:

- Each matrix row has a test that fails when the relevant guard is removed.
- No production behavior changes except an injectable test seam if one is unavoidable.
- Tests are deterministic and use temporary directories.
- The harness does not require Java, TLA, Apalache, or a model checker.
- A developer can run it with the normal pytest command.

## Acceptance matrix

| Failure mode | Test expectation |
| --- | --- |
| Lost Job create response | A second execution is refused until the unknown intent is reconciled. |
| Duplicate Job create | Only one logical writer is accepted for the claim. |
| Stale owner after reacquisition | Stale delete and patch are refused. |
| Pending Job or lingering pod during export | Export is refused until the writer is quiescent. |
| PVC UID replacement | Adoption, reset, and deletion refuse the replacement claim. |
| Metadata read failure | Archive preparation fails closed and names the path. |
| Partial or malformed archive | Transfer is rejected; no success is recorded. |
| Tar hard links and trailing zero bytes | Valid inputs are accepted and hard-linked paths are preserved. |
| Alternate and special IPv4/IPv6 addresses | Dialing is refused or validated at the connection boundary. |
| Delayed policy or pod deletion | Cleanup waits for observed completion or reports failure. |
| Lease loss during export or cleanup | No mutation proceeds after the fence is lost. |
| Lingering transfer pod | The pod is reaped or cleanup reports failure without masking the transfer error. |

## Implementation shape

- `tests/support/fault_gateway.py`: deterministic fake gateway with `fail_next(operation, mode)` and recorded calls.
- `tests/test_unit15_concurrent_faults.py`: the matrix tests.
- Reuse the existing fake cluster or test support where it already models the boundary.
- No production code unless the gateway needs a narrow test seam.

## Sequencing

1. Build the fake gateway and the top four tests for lost create, stale owner, export quiescence, and PVC UID replacement.
2. If those tests are red on the current feature code, fix the feature and keep the tests.
3. Add the remaining matrix rows.
4. Run the normal feature test suite; do not add a separate harness CI gate.

## Risks

- A fake that is too idealized hides the failures. Build each fault mode from a real failure case, log, or review finding.
- A fake that is too complete becomes another product. Stop at the external boundary.
- A stateful test can become slow or flaky. Keep it optional and deterministic.
- The harness must not become a gate for PR #60. It supports the feature; it does not define it.

## Relationship to current work

Plans 102 and 103 and PR #62 are parked as WIP. Do not merge them as a feature gate. The feature PR #60 should use the small harness incrementally; the harness is not a prerequisite for shipping the feature.

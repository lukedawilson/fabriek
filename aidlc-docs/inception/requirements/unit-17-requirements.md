# Unit 17 Requirements - Fault-injection harness for concurrent lifecycle

> **Status: DRAFT - FUNCTIONAL REQUIREMENTS IN PROGRESS**
> Started 2026-12-12. Not approved. AIDLC requirements stage review is pending.

## Intent analysis

The user needs a harness for complex concurrent work, but the feature under test is separate. Unit 17 is a small test-infrastructure unit. It must make the known concurrent failure modes executable and reproducible before any TLA or model-checking work.

Unit 17 does not decide product behavior. It injects failures at the external Kubernetes and filesystem boundary and asserts the behavior of the real code under test.

## Request type

Test infrastructure. No public API and no product behavior change.

## Scope and complexity

- Scope: small.
- Complexity: low to medium.
- Timebox: 2 to 3 days.
- Stop condition: deliver the top four tests if the timebox expires; do not expand into a general lifecycle framework.

## Design acceptance criterion

Unit 17 is acceptable when the top four fault scenarios fail against the known broken behavior and pass after the corresponding fix, without TLA, model checkers, public API changes, or production changes beyond a narrow test seam if unavoidable.

Top four tests:

1. Lost Job create does not allow a second execution intent or writer.
2. A stale owner cannot delete or patch another owner's reference.
3. Export is refused while a Job or pod can still write.
4. A replacement PVC with a different UID is not adopted or deleted as the prepared claim.

## Ubiquitous language

- Fault gateway: a deterministic fake at the external Kubernetes/filesystem boundary.
- Lost create: the API accepted a Job create but the caller did not receive a usable response.
- Writer: a Job or pod that can still change the claim contents.
- Quiescent: no Job or pod can still write to the claim.
- UID replacement: a PVC with the same name but a different durable UID.

## Verification decisions

- Use pytest only.
- Do not use mocks for plugin logic, filesystem work, or pure functions. The fault gateway is the external-boundary fake.
- Use temporary directories and real code under test.
- Tests must be deterministic and must not depend on sleeps or wall-clock races.
- Every test must fail for the known failure mode before the fix and pass after it.
- No TLA, model checkers, or public API in unit 17.

## Functional requirements

- FR-17.1: Provide one deterministic fault-injecting fake gateway for the Kubernetes and filesystem boundary.
- FR-17.2: The fake gateway must support lost or duplicate Job create outcomes, asynchronous or lingering deletion, PVC UID replacement, metadata read failure, incomplete archive, DNS answer sets, and lease or reference loss.
- FR-17.3: Provide the top four scenario tests named in the design acceptance criterion.
- FR-17.4: Add the remaining fault-matrix scenarios only after the top four are green and the timebox allows.
- FR-17.5: Each scenario must assert the real code behavior, not the fake gateway's behavior.
- FR-17.6: Every scenario must be red against the known bug and green after the fix.
- FR-17.7: Keep the harness under test support code and one focused test module; do not add a production public API.
- FR-17.8: Do not use the harness as a gate for PR #60. It supports the feature incrementally.
- FR-17.9: The harness must be deterministic, isolated, and safe to run in the normal test suite.
- FR-17.10: Stop at the top four tests when the 2-3 day timebox expires.

## Non-functional requirements

- NFR-17.1: The focused harness suite should run in the normal pytest path with no external network or cluster.
- NFR-17.2: Test output must name the injected fault and the expected safe behavior.
- NFR-17.3: Code and docs must be ASCII with no em dash.
- NFR-17.4: The fake gateway must fail closed: an unknown or incomplete external outcome must not be treated as success.
- NFR-17.5: No consumer names appear in harness code, tests, or docs.

## Open questions

- Exact test module and support-package paths.
- Whether the existing fake gateway is sufficient or a new focused fake is required.
- Which branch or worktree holds the top four red tests.
- Whether the top four tests target the current PR #60 code or a small extraction.
- Whether any narrow production test seam is required; if so, name it before implementation.

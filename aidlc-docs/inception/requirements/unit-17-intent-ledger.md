# Unit 17 Intent Ledger

> **Status: DRAFT**
> Started 2026-12-12. This ledger records the intent basis for unit 17. It is not an approval.

| ID | Intent | Source | Status |
| --- | --- | --- | --- |
| IL-17-01 | The user needs a harness for complex concurrent work. | User, 2026-12-12 | Recorded |
| IL-17-02 | Phase 1 is an executable fault-injection harness; phase 2 is TLA+ verification. | User, 2026-12-12 | Recorded |
| IL-17-03 | The third formal-verification item, trace validation/refinement/CI, belongs to phase 2, not a third unit. | User, 2026-12-12 | Recorded |
| IL-17-04 | Unit 17 uses pytest only: no TLA, model checkers, or public API. | User and harness proposal | Recorded |
| IL-17-05 | Build the top four tests first: lost create, stale owner, export quiescence, PVC UID replacement. | Harness proposal | Recorded |
| IL-17-06 | Timebox unit 17 to 2-3 days and stop at the top four tests if it grows. | Harness proposal | Recorded |
| IL-17-07 | The harness is not a gate for PR #60; it supports the feature incrementally. | User and harness proposal | Recorded |
| IL-17-08 | TLA+ is phase 2 and is not dropped. | User, 2026-12-12 | Recorded for unit 18 |

## Open intent questions

- Does the user want unit 17 to target the current PR #60 feature branch or a separate extraction?
- Is the existing fake gateway reusable, or must unit 17 add a new focused fake?
- Are the top four test definitions accepted as written in `unit-17-requirements.md`?

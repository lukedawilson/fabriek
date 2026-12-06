# Unit-7 Code Summary - Test Seam and Stage Execution

- `tests/support/host_backend.py` is the test-only host-process backend. It is
  never exported from the runtime package and never user-selectable.
- `tests/test_stage_executor_path.py` proves command, sandbox-action, and agent
  terminal paths call the shared `StepExecutor`, and runs a real command stage
  through the real registry, the real composition path, and the host backend.
- `tests/test_run_lifecycle.py`, `tests/test_core_run_model.py`, and
  `tests/test_core_run_legacy.py` cover run identity, transitions, projection
  round trips, resume, and the untouched v1 boundary.
- `tests/test_unit7_pbt.py` covers run projection round trips, step-outcome
  invariants, attempt identity, fanout aggregation, registry uniqueness,
  snapshot consistency, execution request/result facts, step-result stability,
  and view payload stability.

- `aidlc-docs/construction/unit-7/code/targeted-verification.md` records the
  refactor-specific matrix for step kinds, resume, cancellation, projection,
  and dependency guards. qa-e2e remains the fanout integration smoke test.

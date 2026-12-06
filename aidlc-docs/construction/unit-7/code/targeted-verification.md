# Unit-7 Targeted Verification - Refactor-Specific Tests

**Status:** Recorded 2026-12-06 at commit `71b490a`.

## Why this matrix exists

`qa-e2e.sh` is the local fanout happy path: real CLI, real Docker, real LLM,
real worktrees, live pages, v2 checkpoints, verdicts, artifacts, and SIGINT
cleanup. It is a valuable integration gate, but its pipeline uses only agent
steps (`write`, `verify`) and stops after a successful run.

The matrix below covers the refactor-specific paths that qa-e2e does not
exercise: all step kinds, resume, prompt cancellation, checkpoint projection,
and dependency direction. These tests are part of the normal non-Docker and
Docker verification, not a replacement for qa-e2e.

## Step kinds

| Test | What it proves |
|---|---|
| `tests/test_stage_executor_path.py::test_command_stage_routes_through_shared_executor` | Command steps call the shared `StepExecutor` through the run-scoped session. |
| `tests/test_stage_executor_path.py::test_action_stage_routes_through_shared_executor` | Sandbox action steps use the same executor path. |
| `tests/test_stage_executor_path.py::test_agent_terminal_routes_through_shared_executor` | Agent terminal execution uses the shared executor, not a second execution path. |
| `tests/test_stage_executor_path.py::test_brief_terminal_routes_through_shared_executor` | Brief terminal execution uses the shared executor. |
| `tests/test_stage_executor_path.py::test_commit_action_never_uses_shared_executor` | The trusted host-side commit action stays in the stage layer and does not enter the sandbox executor. |
| `tests/test_stage_executor_path.py::test_command_stage_records_an_attempt` through `test_commit_action_records_an_attempt` | Each stage kind records a production attempt with the expected outcome. |
| `tests/test_stage_executor_path.py::test_host_backend_runs_a_real_stage_through_composition` | A real command stage runs through the real registry, composition root, and host backend. |

## Resume

| Test | What it proves |
|---|---|
| `tests/test_graph.py::test_resume_from_crash` | A crashed run resumes from its checkpoint. |
| `tests/test_graph.py::test_resume_after_hard_failure_reenters_failed_step` | A hard failure resumes at the failed step. |
| `tests/test_graph.py::test_resume_via_stream_continues` | Resume works through the streaming path as well as invoke. |
| `tests/test_graph.py::test_resume_applies_max_attempts_override` | A resumed run keeps the CLI retry budget. |
| `tests/test_graph.py::test_crash_resume_reruns_prelude_step` and the related prelude tests | `rerun_on_resume` steps run exactly once before re-entry. |
| `tests/test_core_run_model.py::test_resume_from_restores_and_sets_entry_point` | The shared Run restores its entry point and running status. |
| `tests/test_core_run_model.py::test_resume_restores_the_invocation_counter` | Invocation numbers continue after resume. |
| `tests/test_run_production_attempts.py::test_checkpoint_step_attempts_survive_a_resumed_run` | Production step attempts survive a checkpoint round trip. |

## Cancellation

| Test | What it proves |
|---|---|
| `tests/test_run_lifecycle.py::test_sigterm_reaches_the_run_interruption_path` | SIGTERM enters `run_pipeline`, cancels the live backend session promptly, and does not wait for a 20 second command to finish. |
| `tests/test_run_lifecycle.py::test_interruption_checkpoint_update_does_not_duplicate_an_attempt` | The interruption checkpoint update does not duplicate an already recorded attempt. |
| `tests/test_run_lifecycle.py::test_interruption_marks_the_live_run_cancelled_and_closes_the_session` | Cancellation closes the run-scoped session. |
| `tests/test_repo_fanout.py::test_interrupted_finish_cancels_the_shared_aggregate` | An interrupted fanout reports CANCELLED in the shared aggregate. |
| `tests/test_repo_fanout.py::test_repo_keyboard_interrupt_uses_parent_grace` | A local fanout interrupt uses the parent termination grace period. |

## Projection

| Test | What it proves |
|---|---|
| `tests/test_core_run_model.py::test_projection_populates_completed_step_results` | Completed attempts become `step_results`; incomplete attempts do not. |
| `tests/test_core_run_model.py::test_projection_round_trip_preserves_timestamps_and_pipeline` | `started_at`, `finished_at`, and `pipeline` survive projection and reverse projection. |
| `tests/test_core_run_model.py::test_projection_round_trip_preserves_step_attempts` | Step attempts, including incomplete ones, survive the checkpoint projection. |
| `tests/test_run_production_attempts.py::test_loop_state_carries_pipeline_and_run_timestamps` | The production `LoopState` declares the pipeline and timestamp channels. |
| `tests/test_run_production_attempts.py::test_terminal_run_hydrates_from_the_final_state` | Terminal hydration preserves pipeline, docs in `extra`, and the final attempt record. |
| `tests/test_run_production_attempts.py::test_old_v2_checkpoint_without_step_attempts_resumes_empty` | Older v2 checkpoints without attempt records still load safely. |

## Dependency guards

| Test | What it proves |
|---|---|
| `tests/test_core_import_direction.py::test_core_never_imports_an_adapter_engine_viz_or_reporting` | Core does not import engine, viz, reporting, or an adapter. |
| `tests/test_core_import_direction.py::test_new_core_modules_import_only_stdlib_or_core` | New shared modules keep the standard-library and core dependency rule. |
| `tests/test_core_import_direction.py::test_core_has_no_dynamic_adapter_imports` | Core has no dynamic adapter import escape. |
| `tests/test_core_import_direction.py::test_guard_resolves_relative_and_aliased_imports` | Relative and aliased imports are resolved before the forbidden-prefix check. |
| `tests/test_core_import_direction.py::test_runtime_import_of_core_reaches_no_adapter_package` | Importing core at runtime loads no adapter package. |
| `tests/test_core_import_direction.py::test_backend_adapter_never_imports_engine_viz_or_reporting_statically` | The Docker adapter imports core only. |
| `tests/test_engine_import_direction.py::test_engine_non_composition_modules_never_import_a_backend_package` | Only `engine/compose.py` and `engine/cli.py` may import the backend package. |
| `tests/test_engine_import_direction.py::test_guard_resolves_relative_and_aliased_backend_imports` | The engine guard catches relative and aliased backend imports. |

## Commands

Targeted refactor suites:

```bash
PYTHONPATH=src .venv/bin/python -m pytest \
  tests/test_stage_executor_path.py \
  tests/test_graph.py \
  tests/test_run_lifecycle.py \
  tests/test_run_production_attempts.py \
  tests/test_core_run_model.py \
  tests/test_core_import_direction.py \
  tests/test_engine_import_direction.py \
  tests/test_repo_fanout.py \
  -q
```

Full gates:

```bash
PYTHONPATH=src .venv/bin/python -m pytest tests/ -m "not docker" -q
PYTHONPATH=src .venv/bin/python -m pytest tests/ -m docker -q
python3 tools/check_no_em_dash.py
PYTHONPATH=src .venv/bin/python -m pytest tests/test_repo_ascii.py -q
```

## Current evidence

- Full non-Docker suite: `2281 passed, 1 skipped, 18 deselected`.
- Docker-marked suite: `18 passed`.
- Seven-review targeted suite: `144 passed`.
- qa-e2e: in-repo scenario passed; the cross-repo scenario reached a passing
  run, but its log assertion `line.startswith("[beta]")` can miss a child
  line concatenated after an alpha output line. That is a test-harness
  assertion issue, not a product regression.

## Remaining qa-e2e gap

qa-e2e still does not replace the real Docker plus real LLM end-to-end gate in
Step 12. The matrix above is the mandatory refactor regression; qa-e2e remains
the integration smoke test for the fanout journey.

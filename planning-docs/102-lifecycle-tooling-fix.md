# Lifecycle contract tooling trust-core repair - Plan

> **Status: APPROVED** (per `planning-docs/README.md`: plans are authored as the approved record, keep APPROVED while work is in flight, and flip to COMPLETED only when every deliverable is on main).
>
> **Review state: second-round corrections applied, third round required.** Two fresh-context second-round reviewers completed and found one Critical and fourteen further Important and Minor issues. All are applied in this revision and recorded under Review findings. The plan review loop is not complete: a fresh two-reviewer third round must pass before handover. The `/verify-fsm --advisory --design planning-docs/102-lifecycle-tooling-fix.md` gate PASSED with 198 generated and 69 distinct states, depth 8, invariants `TypeOK`, `NoDeadlock`, `SingleWriter`, `ClaimDeleteQuiescent`, `ClosedComplete`, and `NoUnresolvedActive`, and no counterexample; the design gate is Verified. The plan is not handover-ready until the third two-reviewer round passes.

**Goal:** Make the PR #62 lifecycle verification harness unable to report green while a lifecycle violation exists. Rewrite the trust core (state observation, failure postconditions, trace validation, state-machine refusal handling, and environment deletion semantics) and apply the remaining inline fixes from review 6303457908, without changing PR #60 or adding the harness to it.

**Size:** Large. Seventeen PR review findings plus the plan-review corrections from two reviewer rounds across the engine, state machine, trace validator, predicate compiler, fake gateway, tool adapters, and the hand-written TLA+ environment; eleven production modules and eight existing test modules change, one production module and four test modules are added, and the generated TLA+ artifacts plus the README are updated.

**Tech stack:** Python 3.12, `icontract`, `hypothesis` stateful testing, `transitions`, `deal`, `crosshair-tool`, TLA+/TLC 1.7.4, Apalache 0.63.0, pytest.

## Evidence

PR #62 head `5df8afb` adds `tools/lifecycle` and the two top-level wrappers. The current suite is green: 106 tests pass when `tests/test_adapters.py` is excluded because no model checker is installed in the worktree. The current generated model also passes TLC with 2,574 distinct states. Reviewer reruns measured 2,714 distinct states with pending claim and policy deletion, and 2,474 when the `DeleteClaim` quiescence guard is added as well; the count is recorded, not used as a success criterion. Both head results are false confidence: the defects below are reachable and were reproduced against the head tree.

Review `6303457908` contains 17 findings, 10 High and 7 Medium. The defect groups and the disposition chosen by the user are:

| # | Severity | Location at `5df8afb` | Defect | Disposition |
| --- | --- | --- | --- | --- |
| 1 | High | `tools/lifecycle/lifecycle_core/engine.py:167-176` | Every non-reconciliation action is refused while a create outcome is unknown, including `LoseLease`, so the engine cannot record lease loss where the generated model permits it. Reproduced: `PrepareClaim`, `CreateJob(fault="create_lost")`, then `LoseLease` raises `UnresolvedIntentError`. | Core rewrite |
| 2 | High | `engine.py:178-186`, `:241-247` | The handler receives the live mutable state; validation checks only the returned mapping. Reproduced: `ctx.state.expected_entries = 99` persists and no undeclared write is reported. | Core rewrite |
| 3 | High | `engine.py:196-203`, `:204-222` | A failed effect without a failure postcondition discards its observations. Reproduced: `CompleteJob(fault="execution_failed")` leaves `job_status="active"`, `pod_status="running"`, `writers=1`, while `K8sCompleteJobEffect` models `failed`/`gone`/`0`. | Core rewrite |
| 4 | High | `tools/lifecycle/lifecycle_core/example.py:471-505` | `DeleteClaim` has no writer or pod quiescence guard. Reproduced: `PrepareClaim`, `CreateJob`, `BeginCleanup`, `DeleteClaim` sets `claim_deleted=1` with `writers=1` and `pod_status="running"`. | Inline fix |
| 5 | High | `tools/lifecycle/lifecycle_core/helpers.py:29-38` | `is_global` alone accepts multicast. Reproduced: `all_globally_routable(("224.0.0.1",))` returns `True`; `224.0.0.0/4` and `ff00::/8` are globally scoped multicast, not routable unicast. | Inline fix |
| 6 | High | `tools/lifecycle/lifecycle_core/machine.py:73-78`, `engine.py:211-218` | The machine catches `LifecycleContractError` broadly, and the engine restores the before-state on `InvariantViolation`. Reproduced: an invariant violation raises, then `engine.state` is restored to the legal value, so the machine assertion and Hypothesis invariants pass. | Core rewrite |
| 7 | High | `tools/lifecycle/lifecycle_core/predicates.py:302-313` | Every comparison renders its right operand as a set. Reproduced: `(1, 2) == (1, 2)` compiles to `(<<1, 2>> = {1, 2})`, which is false in TLA+ while true in Python. | Core rewrite, parity |
| 8 | High | `tools/lifecycle/lifecycle_core/trace_validate.py:28-69` | Steps are checked independently; a trace may jump between unrelated snapshots. Reproduced: mutating the before-state of a later step to `claim_uid="uid-new"` produces no error. | Core rewrite |
| 9 | High | `trace_validate.py:60-68` | Either target is accepted, so the declared conditional transition is ignored. Reproduced: `Export` with `archive_complete=0` and target `Exported` produces no error, although the engine and TLA+ require `Quarantined`. | Core rewrite |
| 10 | High | `trace_validate.py:45-68` | Only the lifecycle label is checked; post-state invariants, frame conditions, and effect changes are ignored. Reproduced: a `CreateJob` step with `writers=2` produces no error. | Core rewrite |
| 11 | Medium | `tools/lifecycle/lifecycle_core/faults.py:405-421` | `PutReference` declares `metadata_read_failed` but handles only `stale_owner`, so the declared fault reports success and writes `reference_present=1`. Reproduced. | Inline fix |
| 12 | Medium | `machine.py:25-52` | No rule is applicable in `Closed`; a successful cleanup takes fewer than 15 steps, so Hypothesis rejects a valid completed lifecycle with "No progress can be made". | Core rewrite |
| 13 | Medium | `machine.py:95-108` | `st.sampled_from(...)` in a Python default is not drawn because `rule()` supplies no arguments; the gateway receives the strategy object. Reproduced: a recording gateway sees a `SampledFromStrategy`, and no string-valued fault branch runs. | Core rewrite |
| 14 | Medium | `predicates.py:270-273` | `StateField.tla_name` is ignored by predicate compilation; a field `writers` with TLA name `WriterCount` is declared as `WriterCount` but guards emit `writers`. | Core rewrite, parity |
| 15 | Medium | `tools/lifecycle/lifecycle_core/tla_tools.py:126-144`, `:191-206`, `:261-276` | Relative paths are forwarded while the subprocess changes into the model directory. Reproduced with a fake `java`: `spec/Lifecycle.tla` and `spec/Lifecycle.cfg` are passed to a process whose cwd is `spec/`. | Inline fix |
| 16 | Medium | `tla_tools.py:278` | CrossHair exit code 0 is treated as a pass. Reproduced with a fake executable that prints `UNKNOWN` and exits 0: `CrosshairResult.passed` is `True`. | Inline fix |
| 17 | Medium | `tools/lifecycle/spec/KubernetesEnv.tla:151-163` | `K8sDeleteClaimEffect` and `K8sDeletePolicyEffect` always complete deletion, while the fake gateway preserves the resource for `delete_delayed` and `policy_lingering`. TLC never explores accepted-but-pending cleanup; the head run has 2,574 distinct states, and the count is not evidence of coverage. | Core rewrite, model |

Additional facts verified against the tree:

- PR #60 head is `loop/fanout/unit-15` at `1821c4b`. `tools/lifecycle`, `tools/check_lifecycle_contract.py`, `tools/generate_lifecycle_tla.py`, and `brainstorming/lifecycle-core-failure-model-proposal.md` are absent from that worktree. PR #60 must stay that way.
- Plan numbering verified across all local branches and worktrees: plans 097-100 exist on the unit-15 branch, plan 101 exists only in the PR #60 worktree as `planning-docs/101-lifecycle-owner.md`, and 096 is unused. The user named 102; 102 is free and avoids a collision with the in-flight unit-15 numbering. Recorded deviation: the skill's default location uses a tier subdirectory and a three-digit number, but this repository keeps numbered plans flat, so the path is `planning-docs/102-lifecycle-tooling-fix.md`.
- `tools/lifecycle/pyproject.toml:10-16` pins the runtime dependencies; `:35-36` sets `testpaths = ["tests"]`.
- `tools/lifecycle/README.md:49-53` is the supported setup path; `:63-70` are the test commands; `:82-92` installs TLC and Apalache; `:94-98` explains the tlapy placeholder.
- `tools/lifecycle/install_model_checkers.sh:12-28` downloads TLC 1.7.4 and Apalache 0.63.0 into `tools/lifecycle/.tools/`.
- `BeginCleanup.from_states` includes `Quarantined` at `tools/lifecycle/lifecycle_core/example.py:378` and `spec/Lifecycle.tla:170`, so `Quarantined` currently has an outgoing action. `Closed` is the only state with no outgoing action. The plan removes `Quarantined` from that `from_states` tuple so `Quarantined` becomes terminal; it does not remove the `Quarantined` state.
- The installed `crosshair-tool` 0.0.117 run as `crosshair check lifecycle_core.helpers.all_globally_routable` exits 0 with empty output; with `--report_all` it prints `info: Not confirmed.` `at_most_one` prints `info: Confirmed over all paths.` Exit 0 alone is therefore not evidence of a pass.

## Files

**Create:**

- `tools/lifecycle/lifecycle_core/observation.py` - immutable `StateSnapshot`, `snapshot_state`, and `resolve_target`. One target-selection function is shared by the engine and the trace validator so the two cannot drift.
- `tools/lifecycle/tests/test_state_observation.py` - snapshot immutability, declared-write enforcement, failed-effect application, fail-closed selection, no restore on invariant violation, unknown-create admission.
- `tools/lifecycle/tests/test_trace_validate.py` - continuity, computed target, frame, effect provenance, post-state invariants, negative mutations, and the two trace tests moved out of `tests/test_adapters.py` (`:123-141`). Every step fixture carries `changes`.
- `tools/lifecycle/tests/test_trust_negatives.py` - at least one test per finding that currently reports green on a violation; each test fails on the head tree and passes only after the corresponding fix.
- `tools/lifecycle/tests/test_fault_coverage.py` - every declared `(action, effect, fault)` triple is handled by the gateway method, and an unhandled fault raises.

**Modify:**

- `tools/lifecycle/lifecycle_core/engine.py` - pass an immutable snapshot; expose a read-only `state` property over `_state`; detect direct live-state mutation; apply failed-effect changes; select targets through `resolve_target`; remove restore-on-invariant; record every ledger outcome; apply the unresolved-intent policy; resolve the ledger from the post-state; record effect changes in the trace; make `is_allowed` use the same admission logic as `execute`.
- `tools/lifecycle/lifecycle_core/spec.py` - add `ActionSpec.allowed_during_unresolved`; add `EffectSpec.gateway_method`; return a Python-name to TLA-name mapping from `_field_names`; reject `destructive and (allowed_during_unresolved or reconciles)` in `_validate_action`; add an explicit `terminal_states` declaration to `finalize`, expose it as `LifecycleRegistry.terminal_states`, and reject any action whose `from_states` intersects it; pass the mapping to `compile_predicate`.
- `tools/lifecycle/lifecycle_core/predicates.py` - use `StateField.tla_name` for unprimed and primed references; render the right operand as a set only for `in` and `not in`; reject list literals so Python list/tuple equality differences cannot hide a TLA+ mismatch.
- `tools/lifecycle/lifecycle_core/trace_validate.py` - stateful step validation: continuity, recorded versus computed target, frame, effect provenance, post-state invariants, and failure-outcome consistency.
- `tools/lifecycle/lifecycle_core/machine.py` - catch only expected refusals; make every rule precondition call `engine.is_allowed(action_name)`; use the registry's declared terminal states for the stuttering rule; register fault strategies through `rule(fault=...)`; expose `_fault_strategy` for coverage tests.
- `tools/lifecycle/lifecycle_core/faults.py` - add `HANDLED_FAULTS`, `UnhandledFault`, and `_require_handled`; add the `PutReference(metadata_read_failed)` branch; handle `BeginCleanup`'s declared faults explicitly; keep every fault response deterministic.
- `tools/lifecycle/lifecycle_core/helpers.py` - reject `ipaddress` multicast before accepting a globally routable address.
- `tools/lifecycle/lifecycle_core/example.py` - remove `Quarantined` from `BeginCleanup.from_states` (`:378`); declare `terminal_states=("Closed", "Quarantined")` in `finalize`; add writer and pod quiescence guards to `DeleteClaim`; set `allowed_during_unresolved=True` on `LoseLease` and `RefreshClaimMetadata`; set `gateway_method` on the `read_job` and `observe_cleanup` effects.
- `tools/lifecycle/lifecycle_core/contracts.py` - remove the duplicate `check_invariants` helper and its export; keep the exception re-exports used by tests.
- `tools/lifecycle/lifecycle_core/checker.py` - extend `_check_fault_hooks` to require every action fault to be handled by at least one of the action's effect gateway methods and every `FaultSpec.gateway_method` to exist in `HANDLED_FAULTS`; assert that no declared terminal state appears in an action's `from_states`, and, when any terminal states are declared, that the declared set equals the states with no outgoing action.
- `tools/lifecycle/lifecycle_core/tla_tools.py` - resolve executable, JAR, model, and configuration paths before changing cwd; run CrossHair with `--report_all`; add `CrosshairResult.status` and a derived `passed` property; parse `info: Confirmed over all paths.`, `info: Not confirmed.`, `UNKNOWN`, `counterexample`, and `No issues found`; empty or unconfirmed output is `unknown`.
- `tools/lifecycle/spec/KubernetesEnv.tla` - allow pending claim and policy deletion; remove unused constants; keep job and pod asynchronous deletion.
- `tools/lifecycle/spec/Lifecycle.tla` - regenerate from the registry after the `DeleteClaim` guard, the `BeginCleanup` `from_states` change, and the predicate changes. Do not hand-edit.
- `tools/lifecycle/spec/Lifecycle.cfg` - regenerate; the invariant list is unchanged, but the drift check owns the file.
- `tools/lifecycle/README.md` - document snapshot semantics, failed-effect outcomes, trace checks, CrossHair status (`--report_all`, no confirmation is not a pass), pending deletion in the environment model, and the terminal-state rule.
- `tools/lifecycle/tests/test_contracts.py` - update the fence-invariant test to use a pre-seeded `Executing` state with `lease_held=0` and assert the violating counter (`mutations_after_lease_loss=1`) is not restored; add multicast coverage.
- `tools/lifecycle/tests/test_fault_matrix.py` - update cleanup sequences for the new `DeleteClaim` guard; add `CompleteJob(execution_failed)`, `LoseLease` after a lost create, `PutReference(metadata_read_failed)`, and delete-claim-while-active tests; replace direct `engine.state` assignments with pre-seeded states, including a pre-seeded `Cleaning` state for the reused-UID case.
- `tools/lifecycle/tests/test_predicates.py` - tuple/set rendering, `tla_name` mapping, list rejection, registry-to-predicate mapping.
- `tools/lifecycle/tests/test_registry.py` - new `allowed_during_unresolved`, `gateway_method`, destructive-reconcile rejection, and terminal-state source rejection tests.
- `tools/lifecycle/tests/test_state_machine.py` - expected-refusal propagation, terminal stutter, rule preconditions using `engine.is_allowed`, fault strategy contents, non-None fault drawing, rule reachability.
- `tools/lifecycle/tests/test_tla_generator.py` - `tla_name` guard rendering, pending claim/policy model assertions, generated `DeleteClaim` quiescence guard, generated `BeginCleanup` state set excluding `Quarantined`, updated marker list (only `MetadataStatuses` is asserted at `:101`).
- `tools/lifecycle/tests/test_checker.py` - fault-handling coverage, terminal-state source and set-mismatch checks, and existing checker cases.
- `tools/lifecycle/tests/test_adapters.py` - path-resolution fake executables, CrossHair status cases (including empty output and `--report_all` `Not confirmed`), the real CrossHair confirmed and inconclusive cases, and the real TLC/Apalache runs. The two trace tests at `:123-141` move to `test_trace_validate.py`, and the imports only they use are removed.

**Delete:**

- The invariant rollback call `self._restore(before)` (`engine.py:213-214`) and the general-rollback role of `LifecycleEngine._restore` (`:249-251`). The undeclared-write path keeps a snapshot restore, but the invariant handler must not call it: a transition that was applied and then violates an invariant must stay visible, because restoring it hides the counterexample from the state machine.
- The broad `except LifecycleContractError` in `machine._step` (`machine.py:73-78`). It treats `InvariantViolation` and `UndeclaredWrite` as ordinary refusals.
- `contracts.check_invariants` and its `__all__` entry (`contracts.py:24-32`, `:42`). It has no callers and duplicates the engine's invariant path.
- The unconditional claim and policy deletion assignments in `KubernetesEnv.tla:152` and `:159`; replace them with pending-or-complete branches.
- The `Quarantined` member of `BeginCleanup.from_states` (`example.py:378`, mirrored in `spec/Lifecycle.tla:170`). It is the only outgoing action from that state; removing it is what makes `Quarantined` terminal. Sibling check: every `from_states` entry across the registry, every action reachable from `Quarantined` in the generated TLA+, and the terminal tests in `test_state_machine.py`.
- The unused model constants `MetadataStatuses`, `JobStatuses`, and `PodStatuses` (`KubernetesEnv.tla:56`, `:60-61`). They are declared but never referenced; only `MetadataStatuses` is asserted, at `tests/test_tla_generator.py:101`, and that marker must be removed. `JobStatuses` and `PodStatuses` have no test assertion.
- The `is_global`-only acceptance in `helpers.py:36-37`; replace it with an explicit multicast rejection.
- The `returncode == 0` pass rule in `tla_tools.py:278`; replace it with status parsing.
- The `failed effect with no postcondition` early return in `engine.py:196-203`; replace it with apply-and-transition.
- The live `state` field on `ActionContext` (`engine.py:52-57`); replace it with the immutable snapshot.

**Read (context only):**

- `brainstorming/lifecycle-core-failure-model-proposal.md` (`:140-153` runtime owner, `:183-203` invariant set, `:241-257` executable model, `:290-305` acceptance criteria).
- `tools/lifecycle/spec/FilesystemEnv.tla` for the export model that must remain unchanged.
- `tools/lifecycle/tests/test_repo_rules.py` for the ASCII rule.
- `planning-docs/095-per-run-fanout-environment.md` for the repo plan conventions.
- `coding-standards-ddd.yaml` for the backend rules.

## Design

### 1. Immutable state observation

`observation.py` defines `StateSnapshot`, a frozen mapping with attribute access and an `as_dict()` copy. `snapshot_state(state)` deep-copies `state.as_dict()` and wraps it so handlers can read `ctx.state.expected_entries` exactly as today but cannot assign. `ActionContext.state` becomes a `StateSnapshot`. `LifecycleEngine` keeps the mutable object in `_state` and exposes `state` as a fresh read-only snapshot property, so no caller can mutate the live object between dispatches. Tests that need a seeded state construct the state object first and pass it to the engine; they do not mutate `engine.state`.

`LifecycleEngine._execute_checked` captures `before = snapshot_state(self.state)` before calling the handler. After the handler returns, it asserts `self.state.as_dict() == before.as_dict()`. A difference is `UndeclaredWrite`: the engine restores `before` because no declared effect result was accepted, records `undeclared_write`, and raises. This is the one restore path; it never restores an invariant violation (section 3).

`EffectResult.changes` remains the only mutation channel. The engine validates every key against `action.writes - {"lifecycle_state"}`, rejects unknown state fields and non-string keys, then applies all changes. `_validate_changes` runs before any mutation, so a rejected change leaves the state untouched. A handler that returns a non-`EffectResult` records `invalid_effect_result` in the ledger and raises before any mutation.

`TraceStep` gains `changes: Mapping[str, Any]` holding the validated effect changes. The trace is the audit record of what the handler observed, not just the before and after snapshots.

### 2. Failure postconditions and target selection

`observation.resolve_target(action, before, changes, outcome)` returns a `TargetDecision(target, failure_observed)` and is used by both the engine and `trace_validate`. It builds a provisional after-state from `before` plus `changes` without touching the live object, then:

1. Evaluates `action.failure_postcondition` on the provisional state when present.
2. Rejects an action that declares a failure state without a postcondition or a postcondition without a failure state; the registry already enforces this pairing, and the resolver asserts it.
3. If `outcome == "failed"` and a postcondition is present but false, raises `EffectFailed` before any mutation. A failed effect that does not produce its declared fail-closed state is an unfenced failure, not a successful transition.
4. Selects `failure_state` when the postcondition is true, otherwise `to_state`.
5. Returns `failure_observed=True` when the postcondition selected the failure state.

The engine then applies `changes`, sets `lifecycle_state` to the selected target, records the ledger outcome, and appends the trace step. Outcome semantics:

| Observed outcome | Postcondition | Target | `applied` | Ledger outcome |
| --- | --- | --- | --- | --- |
| success | absent or false | `to_state` | true | success |
| success | true | `failure_state` | true | fail_closed |
| failed | absent | `to_state` | true | failed |
| failed | true | `failure_state` | true | failed |
| failed | false | none; raises `EffectFailed` | false | failed |
| unknown | absent or false | `to_state` | true | unknown |
| unknown | true | `failure_state` | true | unknown |

A failed effect with no postcondition is not a refusal. It is an observed execution failure whose state changes must be applied and traced. `CompleteJob(execution_failed)` therefore ends in `Executing` with `job_status="failed"`, `pod_status="gone"`, `writers=0`, matching `K8sCompleteJobEffect`.

When a successful effect is fail-closed, the engine records `fail_closed` as both the `ExecutionResult` outcome and the `TraceStep` outcome. This keeps the ledger, the result, and the trace consistent; the trace validator accepts `fail_closed` and recomputes the same target from the after-state.

### 3. Invariant propagation

After the target is applied, the engine checks every registered invariant against the live state. On failure it records `invariant_violation` in the ledger, appends the trace step with the violating after-state, and raises `InvariantViolation`. It does not restore the before-state and does not convert the error to a refusal. The appended `TraceStep` keeps the effect outcome (`success`, `failed`, `fail_closed`, or `unknown`); `invariant_violation` is a ledger-only outcome and is not an accepted `TraceStep` outcome. `test_invariant_violation_trace_keeps_effect_outcome` asserts that split.

The Hypothesis machine lets `InvariantViolation`, `UndeclaredWrite`, and `EffectFailed` propagate out of `_step`; the run fails with the raised exception. The plan makes no claim that Hypothesis `@invariant` methods observe the violating state: the propagated `InvariantViolation` is the failure signal. Restoring the state was the mechanism that let the harness report green after a guard removal; removing the restore is the fix.

`contracts.check_invariants` is deleted so there is exactly one invariant-checking path.

### 4. Unknown-create and lease-loss admission

`ActionSpec` gains `allowed_during_unresolved: bool = False`. The engine computes `_unresolved_execution()` once per dispatch. If an unresolved create intent exists and the action is neither `reconciles` nor `allowed_during_unresolved`, it raises `UnresolvedIntentError` before recording a new intent.

`LoseLease` and `RefreshClaimMetadata` set `allowed_during_unresolved=True`; `ReconcileJob` already sets `reconciles=True`. All other actions, including `PutReference`, `ResolveEgress`, `Export`, and every destructive action, remain blocked. The invariant is: no destructive action may be admitted while an unresolved create intent exists. `LifecycleRegistry._validate_action` enforces it by rejecting `destructive and (allowed_during_unresolved or reconciles)`, so neither escape hatch can be attached to a destructive action. `test_destructive_action_cannot_reconcile` and `test_destructive_action_cannot_be_allowed_during_unresolved` lock this down. The engine admission predicate may treat `reconciles` and `allowed_during_unresolved` as bypasses only after that registry validation has passed.

`LifecycleEngine.is_allowed` uses the same admission predicate, and the state machine's rule preconditions call it, so neither the rules nor the terminal stutter can disagree with `execute` about whether an action is currently admissible.

Ledger resolution is post-state driven. A reconciling action resolves unresolved create intents only when the applied post-state has `unresolved_jobs == 0` and `job_status != "unknown"`. The current `action.reconciles and outcome != "unknown"` rule (`engine.py:223-224`) would mark a failed metadata reconcile as resolved while the job is still unknown; that silently unblocks the ledger. `test_failed_reconcile_keeps_the_ledger_unresolved` and `test_successful_reconcile_resolves_the_ledger` lock this down.

Lease loss does not resolve the unknown create intent. `LoseLease` moves an `Executing` or `Cleaning` lifecycle to `Quarantined`. `Quarantined` is terminal for this example because no action lists it in `from_states`: the plan removes it from `BeginCleanup.from_states` (`example.py:378`, mirrored at `spec/Lifecycle.tla:170`). `LifecycleRegistry.finalize(terminal_states=("Closed", "Quarantined"))` rejects any action whose `from_states` intersects the terminal set. The checker asserts no declared terminal state is an action source and, when terminal states are declared, that the declared set equals the states with no outgoing action. The argument defaults to empty so the small registries in existing tests are unaffected. Recovery from quarantine is a production concern and is out of scope.

### 5. Trace validation

`validate_trace` processes steps in order and enforces all of the following. It returns every error it finds, not only the first.

1. Every step has `action`, `before`, `after`, and `changes`; `changes` is a required `TraceStep` field with no default, every construction site supplies it, and a missing key is a malformed step.
2. The action exists in the registry and its `tla_id` is declared in the TLA text.
3. Continuity: `step.before == previous.after` for every step after the first. The first step may start from any snapshot because integration traces may begin mid-lifecycle.
4. Source state and all guards evaluate true on `step.before`.
5. Effect provenance: `step.changes` keys are a subset of `action.writes - {"lifecycle_state"}`; each changed value equals `step.after[field]`; every field in `action.writes - {"lifecycle_state"}` that is absent from `changes` is unchanged.
6. Frame: every field not in `action.writes`, except `lifecycle_state`, equals the corresponding `before` value. `lifecycle_state` equals the computed target.
7. Target: `resolve_target(action, before, changes, outcome)` computes the same target the engine would; `step.after["lifecycle_state"]` must equal it. A recorded `failure_state` without a true postcondition is an error, a recorded `to_state` when the postcondition is true is an error, and an `EffectFailed` raised by the resolver is recorded as a step error.
8. Outcome: only `success`, `failed`, `fail_closed`, and `unknown` are accepted. A `failed` outcome with a declared postcondition must select the failure state, or the step is an `EffectFailed` that should never have been traced.
9. Post-state invariants: every registered invariant evaluates true on `step.after`.
10. State shape: `set(before)` and `set(after)` equal the registry's state-field names, `after["lifecycle_state"]` is one of `registry.states`, and `changes` contains no key outside the state fields.

The CLI keeps its `trace` argument and `--tla` override. It reads `changes` from JSON on every step; a trace file with a step that omits it is rejected.

### 6. State-machine harness

`machine.py` defines `EXPECTED_REFUSALS = (IllegalTransition, GuardFailed, UnresolvedIntentError)`. `_step` catches only those, asserts the state is unchanged for a refusal, and increments `refused_steps`. Everything else propagates. `LifecycleContractError` itself is not caught. This is the machine-side half of finding 6: `InvariantViolation`, `UndeclaredWrite`, and `EffectFailed` must propagate out of `_step` and fail the run, not be counted as refusals.

Every rule precondition calls `engine.is_allowed(action_name)` instead of checking only `engine.state.lifecycle_state in from_states`. That makes guard refusal and unresolved-intent admission identical between the machine and `execute`. `test_rule_preconditions_use_engine_admission` asserts an action with a false guard is not selected and, after `create_lost`, `PutReference` is not selected while `LoseLease` is.

A `_terminal_stutter` rule is added with the precondition `engine.state.lifecycle_state in registry.terminal_states`, where `registry.terminal_states` is the set declared by `finalize(terminal_states=("Closed", "Quarantined"))`; the example's set is `frozenset({"Closed", "Quarantined"})`. The rule does nothing and increments `stutter_steps`. It is enabled only in a terminal state, so it cannot mask a missing rule or a guard that blocks every action in a nonterminal state. Because `_terminal_stutter` is itself a Hypothesis rule, `test_machine_has_one_rule_per_registered_action` must allow it: the test asserts the `rule_` names equal the action rules and, if the stutter rule is registered under a `rule_` name, excludes it from that equality and asserts it separately. `test_terminal_state_has_a_stuttering_rule` asserts the stutter precondition from `registry.terminal_states`.

Fault strategies are registered through `rule(fault=_fault_strategy(action))`, never as a Python default. `_fault_strategy(action)` returns `st.sampled_from([None, *action.faults])`; an action with no faults returns `st.just(None)`. The rule body receives a real `str | None`.

`_fault_strategy` is module-level so tests can assert its elements. The state machine run records gateway calls; a test asserts at least one non-`None` fault is drawn in a fixed-seed run, which catches the strategy-object regression.

Per-action coverage is enforced by a reachability test over `build_machine` plus a rule-name test. Every registered action must appear as a trigger on a state reachable from `Empty`, and every action must have exactly one rule whose strategy contains every declared fault plus `None`. The rule-name test treats `_terminal_stutter` as the one non-action rule.

### 7. Predicate and TLA+ parity

`compile_predicate` accepts either a set of field names or a mapping from Python name to TLA name. `Predicate` stores `_tla_names`. `_tla_Attribute` renders `self._tla_names.get(node.attr, node.attr)` and appends `'` in prime mode. `references` remains a tuple of Python names so registry validation is unchanged.

`LifecycleRegistry._field_names()` returns `{field.name: field.tla_name}`. `_finalize_action_draft`, `_finalize_invariant_draft`, and all `unknown = set(...) - fields` checks use the mapping keys. The generator already uses `field.tla_name` for declarations, `UNCHANGED`, and `vars`; it inherits the mapped guard and invariant text from the predicate compiler.

Comparison rendering: `_tla_Compare` passes `as_set=True` only when the operator is `ast.In` or `ast.NotIn`. Equality and ordering render a tuple as a TLA sequence (`<<...>>`) and a set literal as a set (`{...}`). Membership keeps set rendering because Python membership in a tuple and TLA membership in a set both mean "is one of".

List literals are rejected at validation with "list literals are not supported; use a tuple for a sequence or a set for a set". Python distinguishes list from tuple equality and TLA sequences do not; rejecting lists closes that hole. Existing predicates use tuple literals only, so no production predicate changes.

### 8. Tool adapters

Path resolution: `TlcAdapter.check` resolves the JAR, the model, and the configuration with `Path(...).resolve()` before building the command, then runs with `cwd=tla.parent`. `ApalacheAdapter.check` does the same for the binary, model, and configuration. `CrosshairAdapter.check` resolves the binary and uses the resolved lifecycle root as cwd. A bare executable name such as `java` or `apalache-mc` is left to `PATH`; a value that names an existing file is resolved to an absolute path. No adapter forwards a relative path into a changed directory.

CrossHair: `CrosshairAdapter.check` runs `crosshair check --report_all <target>`. `CrosshairResult` stores `status: str` with values `passed`, `failed`, or `unknown`, and `passed` is a derived property (`status == "passed"`), so the two cannot disagree. Parsing: any `error:` line or a case-insensitive `counterexample` is `failed`; a case-insensitive `UNKNOWN` or `info: Not confirmed.` is `unknown`; `info: Confirmed over all paths.` or `No issues found` with exit 0 is `passed`; a non-zero exit is `failed`; empty output or any other output is `unknown`. Exit 0 alone never passes. At head, `crosshair-tool` 0.0.117 emits empty output for `all_globally_routable`, and `info: Not confirmed.` with `--report_all`; `at_most_one` emits `info: Confirmed over all paths.` A re-probe of a scratch copy of the corrected helper (multicast rejection added) still emitted `info: Not confirmed.`, so the real inconclusive test asserts `unknown` for `all_globally_routable`. If a future tool version confirms it, a purpose-built inconclusive helper carries the unknown case. The real tests never force a pass.

Fault metadata: `EffectSpec` gains `gateway_method`, defaulting to the effect name. `read_job` sets `gateway_method="reconcile_job"` and `observe_cleanup` sets `gateway_method="confirm_cleanup"`. `FaultInjectingGateway` exposes `HANDLED_FAULTS: Mapping[str, frozenset[str]]`; every method calls `_require_handled(method, fault)` at entry and raises `UnhandledFault` for a non-`None` fault not listed. `put_reference` handles `metadata_read_failed` with a failed response and no changes. `begin_cleanup` handles `delete_delayed` and `delete_lost` with an explicit local-reset response and a detail that no external resource is touched. The checker requires every action fault to be handled by at least one of the action's effect gateway methods and every `FaultSpec.gateway_method` to be a key in `HANDLED_FAULTS`.

Multicast: `all_globally_routable` rejects `parsed.is_multicast` before returning true. `is_global` remains the broad check for private, loopback, link-local, reserved, unspecified, and transition addresses. `224.0.0.1`, `239.1.2.3`, and `ff02::1` are rejected.

### 9. Environment model

`K8sDeleteClaimEffect` changes from `claim_deleted' = 1` to `claim_deleted' \in {0, 1}`, with `0` meaning accepted but not observed gone. The `DeleteClaim` guard `claim_deleted = 0` allows a retry while the claim is pending. `K8sDeletePolicyEffect` changes from `policy_present' = 0` to `policy_present' \in {0, 1}`; the `DeletePolicy` guard `policy_present = 1` allows a retry. `K8sDeleteJobEffect` and `K8sDeletePodEffect` already model pending deletion through `terminating`; they are unchanged.

`K8sConfirmCleanupEffect` already requires `job_status="gone"`, `pod_status="gone"`, `claim_deleted=1`, and `policy_present=0`, so a pending claim or policy keeps the lifecycle in `Cleaning`. `CompletedCleanup` remains the invariant that forbids `Closed` before every observation. The pending branches are proved reachable by the TLC ghost-variable run in Verification step 7; a textual branch assertion or a state-count increase is not a reachability proof.

The unused `MetadataStatuses`, `JobStatuses`, and `PodStatuses` constants are removed. `tests/test_tla_generator.py` marker lists are updated to match.

Regeneration: run `tools/generate_lifecycle_tla.py` after the registry and guard changes. `Lifecycle.tla` changes in the `DeleteClaim` guard, the `BeginCleanup` `from_states` set (dropping `Quarantined`), and any predicate that uses a renamed field. `Lifecycle.cfg` remains the same invariant list but is regenerated and drift-checked. The hand-written `KubernetesEnv.tla` and `FilesystemEnv.tla` are not generated.

## Concurrency model

**Actors:** one lifecycle owner (the engine), one deterministic fake gateway, one Hypothesis driver, and the TLC explorer. There are no threads, processes, or parallel callers in the harness. Concurrency is modeled, not executed.

**Shared state:** the lifecycle state object, the durable ledger, and the trace list. The engine is the only writer of the state object and the ledger. Handlers receive an immutable snapshot and return changes. The gateway has no state beyond its call log.

**State machine:** `Empty -> Prepared -> Executing -> Cleaning -> Closed`, with `Quarantined` reachable from `Executing` and `Cleaning` on lease loss. The registry actions are declared at `example.py:207-697`. `Closed` and `Quarantined` are the declared terminal states and appear in no action's `from_states`; the state machine stutters there.

**Check-then-act and TOCTOU:** the engine checks source and guards, records the intent, calls the effect, then applies the observed changes. The world can change between the guard and the effect, which is why every effect has a deterministic fault hook. The fence is a guard plus the `mutations_after_lease_loss` counter, so a destructive call after lease loss is observable even if a guard is removed. An unknown create intent blocks new execution mutations but not lease loss or recovery observations.

**Invariants that must hold:** `SingleWriter`, `KnownClaimIdentity`, `NoUnresolvedIntent`, `QuiescentExport`, `CompletedCleanup`, `CompleteArchive`, `GlobalEgress`, `FencedMutation`, `StaleOwner`, and `NoOrphanPolicy`, plus the trace-level frame and post-state checks. `DeleteClaim` is additionally guarded by `writers=0` and `pod_status="gone"`; the corrected gate rerun re-proved that removing that guard violates `ClaimDeleteQuiescent`.

**TLA+:** the plan changes the model and the guards, so the gate was rerun on the corrected design; the earlier PASS is withdrawn because the gate model and the registry disagreed: the gate treated `Quarantined` as terminal while `BeginCleanup.from_states` included it, and because `FencedMutation` was vacuous. The corrected gate keeps `Quarantined` terminal, removes only that edge, and its verdict is recorded in Review findings. The implementation must also run TLC and Apalache on the regenerated `Lifecycle.tla` after every registry change, plus the pending-deletion reachability runs.

## Dead code to remove

The dev agent MUST run its own sweep, not only verify the entries below: for every removed symbol, grep for siblings of the same kind (error-code members whose only readers were the removed path, call sites passing an always-null parameter, import-time registrations the removed feature no longer reaches, tests, docs, qa fixtures, and scripts referencing it). This list is a floor, not the set.

- The invariant rollback call `self._restore(before)` (`engine.py:213-214`) and the general-rollback role of `LifecycleEngine._restore` (`:249-251`). The undeclared-write path keeps a snapshot restore, but the invariant handler must not call it. Sibling check: every `except InvariantViolation` site, every test asserting `state == before` after an invariant violation, and `test_contracts.py:249-252` (which must change to assert `mutations_after_lease_loss == 1` from a pre-seeded `Executing`, `lease_held=0` state).
- Broad `except LifecycleContractError` (`machine.py:73-78`): sibling check: every `pytest.raises(LifecycleContractError)` in `test_fault_matrix.py:34-38` and `test_contracts.py:41-51` must narrow to the expected refusal tuple.
- `contracts.check_invariants` (`contracts.py:24-32`) and `__all__` entry (`:42`): no callers in `tools/lifecycle` or the repo. Sibling check: every import of `lifecycle_core.contracts` and every `check_invariants` reference.
- Unconditional `claim_deleted' = 1` (`KubernetesEnv.tla:152`) and `policy_present' = 0` (`:159`): sibling check: every `K8sDelete*Effect` and every environment action that writes a resource existence field.
- `MetadataStatuses`, `JobStatuses`, `PodStatuses` (`KubernetesEnv.tla:56`, `:60-61`): unused. Only `MetadataStatuses` is asserted, at `tests/test_tla_generator.py:101` inside the `:90-105` marker list; `JobStatuses` and `PodStatuses` have no assertion. Sibling check: that marker list and any TLA text that references the constants.
- `is_global`-only acceptance (`helpers.py:36-37`): sibling check: every helper test in `test_contracts.py:81-87` and the `GlobalEgress` invariant at `example.py:822-847`, whose predicate is `:844-847`.
- `passed = completed.returncode == 0` (`tla_tools.py:278`): sibling check: the real CrossHair test at `test_adapters.py:112-120`, every fixed-output CrossHair case, and any caller reading `CrosshairResult.passed`.
- Failed-effect early return (`engine.py:196-203`): sibling check: every test asserting `result.applied is False` and every action whose gateway returns `failed` (`PrepareClaim`, `CreateJob`, `Export`, `RefreshClaimMetadata`, `PutReference`).
- Live `ActionContext.state` (`engine.py:52-57`) and the public mutable `LifecycleEngine.state` attribute (`engine.py:132`): replace both with snapshots. Sibling check: every `ctx.state` read in `example.py:369`, `:428-429`, `:464-465`, `:503-504`, `:541-542`, `:570-576`, `:662`; every test that writes `engine.state` at `test_fault_matrix.py:70-71`, `:155`, `:178`, `:200`, and `test_contracts.py:46-49`; the `Quarantined` sibling tests at `test_fault_matrix.py:127-131` (BeginCleanup after lease loss) and `:175-180` (reused UID, which must seed a `Cleaning` state with the mismatched UID instead of driving the fault and forcing `Cleaning`); and every handler in the future production port.
- `allowed_targets` set (`trace_validate.py:60-68`): replaced by `resolve_target`; sibling check: every caller of `validate_trace` and every test that constructs a `TraceStep`.

## Assumptions

**Verified:**

- The head suite passes 106 tests with `tests/test_adapters.py` excluded: command run in a temporary venv with `PYTHONPATH=tools/lifecycle`, result `106 passed`.
- Findings 1-7 and 11-16 were reproduced directly against `5df8afb`. Finding 12 reproduced as `InvalidDefinition: No progress can be made` when the generated machine starts in `Closed` with all cleanup observations satisfied. Findings 8-10 were proved by mutating a real engine trace; the unmodified validator returned `[]` for continuity, target, and frame mutations. Finding 14 reproduced by generating a registry with `writers -> WriterCount`: the declaration and `UNCHANGED` use `WriterCount`, while the guard still emits `writers`. Finding 17 follows from `KubernetesEnv.tla:151-163`: both deletion effects always set the resource absent, while the fake gateway preserves it for `delete_delayed` and `policy_lingering` (`faults.py:309-340`). The delete-claim reproduction printed `claim_deleted 1 writers 1 pod running`.
- The current TLC model passes with 2,574 distinct states and 6,715 generated states, which is consistent with the missing pending-deletion branches. Reviewer reruns measured 2,714 distinct states with pending claim and policy deletion, and 2,474 with the `DeleteClaim` writers/pod guard added as well. The plan records these counts and does not require an increase.
- `all_globally_routable(("224.0.0.1",))` returns `True` at head; Python reports `is_global=True` and `is_multicast=True` for that address.
- The installed `crosshair-tool` 0.0.117 (the lower bound in `pyproject.toml`) exits 0 with empty output for the current `lifecycle_core.helpers.all_globally_routable`; with `--report_all` it prints `info: Not confirmed.` and exits 0. `at_most_one` prints `info: Confirmed over all paths.` with `--report_all`. A scratch copy of `all_globally_routable` with the multicast rejection (`parsed.is_multicast or not parsed.is_global`) was re-probed with the same tool and still printed `info: Not confirmed.` with `--report_all`, so the real test can assert `unknown` for the corrected helper. If a future tool version confirms it, use a purpose-built inconclusive helper for the unknown case; do not assert a pass from the old empty output.
- `BeginCleanup.from_states` includes `Quarantined` at `example.py:378` and `spec/Lifecycle.tla:170`, and no other action lists `Quarantined` as a source.
- PR #60 head `1821c4b` has no `tools/lifecycle`, no wrappers, and no proposal document.
- `planning-docs/101-lifecycle-owner.md` exists only in the PR #60 worktree; 102 is free at head.
- The design gate is Verified. The direct TLC run and `/verify-fsm --advisory --design planning-docs/102-lifecycle-tooling-fix.md` both PASS: 198 generated and 69 distinct states, depth 8, invariants `TypeOK`, `NoDeadlock`, `SingleWriter`, `ClaimDeleteQuiescent`, `ClosedComplete`, and `NoUnresolvedActive`, with no counterexample. The pending claim and policy reachability wrappers each produced the expected counterexample, and the negative copy without the `DeleteClaim` quiescence guard violated `ClaimDeleteQuiescent` at 232 generated and 84 distinct states.
- `tools/lifecycle/README.md:49-92` is the documented setup and model-checker path.

**Unverified:**

- The exact Apalache success text beyond the current `Checker reports no error` / `No error` checks. The adapter keeps both existing phrases and fails on anything else.
- The exact CrossHair output vocabulary beyond the observed `info: Confirmed over all paths.`, `info: Not confirmed.`, empty output, `UNKNOWN`, `counterexample`, and `No issues found`. The parser treats every other output as inconclusive, so an unknown phrase cannot create a false pass.
- The exact TLC state count after pending deletion is enabled. The verification plan asserts a pass plus the pending-deletion reachability traces; it records the count without requiring a threshold.
- No repository CI workflow currently invokes the lifecycle tooling; this plan does not add one.

**Accepted:**

- The lifecycle core keeps exception-based refusals (`IllegalTransition`, `GuardFailed`, `UnresolvedIntentError`) even though `coding-standards-ddd.yaml` prefers result objects for expected conditions. The harness is verification tooling and the exception type is the machine-readable refusal contract the state machine distinguishes; changing it would be a framework rewrite outside the 17 findings.
- `Quarantined` remains terminal in the example after it is removed from `BeginCleanup.from_states` and the registry rejects terminal action sources. No recovery action is added; the production lifecycle owns quarantine recovery.
- Model checkers are installed locally through `install_model_checkers.sh`; CI wiring is a separate unit.
- The plan gate model is a design abstraction, not a replacement for the regenerated `Lifecycle.tla` plus `KubernetesEnv.tla`.
- The prior gate PASS is not carried forward. The corrected gate is Verified through the direct TLC run and the `/verify-fsm` advisory reproduction recorded in Review findings; the implementation's TLC and Apalache runs are separate evidence. The remaining handover blocker is the third two-reviewer plan round.

## Tests

**`tools/lifecycle/tests/test_state_observation.py` (new):**

- `test_snapshot_reads_by_attribute_and_mapping`: a handler reads both `ctx.state.writers` and `ctx.state["writers"]`; both match the before-state.
- `test_snapshot_rejects_assignment`: `ctx.state.writers = 2` raises `AttributeError` or `TypeError` and the live state is unchanged.
- `test_snapshot_does_not_expose_live_mutable_state`: mutating a nested value in the snapshot cannot change the live state.
- `test_engine_state_property_is_read_only`: `engine.state.writers = 2` raises `AttributeError`; the next `engine.state` read is unchanged.
- `test_direct_live_state_mutation_raises_undeclared_write`: a handler closes over the raw state object the test passed to the engine and mutates it; the engine raises `UndeclaredWrite`, restores the before snapshot, and records `undeclared_write`.
- `test_failed_effect_without_postcondition_applies_changes`: `CompleteJob(execution_failed)` yields `job_status="failed"`, `pod_status="gone"`, `writers=0`, `applied=True`, trace `changes` non-empty.
- `test_failed_effect_with_true_postcondition_selects_failure_state`: `Export(partial_archive)` yields `Quarantined` and `archive_complete=0`.
- `test_failed_effect_with_false_postcondition_raises_effect_failed`: a custom action returns `failed` with `postcondition=False`; no state change and ledger `failed`.
- `test_success_with_true_postcondition_is_fail_closed`: a custom gateway returns success while the postcondition is true; target is `failure_state`, ledger `fail_closed`.
- `test_invariant_violation_is_not_restored`: a custom action writes `writers=2`; `InvariantViolation` raises, live `writers==2`, trace last after-state also has `writers==2`, ledger `invariant_violation`.
- `test_invariant_violation_trace_keeps_effect_outcome`: the appended step's outcome is the effect outcome (`success` in this case), not `invariant_violation`; the ledger records `invariant_violation` and the trace after-state is the violating state.
- `test_unknown_create_blocks_execution_but_not_lease_loss`: after `create_lost`, `PutReference` and `ResolveEgress` are refused with `UnresolvedIntentError`, then `LoseLease` succeeds and reaches `Quarantined`.
- `test_unknown_create_allows_reconcile_and_refresh`: after `create_lost`, `ReconcileJob` and `RefreshClaimMetadata` are admitted.
- `test_failed_reconcile_keeps_the_ledger_unresolved`: after `create_lost`, `ReconcileJob(metadata_read_failed)` leaves the create intent in `ledger.unresolved()`; `PutReference` remains refused with `UnresolvedIntentError`.
- `test_successful_reconcile_resolves_the_ledger`: after `create_lost`, `ReconcileJob` success empties `ledger.unresolved()` and `is_allowed("PutReference")` becomes true.
- `test_ledger_records_every_outcome`: success, failed, unknown, fail_closed, invariant_violation, undeclared_write, and invalid_effect_result each appear in the ledger after the corresponding path.
- `test_is_allowed_matches_execute_for_unresolved_policy`: for every action, `is_allowed` agrees with `execute` on admission in the unresolved state.

**`tools/lifecycle/tests/test_trace_validate.py` (new):**

- `test_accepts_real_engine_trace`: the moved `test_trace_validator_accepts_a_real_engine_trace`, extended to a full `PrepareClaim`, `CreateJob`, `CompleteJob`, `Export`, `BeginCleanup`, delete sequence that validates with no errors; assert every step carries a `changes` mapping.
- `test_rejects_step_without_changes`: remove `changes` from a step; assert a malformed-step error.
- `test_rejects_discontinuous_before_state`: the moved `test_trace_validator_rejects_a_source_state_mismatch` changes `before.lifecycle_state` and asserts a continuity error, not a source-state error; a second case changes a later step's `before.claim_uid` and asserts the same.
- `test_rejects_recorded_target_that_differs_from_postcondition`: `Export` with `archive_complete=0` and target `Exported`; assert the computed target is `Quarantined`.
- `test_rejects_frame_field_change`: `CreateJob` after-state with `claim_uid="uid-new"` and empty `changes`; assert a frame error on a field outside `action.writes`.
- `test_rejects_undeclared_effect_change`: `CreateJob` after-state with `writers=2` and empty `changes`; assert the declared-write provenance error.
- `test_rejects_effect_change_outside_declared_writes`: `changes` contains `policy_present`; assert a provenance error.
- `test_rejects_after_state_that_does_not_match_effect_changes`: `changes` says `writers=0` but after-state says `writers=1`.
- `test_rejects_post_state_invariant_violation`: after-state `writers=2`; assert `SingleWriter`.
- `test_rejects_failed_effect_without_fail_closed_target`: outcome `failed`, postcondition false, target `to_state`.
- `test_accepts_failure_transition_with_true_postcondition`: `Export` partial with `Quarantined`.
- `test_rejects_invalid_outcome`: a step with outcome `"invariant_violation"` or any other value outside the accepted set; assert an outcome error.
- `test_rejects_missing_state_field`: remove a registry field from `before` or `after`; assert a state-shape error.
- `test_rejects_extra_state_field`: add an undeclared field to `before` or `after`; assert a state-shape error.
- `test_reports_multiple_errors`: a trace with two independent defects (for example a continuity break and a frame change); assert both are returned, not only the first.
- `test_cli_rejects_trace_step_without_changes`: write a trace JSON file whose step omits `changes`; the CLI exits non-zero and reports the malformed step.
- `test_rejects_unknown_action_and_missing_tla_operator`: existing coverage.
- `test_empty_trace_passes`.
- `test_each_negative_mutation_fails_the_validator`: parametrized over the mutation kinds above; every mutated trace returns at least one error.

**`tools/lifecycle/tests/test_trust_negatives.py` (new):**

- `test_delete_claim_is_refused_while_pod_runs`: the exact finding 4 sequence raises `GuardFailed` or `IllegalTransition` and leaves `claim_deleted=0`.
- `test_complete_job_failure_is_not_discarded`: finding 3 state assertions.
- `test_lose_lease_is_admitted_after_lost_create`: finding 1.
- `test_handler_cannot_bypass_declared_writes`: finding 2.
- `test_invariant_violation_reaches_the_machine`: finding 6; build a bad registry and call the generated machine's `_step`, assert propagation.
- `test_multicast_is_not_globally_routable`: finding 5, IPv4 and IPv6.
- `test_tuple_equality_is_not_a_set`: finding 7, assert the exact TLA string and Python truth value.
- `test_trace_continuity_target_and_frame_mutations_fail`: findings 8-10.
- `test_unhandled_fault_cannot_report_success`: finding 11 and the strict dispatch.
- `test_closed_state_can_stutter`: finding 12.
- `test_fault_strategy_is_drawn`: finding 13.
- `test_tla_name_is_used_in_guards`: finding 14.
- `test_relative_model_paths_are_resolved`: finding 15, fake java.
- `test_crosshair_unknown_is_not_a_pass`: finding 16, fake executable.
- `test_pending_claim_and_policy_branches_are_modeled`: finding 17, textual model assertions only. Reachability is proved by the TLC ghost-variable run in Verification step 7, not by this test or a state-count assertion.
- `test_quarantined_has_no_outgoing_action`: `BeginCleanup.from_states` excludes `Quarantined`, and no registry action lists it as a source.

**`tools/lifecycle/tests/test_fault_coverage.py` (new):**

- `test_every_action_fault_is_handled_by_an_effect_method`: iterate `REGISTRY.actions`, their effects, and `HANDLED_FAULTS`.
- `test_every_fault_spec_method_is_known`: every `FaultSpec.gateway_method` is a key in `HANDLED_FAULTS`.
- `test_unhandled_fault_raises`: call a gateway method with a fault outside its handled set.
- `test_put_reference_metadata_failure_is_failed_and_non_mutating`: assert `outcome="failed"`, `changes={}`, and `reference_present` stays 0.
- `test_begin_cleanup_handles_its_declared_faults`: both branches return the local-reset response.
- `test_gateway_call_log_records_method_and_fault`: every branch records the requested fault.

**`tools/lifecycle/tests/test_fault_matrix.py` (modify):**

- `_cleaning(complete_job=True)` is the default quiescent helper: it completes the job so `writers=0` and `pod_status="gone"` while the claim is still present. `_cleaning(complete_job=False)` is the active-writer path. `DeleteClaim` tests use the default; `DeletePolicy` tests also delete the job. Do not add a second quiescent helper.
- New `test_complete_job_execution_failed_clears_writer`: `job_status="failed"`, `pod_status="gone"`, `writers=0`.
- New `test_lose_lease_allowed_after_lost_create`: `Quarantined` and `lease_held=0`.
- New `test_cleanup_is_unavailable_from_quarantine`: after `LoseLease`, `BeginCleanup` and every delete action are refused with `IllegalTransition`; `Quarantined` has no outgoing action.
- New `test_delete_claim_refuses_while_pod_running`: the finding 4 sequence.
- New `test_delete_claim_refuses_while_writer_active`.
- New `test_put_reference_metadata_read_failed_does_not_write`.
- Update `test_delete_claim_marks_claim_deleted`, `test_confirm_cleanup_closes_only_after_all_observations`, and the `DeletePolicy` tests to run the full quiescent sequence.
- Rewrite `test_delete_claim_refuses_reused_uid`: construct a pre-seeded `Cleaning` state whose `claim_uid` differs from `observed_pvc_uid`; do not drive `RefreshClaimMetadata(pvc_uid_reuse)` and then force `Cleaning`, because that fault quarantines and no legal action sequence reaches `Cleaning` afterwards.
- Rewrite `test_begin_cleanup_requires_fenced_lease` (`:127-131`) with a pre-seeded `Quarantined`, `lease_held=0` state, and the delete-after-lease-loss tests (`:152-157`, `:197-202`) with pre-seeded `Cleaning`, `lease_held=0` states, instead of assigning `engine.state.lifecycle_state`.
- `_assert_refused` catches only `EXPECTED_REFUSALS`, not `LifecycleContractError`.
- Replace direct `engine.state` assignments at `test_fault_matrix.py:70-71`, `:155`, `:178`, and `:200` with legal action sequences or a pre-seeded state object; with the read-only `state` property those assignments must fail. The Quarantined sibling sweep covers `:127-131` (BeginCleanup after lease loss) and `:175-180` (reused UID), in addition to the assignment sites.

**`tools/lifecycle/tests/test_predicates.py` (modify):**

- `test_tuple_equality_compiles_to_sequence`: `(1, 2) == (1, 2)` renders `(<<1, 2>> = <<1, 2>>)` and evaluates true.
- `test_tuple_membership_still_compiles_to_set`: existing behavior retained.
- `test_tuple_vs_set_equality_is_false_in_both`: `(1, 2) == {1, 2}` is false in Python and renders a sequence-versus-set expression.
- `test_list_literals_are_rejected`: `[1, 2]` raises `PredicateSyntaxError` with the list message.
- `test_tla_name_is_used_unprimed_and_primed`: mapping `writers -> WriterCount` renders `WriterCount` and `WriterCount'`.
- `test_registry_passes_state_field_tla_names`: a tiny registry with a renamed field generates the renamed guard.

**`tools/lifecycle/tests/test_registry.py` (modify):**

- `test_destructive_action_cannot_be_allowed_during_unresolved`: registry finalize raises `ValueError`.
- `test_destructive_action_cannot_reconcile`: a destructive action with `reconciles=True` raises `ValueError`, so it cannot bypass the unresolved-intent block.
- `test_terminal_state_cannot_be_an_action_source`: `finalize(terminal_states=("Closed", "Quarantined"))` raises `ValueError` when an action lists `Quarantined` in `from_states`.
- `test_example_terminal_states_are_closed_and_quarantined`: `REGISTRY.terminal_states == {"Closed", "Quarantined"}` and `REGISTRY.actions` has no source in that set.
- `test_effect_gateway_method_defaults_to_name`: `EffectSpec("delete_job")` has `gateway_method="delete_job"`.
- `test_effect_gateway_method_override`: `read_job` resolves to `reconcile_job`.
- `test_example_lose_lease_and_refresh_are_allowed_during_unresolved`: registry flags.

**`tools/lifecycle/tests/test_state_machine.py` (modify):**

- Update `test_machine_has_one_rule_per_registered_action` to allow or exclude `_terminal_stutter`: if the stutter rule is registered under a `rule_` name, exclude it from the action-rule set and assert it separately; do not require it to be a registered action. Keep the invariant name test.
- `test_rules_use_each_actions_declared_fault_hooks`: inspect `_fault_strategy(action)` and assert its element set equals `{None} | set(spec.faults)`.
- `test_state_machine_explores_the_registry_with_faults`: keep the run, now with real fault draws.
- `test_machine_catches_only_expected_refusals`: a custom registry raises `InvariantViolation`, `UndeclaredWrite`, and `EffectFailed`; each propagates from `_step`.
- `test_rule_preconditions_use_engine_admission`: a guard-false action is not selected, and after `create_lost`, `PutReference` is not selected while `LoseLease` is.
- `test_terminal_state_has_a_stuttering_rule`: `REGISTRY.terminal_states` is `{"Closed", "Quarantined"}`; both enable the stutter; `Executing` does not.
- `test_terminal_stutter_never_masks_a_legal_action`: for every nonterminal state, the stutter precondition is false.
- `test_nonterminal_dead_end_does_not_stutter`: a custom registry with a nonterminal state whose only action guard is false disables the stutter, so the machine fails rather than passing.
- `test_custom_terminal_state_is_respected`: a custom registry declares `Done` as its only terminal state; `finalize` accepts it, `_terminal_stutter` is enabled in `Done`, and it is disabled in `Executing`.
- `test_state_machine_draws_a_non_none_fault`: fixed-seed run with a recording gateway; assert at least one non-`None` fault.
- `test_rule_reachability`: BFS over `build_machine` reaches every action.
- `test_machine_reports_a_real_invariant_counterexample`: a custom registry whose action violates an invariant makes the run fail with `InvariantViolation`; the exception propagates from `_step` and is not swallowed as a refusal. Do not assert that a Hypothesis `@invariant` method sees the violating state.

**`tools/lifecycle/tests/test_tla_generator.py` (modify):**

- `test_generated_delete_claim_requires_quiescence`: the generated action contains `writers = 0` and `pod_status = "gone"`.
- `test_kubernetes_env_allows_pending_claim_and_policy_deletion`: the text contains a non-deterministic `claim_deleted'` and `policy_present'` assignment and no unconditional `claim_deleted' = 1` or `policy_present' = 0`.
- `test_generated_guard_uses_state_field_tla_name`: a tiny registry with `writers -> WriterCount` generates `WriterCount`.
- `test_generated_begin_cleanup_excludes_quarantined`: the generated `BeginCleanup` state set is `{"Executing", "Exported"}` and does not contain `Quarantined`.
- Update the marker list to remove `MetadataStatuses`; it is the only one of the three constants currently asserted (`:101`). `JobStatuses` and `PodStatuses` have no assertion. Keep `CreateOutcomes`, `PVCUIDs`, `PodLingers`, `DNSAnswerCounts`.
- Keep drift, determinism, ASCII, and config tests.

**`tools/lifecycle/tests/test_checker.py` (modify):**

- `test_checker_reports_unhandled_action_fault`: a broken registry with a fault not handled by its effect method produces `fault.unhandled`.
- `test_checker_reports_unknown_fault_method`: a `FaultSpec` with a method outside `HANDLED_FAULTS` produces `fault.missing_gateway_method`.
- `test_checker_reports_terminal_state_source`: a registry declares `Closed` terminal while an action lists `Closed` in `from_states`; `check_contract` reports the terminal-state source violation.
- `test_checker_reports_terminal_set_mismatch`: a registry declares only `Closed` while `Quarantined` has no outgoing action; `check_contract` reports the mismatch.
- Keep the import-guard tests and the real-registry pass test.

**`tools/lifecycle/tests/test_adapters.py` (modify):**

- `test_tlc_adapter_resolves_relative_paths_before_chdir`: a fake `java` prints args and cwd; assert the model and config arguments are absolute and cwd is the model parent.
- `test_apalache_adapter_resolves_relative_paths_before_chdir`: a fake binary prints args and cwd.
- `test_crosshair_adapter_resolves_relative_binary`: a fake binary in a relative directory is invoked successfully.
- `test_crosshair_unknown_is_inconclusive`: fake output `UNKNOWN` and exit 0; `status="unknown"`, `passed=False`.
- `test_crosshair_empty_output_is_inconclusive`: fake output empty and exit 0; `status="unknown"`, `passed=False`.
- `test_crosshair_report_all_not_confirmed_is_unknown`: fake output `info: Not confirmed.` and exit 0; `status="unknown"`, `passed=False`.
- `test_crosshair_report_all_confirmed_passes`: fake output `info: Confirmed over all paths.` and exit 0; `status="passed"`, `passed=True`.
- `test_crosshair_counterexample_fails`: fake output contains `counterexample`; `status="failed"`, `passed=False`.
- `test_crosshair_positive_pass`: fake output contains `No issues found` and exit 0; `status="passed"`, `passed=True`.
- `test_crosshair_runs_a_pure_helper`: the real installed CrossHair on `at_most_one` observes `status="passed"` and `passed=True`; assert the observed status and include `result.output` in the failure message.
- `test_crosshair_inconclusive_helper_is_not_a_pass`: the corrected helper was re-probed with `crosshair-tool` 0.0.117 and still observes `status="unknown"` (`info: Not confirmed.`); assert that and `passed=False`. If a future tool version confirms it, run this test on a purpose-built inconclusive helper instead; do not assert a pass from the old empty output.
- Move `test_trace_validator_accepts_a_real_engine_trace` and `test_trace_validator_rejects_a_source_state_mismatch` (`:123-141`) to `test_trace_validate.py`, and remove the imports only they use.
- Keep the real TLC, Apalache, tlapy, and missing-tool tests. The real tests still fail loudly when the tools are absent.

**`tools/lifecycle/tests/test_contracts.py` (modify):**

- `test_removing_the_fence_guard_breaks_the_invariant`: pre-seed the custom registry in `Executing` with `lease_held=0`, run the unguarded destructive action, and after `InvariantViolation` assert `state.mutations_after_lease_loss == 1`, not 0. The violation is visible; do not start from a state where the counter cannot increment.
- `test_pure_egress_helper_rejects_multicast`: `224.0.0.1`, `239.1.2.3`, `ff02::1`.
- `test_icontract_is_the_runtime_gate_for_source_state_and_guards`: rewrite the `engine.state` mutation at `:46-49` as a pre-seeded state or a legal transition; the read-only `state` property rejects it.
- Keep the transitions graph, deal, and invariant predicate tests.

**`tools/lifecycle/tests/test_repo_rules.py`:** no change; the ASCII test must still pass for every new file.

## Verification plan

Run from the PR #62 worktree on `feat/lifecycle-contract-tooling`.

1. `cd tools/lifecycle && uv venv .venv --python 3.12 && uv pip install --python .venv/bin/python -e ".[test]"`.
2. `cd tools/lifecycle && ./install_model_checkers.sh --with-apalache` - TLC and Apalache are present before the full suite runs. If a tool cannot be installed, the adapter tests must still fail loudly, not skip.
3. `.venv/bin/python -m pytest -q` - all tests pass, including the new trust-negative, trace, and adapter tests.
4. `.venv/bin/python -m deal lint lifecycle_core` - the pure helpers keep their contracts.
5. From the repository root: `tools/lifecycle/.venv/bin/python tools/generate_lifecycle_tla.py --check` - exits 0 only after `Lifecycle.tla` and `Lifecycle.cfg` are regenerated.
6. From the repository root: `tools/lifecycle/.venv/bin/python tools/check_lifecycle_contract.py` - exits 0 with every action, invariant, state field, fault hook, terminal-state, and import-guard check.
7. TLC on the generated model: from `tools/lifecycle/spec`, run `java -cp ../.tools/tla2tools.jar tlc2.TLC Lifecycle.tla -config Lifecycle.cfg`. Expect "Model checking completed. No error has been found". Record the distinct-state count (reviewer measurements: 2,574 at head, 2,714 with pending claim and policy deletion, 2,474 with the `DeleteClaim` guard added as well); do not assert an increase and do not treat the count as reachability evidence.

   Then prove the pending branches are reachable with a temporary, non-committed wrapper `tools/lifecycle/spec/PendingReach.tla` that extends the generated module and carries ghost variables:

   ```
   ---- MODULE PendingReach ----
   EXTENDS Lifecycle

   VARIABLES claim_pending_seen, policy_pending_seen

   GhostInit ==
       /\ Init
       /\ claim_pending_seen = 0
       /\ policy_pending_seen = 0

   GhostNext ==
       /\ Next
       /\ claim_pending_seen' =
            IF DeleteClaim /\ claim_deleted' = 0
            THEN 1 ELSE claim_pending_seen
       /\ policy_pending_seen' =
            IF DeletePolicy /\ policy_present' = 1
            THEN 1 ELSE policy_pending_seen

   GhostSpec ==
       GhostInit /\ [][GhostNext]_<<vars, claim_pending_seen, policy_pending_seen>>

   NoPendingClaim == claim_pending_seen = 0
   NoPendingPolicy == policy_pending_seen = 0
   ====
   ```

   Run `java -cp ../.tools/tla2tools.jar tlc2.TLC PendingReach.tla -config PendingReach.cfg` twice, with `SPECIFICATION GhostSpec`, `INVARIANTS NoPendingClaim` and then `NoPendingPolicy`, and `CHECK_DEADLOCK FALSE`. Each run must report an invariant violation, not a clean pass, and the printed trace must show `claim_pending_seen = 1` (or `policy_pending_seen = 1`) after a `DeleteClaim` or `DeletePolicy` that left `claim_deleted = 0` or `policy_present = 1`. Record both traces in Review findings. Remove the wrapper and configs. A textual assertion or a state-count increase is not a reachability proof.
8. Re-run the finding reproductions: the tuple script prints a sequence equality; `DeleteClaim` after `CreateJob` and `BeginCleanup` raises a refusal and leaves `claim_deleted=0`; `LoseLease` after `create_lost` reaches `Quarantined`, and no cleanup action is available from `Quarantined`; `CompleteJob(execution_failed)` leaves `failed`/`gone`/`0`; `PutReference(metadata_read_failed)` leaves `reference_present=0`; the three trace mutations each return at least one error; the fake CrossHair UNKNOWN returns `status="unknown"`; re-run the real CrossHair probe on the corrected `all_globally_routable` and record the observed status. The scratch re-probe already observed `info: Not confirmed.`; if the actual helper still reports that, assert `unknown`; if it confirms, use a purpose-built inconclusive helper for the unknown case and keep `all_globally_routable` as a confirmed case. The fake TLC prints absolute paths.
9. `git diff --check`; then run `uv run --frozen --extra dev python -m pytest -q tests/test_repo_ascii.py` from the repository root to prove the plan and the harness are ASCII.
10. Review closure: `gh api repos/lukedawilson/fabriek/pulls/62/reviews/6303457908/comments --jq 'length'` returns 17; after the fixes, resolve each comment with a link to the test that covers it. Do not merge PR #62 until every High and Medium finding is either fixed or explicitly rebutted, and do not add any harness file to PR #60.
11. Design gate (satisfied): `/verify-fsm --advisory --design planning-docs/102-lifecycle-tooling-fix.md` returned PASS with 198 generated and 69 distinct states, depth 8, invariants `TypeOK`, `NoDeadlock`, `SingleWriter`, `ClaimDeleteQuiescent`, `ClosedComplete`, and `NoUnresolvedActive`, and no counterexample. The result is recorded in Review findings; the design gate is Verified. The plan remains not handover-ready only until the third two-reviewer round passes.

## Out of scope

- Porting the lifecycle core into the Kubernetes plugin or changing production plugin code.
- Adding any file to PR #60 or merging PR #60.
- Adding a CI workflow job for the lifecycle tooling. The commands above run locally or in a separately approved job.
- Full Kubernetes API modeling, liveness proofs, or a PlusCal implementation.
- Recovery from `Quarantined`; the example remains terminal there.
- Expanding the predicate DSL beyond the existing operators.
- CrossHair proving complex helpers; the adapter reports status, it does not strengthen the properties.
- The consumer migration and the production lifecycle owner.

## Sequencing

1. Keep PR #60 frozen. Verify the PR #60 worktree still has no `tools/lifecycle`, wrappers, or proposal document before and after this work. The design gate is already corrected and rerun: it keeps `Quarantined` terminal, removes only the `BeginCleanup` edge, drops `FencedMutation` from the gate evidence, and adds the pending claim and policy reachability checks. The earlier PASS is not valid evidence; the corrected gate is Verified in Review findings.
2. Land the predicate and registry mapping changes (findings 7 and 14), plus `ActionSpec.allowed_during_unresolved`, the destructive-action rejection, the `BeginCleanup.from_states` removal of `Quarantined`, `finalize(terminal_states=("Closed", "Quarantined"))`, and the terminal-state validation, and the `LoseLease` and `RefreshClaimMetadata` flags (the registry half of findings 1 and 4). The `BeginCleanup` removal and the `finalize(terminal_states=...)` call must be in place before `REGISTRY` is imported or finalized, so the example registry does not declare a terminal state with an outgoing edge. This must land before step 3 because the step 3 admission tests use the flags. The generated TLA+ depends on the mapping changes.
3. Land `observation.py`, the engine rewrite, and the state-observation tests (findings 1, 2, 3, and the engine half of finding 6).
4. Land the `DeleteClaim` guard and the fault metadata (findings 4 and 11).
5. Land the trace validator rewrite and its negative tests, including the moved adapter trace tests (findings 8, 9, 10).
6. Land the state-machine rewrite: expected-refusal propagation (finding 6), rule preconditions using `engine.is_allowed` (plan-review finding 5), terminal stuttering and fault strategies (findings 12 and 13).
7. Land the `KubernetesEnv.tla` pending deletion branches and regenerate `Lifecycle.tla` and `Lifecycle.cfg` (finding 17).
8. Land the adapter path, CrossHair, and multicast fixes (findings 5, 15, 16).
9. Update `README.md`, run the full verification matrix including the pending-deletion reachability runs, and only then request implementation review.
10. Do not merge PR #62 until the 17 PR findings and the plan-review findings are closed and PR #60 remains harness-free.

## Decisions (approved record)

1. Keep the framework: the action and invariant registry, predicate DSL, TLA generator, contract checker and import guard, fault-injecting fake gateway, and TLC/Apalache/CrossHair/Hypothesis adapters stay. This is a trust-core rewrite, not a replacement.
2. Handlers receive an immutable `StateSnapshot`; the live state is mutated only by the engine through validated `EffectResult.changes`.
3. A failed effect applies and traces its observations. A failed effect with a declared postcondition that is false is `EffectFailed` before mutation. A success with a true failure postcondition is fail-closed.
4. Invariant violations are not rolled back. The violating state is traced, recorded, and raised; the failing run raises `InvariantViolation`. The plan makes no claim that Hypothesis `@invariant` methods observe the violating state; the propagated exception is the failure signal.
5. Unknown-create blocks execution mutations but not lease loss or recovery observations. `LoseLease` and `RefreshClaimMetadata` are explicitly allowed; every destructive action stays blocked. Finalize rejects `destructive and (allowed_during_unresolved or reconciles)`, so neither escape hatch can bypass the block. The ledger resolves only when the post-state shows the job no longer unknown.
6. `DeleteClaim` requires `writers=0` and `pod_status="gone"`, and the generated TLA+ is regenerated from that guard.
7. Trace validation is stateful across steps: continuity, frame, effect provenance, computed target, and post-state invariants. `changes` is required on every step and has no default. A step that trips an invariant keeps the effect outcome; `invariant_violation` is ledger-only.
8. Predicate TLA+ uses `StateField.tla_name` for unprimed and primed references; membership alone renders a set; list literals are rejected.
9. Asynchronous claim and policy deletion are modeled as pending-or-complete branches in `KubernetesEnv.tla`; reachability is proved by the TLC ghost-variable run, not by a state count.
10. The state machine catches only `IllegalTransition`, `GuardFailed`, and `UnresolvedIntentError`; rule preconditions call `engine.is_allowed`; terminal stuttering is an explicit `_terminal_stutter` rule whose precondition uses `registry.terminal_states`, and it is excluded from the action rule-name set; fault strategies are real Hypothesis strategies.
11. CrossHair runs with `--report_all`; `UNKNOWN`, `info: Not confirmed.`, and empty output are `status="unknown"` and never `passed`; only `info: Confirmed over all paths.` or `No issues found` passes.
12. Every adapter resolves executable, JAR, model, and configuration paths before changing cwd.
13. Fault injection is strict: every method lists handled faults and raises `UnhandledFault` on a fault it does not implement.
14. Multicast addresses are rejected before the global-routability decision.
15. This work lands on PR #62 only. PR #60 must not include the harness, its wrappers, or its proposal document.
16. The plan number is 102 because 101 is in the PR #60 worktree, 097-100 are in flight on the unit-15 branch, and 096 is unused but out of sequence; the flat `planning-docs/` layout is the repository convention, so there is no tier subdirectory.
17. The complexity gate is recorded as resolved by the user's explicit choice of the full trust-core rewrite; the plan does not ask the complexity-checkpoint question.
18. The first two-reviewer plan round completed with fresh context and found one Critical, three Important, and five Minor/Important issues; all are applied. The second two-reviewer round completed and found one Critical and fourteen further Important and Minor issues; all are applied in this revision and recorded below. The loop is not complete: a fresh third two-reviewer round must pass before handover, and Critical or Important findings block implementation.
19. Terminal states are declared in the registry as `Closed` and `Quarantined`; `finalize` rejects any action whose `from_states` intersects them, and the checker asserts the declared set equals the states with no outgoing action when terminal states are declared. `Quarantined` remains terminal only after removing it from `BeginCleanup.from_states`; the other terminal-state semantics are unchanged.
20. The earlier TLA+ gate PASS is withdrawn: the gate model's `Quarantined`-terminal abstraction did not match the registry's `BeginCleanup.from_states`, and `FencedMutation` was vacuous. The corrected gate keeps `Quarantined` terminal, removes only the `BeginCleanup` edge, drops `FencedMutation` from gate evidence, and adds pending claim and policy reachability checks. The corrected model passed TLC at 198 generated and 69 distinct states, and the `/verify-fsm --advisory --design planning-docs/102-lifecycle-tooling-fix.md` reproduction returned the same PASS with depth 8, the six invariants, and no counterexample; the design gate is Verified. The third two-reviewer round is the remaining handover blocker.

## Review findings (approved record)

### Plan gate: corrected model TLC PASS, `/verify-fsm` handover gate PASS

The earlier gate PASS (198 generated / 69 distinct) is withdrawn as evidence because the gate model's terminal-state abstraction did not match the registry: the gate treated `Quarantined` as terminal while `BeginCleanup.from_states` included it at `example.py:378` and `spec/Lifecycle.tla:170`. The correction keeps `Quarantined` terminal in the design and removes only the `BeginCleanup`-from-`Quarantined` edge; it does not remove `Quarantined` from the terminal set.

The corrected gate model at `.fsm/lifecycle-contract-tooling/fsm/LifecycleFix.tla` (gitignored) was run with TLC 1.7.4 from `/Users/luke/dev/work/dev-tooling/fabriek/tools/lifecycle/.tools/tla2tools.jar`:

- Main run PASS (direct TLC run and `/verify-fsm --advisory --design planning-docs/102-lifecycle-tooling-fix.md` reproduction): `Model checking completed. No error has been found.` 198 states generated, 69 distinct states found, depth 8. Invariants checked: `TypeOK`, `NoDeadlock`, `SingleWriter`, `ClaimDeleteQuiescent`, `ClosedComplete`, `NoUnresolvedActive`. No counterexample was produced. The state count matches the earlier run because removing an invariant changes no transitions; the checked invariant set and the model file are the corrected ones. The `/verify-fsm` run is the Verification step 11 handover reproduction; it used TLC 2.19 from the tla2tools 1.7.4 JAR. The command's `-modelcheck` option is not accepted by TLC 2.19, so the run used the canonical `tlc2.TLC LifecycleFix.tla -config LifecycleFix.cfg -workers auto` invocation.
- Pending claim reachability: `PendingReach.tla` with `INVARIANTS NoPendingClaim` produced `Invariant NoPendingClaim is violated.` at 170 generated / 73 distinct states, with `claim_pending_seen = 1`, `claim = "present"`, and `delete_accepted = 1` in the trace state.
- Pending policy reachability: `PendingReach.tla` with `INVARIANTS NoPendingPolicy` produced `Invariant NoPendingPolicy is violated.` at 266 generated / 99 distinct states, with `policy_pending_seen = 1`, `policy = "present"`, and `delete_accepted = 1` in the trace state.
- Negative copy: the corrected model with the `DeleteClaim` `writers = 0` and `pod = "gone"` guards removed produced `Invariant ClaimDeleteQuiescent is violated.` at 232 generated / 84 distinct states. The trace ends in `DeleteClaim` with `claim = "deleted"` and `pod = "none"`, which is not `"gone"`.
- `FencedMutation` is excluded from the gate evidence. It could never fail because every destructive gate action required `lease = 1` and `LoseLease` moved the lifecycle to `Quarantined` where only `Stutter` was enabled; `test_removing_the_fence_guard_breaks_the_invariant` covers the counter at the unit level with a seeded `Executing`, `lease_held=0` state.
- `BeginCleanup` is enabled only from the gate's `Executing` phase (the gate does not model the export phase, so `Exported` is out of its abstraction); `Stutter` is enabled in `Closed` and `Quarantined`.

The direct corrected-model TLC run and the `/verify-fsm` advisory reproduction both PASS and are recorded above. Verification step 11 is satisfied: the design gate is Verified for handover with 198 generated and 69 distinct states, depth 8, and invariants `TypeOK`, `NoDeadlock`, `SingleWriter`, `ClaimDeleteQuiescent`, `ClosedComplete`, and `NoUnresolvedActive`; the gate run produced no counterexample. The plan remains not handover-ready until the third two-reviewer round passes. This record does not claim that round is complete. The pre-correction PASS remains withdrawn; the corrected model and this reproduction are the gate evidence.

### PR #62 review 6303457908 closure

All 17 findings are assigned above. Findings 1, 2, 3, 6, 7, 8, 9, 10, 12, 13, 14, and 17 are covered by the core rewrite. Findings 4, 5, 11, 15, and 16 are covered by inline fixes. The plan's tests map each finding to at least one negative test in `test_trust_negatives.py`; the PR review is not closed until the implementer reruns those tests and resolves the GitHub comments.

### Plan-review round 1: complete, findings applied

Two fresh-context reviewers ran against the first revision: one on structure and coverage, one on assumptions and blind spots. The round found one Critical, three Important, and five Minor/Important issues. Every finding is recorded with its resolution below. That round is closed; the second round is recorded next.

| # | Severity | Finding | Resolution |
| --- | --- | --- | --- |
| 1 | Critical | `Quarantined` is not terminal. `BeginCleanup.from_states` includes it at `example.py:378` and `spec/Lifecycle.tla:170`, so the derived terminal set is `{"Closed"}`, not `{"Closed", "Quarantined"}`. The plan's terminal-state text, tests, and "no recovery from Quarantined" claim were false. The design gate treated `Quarantined` as terminal while the registry allowed that edge. | Remove `Quarantined` from `BeginCleanup.from_states`; update Design 4 and 6, the terminal tests, and the generated TLA+. Add `finalize(terminal_states=("Closed", "Quarantined"))`, reject any action whose `from_states` intersects it, and assert in the checker that no declared terminal state is an action source and that the declared set equals the no-source set when terminal states are declared. The gate PASS was withdrawn and rerun on the corrected model; it is Verified. |
| 2 | Important | Verification step 7's "more distinct states than 2,574" is false: reviewer runs give 2,574 at head, 2,714 with pending deletion, and 2,474 with the `DeleteClaim` guard added. The pending-deletion test did not prove reachability. | Replace the count assertion with "TLC passes"; record the counts without a threshold. Add the `PendingReach.tla` ghost-variable TLC runs in Verification step 7 for `claim_deleted=0` and `policy_present=1` after an accepted delete. Change the test to textual model assertions only and name the TLC trace as the reachability proof. |
| 3 | Important | CrossHair: the installed tool can emit `UNKNOWN` with empty output and no "No issues found". The CrossHair design paragraph, the unverified assumption, and the real test `tests/test_adapters.py:112-120` were wrong or incomplete because the real test asserted `passed=True`. | Run CrossHair with `--report_all`; parse `info: Confirmed over all paths.`, `info: Not confirmed.`, `UNKNOWN`, `counterexample`, and `No issues found`; treat empty or unconfirmed output as `unknown`. Add `CrosshairResult.status` with derived `passed`. Add the real test to the change surface and assert the observed status: `all_globally_routable` was `unknown`, `at_most_one` is `passed`. Re-probe after the helper change. |
| 4 | Important | `reconciles=True` bypassed the destructive-action block. The plan only rejected `destructive and allowed_during_unresolved`, so a destructive action could still reconcile its way past an unresolved create. | `_validate_action` now rejects `destructive and (allowed_during_unresolved or reconciles)`. Add `test_destructive_action_cannot_reconcile`. State the invariant in Design 4 and decision 5. |
| 5 | Minor/Important | Machine rule preconditions checked only `engine.state.lifecycle_state in from_states`, so they did not agree with `execute` on guards or unresolved admission. | Every rule precondition calls `engine.is_allowed(action_name)`. Add `test_rule_preconditions_use_engine_admission` and update `machine.py` and Design 6. |
| 6 | Minor/Important | The step 3 tests depend on the step 4 `allowed_during_unresolved` and reconcile flags. | Move `ActionSpec.allowed_during_unresolved`, the destructive-action rejection, the terminal declaration, and the `LoseLease` and `RefreshClaimMetadata` flags into sequencing step 2, before the engine and its tests. |
| 7 | Minor/Important | The existing trace tests at `tests/test_adapters.py:123-141` were not in the change surface, and their source-state error assertion did not match the stateful validator. | Move both tests to `test_trace_validate.py`; the mutated `before.lifecycle_state` now asserts the continuity error. Remove the imports only they used. |
| 8 | Minor/Important | The gate's `FencedMutation` was vacuous. Every destructive action required `lease=1`, and `LoseLease` left only `Stutter`, so the counter could never increment. | Remove `FencedMutation` from the gate evidence and state that `test_removing_the_fence_guard_breaks_the_invariant` covers it. Retain the `ClaimDeleteQuiescent` negative proof. |
| 9 | Minor/Important | Line and verification mismatches: actions were cited as `example.py:207-632`; the egress predicate was cited as `:849-860`; the marker note implied all three constants were asserted; `changes` was not required on every trace step; the verification "positive count" did not match a real TLC check; finding 6 was missing from sequencing step 6. | Correct to `example.py:207-697`; `example.py:822-847` with predicate `:844-847`; only `MetadataStatuses` is asserted at `test_tla_generator.py:101`; `changes` is a required `TraceStep` field with no default and the CLI rejects a step that omits it; Verification step 7 now uses a pass plus reachability and records counts; finding 6 is in sequencing step 6. |

### Plan-review round 2: complete, findings applied, third round required

Two fresh-context second-round reviewers ran against the revision that applied round 1. The round found one Critical and fourteen further Important and Minor issues. Every finding is recorded with its resolution below. Because Critical and Important findings were found, the loop is not complete: a fresh third two-reviewer round must pass before handover.

| # | Severity | Finding | Resolution |
| --- | --- | --- | --- |
| 1 | Critical | The engine and machine plan could let `InvariantViolation` be swallowed, and the plan claimed Hypothesis `@invariant` methods see the violating state after a rule raises. | Keep `_step` propagation: catch only `EXPECTED_REFUSALS`, never the base `LifecycleContractError`. `test_machine_reports_a_real_invariant_counterexample` asserts the run fails with `InvariantViolation`. Delete the `@invariant`-sees-state claim; the propagated exception is the failure signal. The trace keeps the effect outcome and the ledger records `invariant_violation`. |
| 2 | Important | `_terminal_stutter` adds a `rule_` entry that breaks `test_machine_has_one_rule_per_registered_action`. | Update the rule-name test to exclude or allow `_terminal_stutter` and assert it separately; name the rule consistently as `_terminal_stutter` in Design 6 and Tests. |
| 3 | Important | Sequencing step 2 did not include both the `BeginCleanup.from_states` removal and `finalize(terminal_states=("Closed", "Quarantined"))` before `REGISTRY` imports or finalizes. | Add both to step 2 and state that they must land before `REGISTRY` is imported or finalized, so no terminal state has an outgoing edge. |
| 4 | Important | The plan described the correction as removing the `Quarantined` terminal abstraction, but `Quarantined` stays terminal; only the `BeginCleanup`-from-`Quarantined` edge is removed. | Reword every gate and sequencing claim: keep `Quarantined` terminal and remove only the `BeginCleanup` edge. |
| 5 | Important | Trace tests did not cover an invalid outcome, missing or extra state fields, multiple errors, or a CLI trace missing `changes`; the `TraceStep` outcome on an invariant violation was undefined. | Add `test_rejects_invalid_outcome`, `test_rejects_missing_state_field`, `test_rejects_extra_state_field`, `test_reports_multiple_errors`, `test_cli_rejects_trace_step_without_changes`, and `test_invariant_violation_trace_keeps_effect_outcome`; define the trace-versus-ledger outcome split in Design 3. |
| 6 | Important | The reused-UID test could not reach `Cleaning` after `RefreshClaimMetadata(pvc_uid_reuse)` because that fault quarantines. | Pre-seed a `Cleaning` state with the mismatched `claim_uid`; do not drive the fault and then force the state. |
| 7 | Important | The plan described `_cleaning` as the active-job path; the default is quiescent (`complete_job=True`). | Document `_cleaning(complete_job=True)` as the default quiescent helper and `_cleaning(complete_job=False)` as the active-writer path. Do not add a second quiescent helper. |
| 8 | Important | The `Quarantined` sibling sweep missed `test_fault_matrix.py:127-131` and `:175-180`; the fence test did not seed a state where the counter can increment. | Add both ranges to the sweep, rewrite the fence test with a pre-seeded `Executing`, `lease_held=0` state, and use a pre-seeded `Cleaning` state for the reused-UID test. |
| 9 | Important | The checker gained a terminal-state source assertion but had no test, while Files promised the check. | Add `test_checker_reports_terminal_state_source`. |
| 10 | Important | There was no Verification step for `/verify-fsm`, and the gate was treated as verified without a recorded rerun. | Add Verification step 11; it records the direct corrected-model TLC PASS and the `/verify-fsm` reproduction PASS (198 generated / 69 distinct, depth 8, six invariants, no counterexample), so the design gate is Verified. The third review round remains the handover blocker. |
| 11 | Important | Status and conventions were wrong: `Status: READY` instead of the README's APPROVED convention. | Set `Status: APPROVED`, cite `planning-docs/README.md`, and qualify the gate state honestly; the gate is now Verified. |
| 12 | Important | The `Lifecycle.tla` change description omitted the `BeginCleanup` `from_states` change. | Add it to Files and Design 9. |
| 13 | Important | Test wording and numbering, the plan-review finding 5 label, the terminal-set source, the stutter rule name, custom-terminal coverage, and the CrossHair helper re-probe were unresolved. | Fix the test descriptions; describe the terminal set via `registry.terminal_states`; name the stutter rule compatibly; add `test_custom_terminal_state_is_respected`; re-probe `all_globally_routable` after the helper change or use a purpose-built inconclusive helper; label `plan-review finding 5` in sequencing step 6. |
| 14 | Minor | Line references were still inconsistent. | Use actions `example.py:207-697`; egress `example.py:822-847` with predicate `:844-847`; only `MetadataStatuses` at `test_tla_generator.py:101`. |

### Remaining work before handover

The design gate is no longer open: `/verify-fsm --advisory --design planning-docs/102-lifecycle-tooling-fix.md` returned PASS with 198 generated and 69 distinct states, depth 8, the six invariants above, and no counterexample in the gate run.

1. Third plan re-review. A fresh two-reviewer round must run on this revision. Critical or Important findings block implementation. The plan review loop is not complete.
2. Implementation evidence. The implementer still must run TLC and Apalache on the regenerated `Lifecycle.tla`, run the pending-deletion reachability traces, and pass the full test matrix.
3. PR #62 closure. All 17 review comments must be resolved with test links, and PR #60 must remain harness-free.

The plan status is APPROVED per `planning-docs/README.md` (no placeholders, decisions recorded). It is not review-complete: the corrected-model TLC run and the `/verify-fsm` advisory reproduction both passed, the design gate is Verified, and the third review round remains.

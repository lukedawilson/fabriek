# Plan 073: worktree-isolated runs

> **Status: COMPLETED**

**Goal:** Every `fabriek` pipeline run executes in a dedicated git worktree (one worktree per document source, N >= 1), the `fanout` subcommand disappears because worktree isolation becomes the only run mode, and the sync-back concurrency machinery (baselines, conflicts, host-added detection, `merge_on_conflict`) is removed because the worktree's only writer is the engine.

**Size:** Large. One design spans cli/fanout unification, worktree lifecycle reuse, sync-back surgery, a config-surface removal, error-guide and docs updates, and the absorption of plan 072's unstarted outcome-token work.

**Tech stack:** Python 3.12 engine (`src/fabriek/engine/cli.py`, `fanout.py`, `sync_back.py`, `isolation.py`, `loaders.py`), `src/fabriek/core/config.py`, git worktree plumbing, pytest (`tests/test_fanout.py`, `test_055_cli.py`, `test_sync_back.py`, `test_isolation.py`, `test_agent_error_guide.py`, `test_029_merge_on_conflict.py`), docs.

## Evidence

- The incident that motivates this: a run executing in the main checkout failed its test step with AE-SBX-016 on `planning-docs/072-fanout-outcome-token.md` because plan-072 work landed on main while the run was in flight. The conflict rule is `exp != real AND real != base` (sync_back.py:255-261); hard conflicts raise and copy nothing (isolation.py:1310-1330). The detector worked as designed; the second writer existed only because the run was not isolated.
- `fanout` exists as a parallel mode: dispatch at cli.py:464-466, help line at cli.py:45. It requires at least two entries (fanout.py:138-146), names worktrees `fanout-<slug>` on branches `loop/fanout/<slug>` (fanout.py:194-203), always runs `git worktree add` (fanout.py:207-221, the add itself at 216), and an existing worktree makes the entry SKIPPED (fanout.py:380-404).
- Outcome detection is substring-based and known-broken: `FINISHED_MARKER`/`FAILED_MARKER` (fanout.py:40-41), `is_finished_line`/`is_failed_line` use `marker in line` (fanout.py:276-281), `consume_stream` early-returns on the finished match (fanout.py:305-322). Plan 072 (APPROVED on main, unstarted, no token code in src: grep for `FABRIEK_FANOUT_OUTCOME` returns nothing) replaces this with a per-run token protocol; this plan absorbs it.
- The child is a stock single-run invocation: `sys.executable -m fabriek <child-pipeline> <doc flags>` with `cwd=<worktree>` (fanout.py:195-198, 410-413), so children re-enter `cli.main`. The child run path (cli.py:485-534) stamps the plan on success via `mark_plan_completed` (cli.py:522, loaders.py:33-59), prints the human markers (cli.py:524-527), then keep-alives in `_wait_for_interrupt` (cli.py:84-89).
- State-dir determinism keeps artifacts stable: `default_state_dir` = `~/.fabriek/runs/<sha256(abspath(pipeline))[:12]>/` (config.py:924-931). A deterministic worktree path gives a deterministic state dir, which is why run dirs `2c9d6bd62e35`/`b64a75cb97e9` kept their checkpoint DBs across four fanout attempts. Resume itself is not automatic: the thread id comes from `--resume` or a fresh uuid4, and only the `--resume` branch loads checkpoints (graph.py:212-223). Reuse must preserve the stable path.
- The commit action runs in the child's cwd (the worktree) and is gated on `commit_allowed` = `git_worktree_clean(Path.cwd())` at run start (graph.py:240, actions.py:206-260). A freshly created worktree is always clean, so auto-commit can never be skipped on the create path.
- The sync-back machinery to remove, all verified: `merge_append_only` (sync_back.py:56-80), `host-added` classification (sync_back.py:245-252), the merge-spec partition (sync_back.py:263-287), the `baseline` and `merge_on_conflict` parameters (sync_back.py:216), `_reset_export_to_host` (isolation.py:1244-1253), baseline plumbing (isolation.py:811, 950-951, 1272, 1320-1323, 1328-1330; step_workspace.py:152, 186), the 029 merge loop (isolation.py:1291-1308) and conflict raise (isolation.py:1310-1330).
- The `merge_on_conflict` config surface, all verified: field (config.py:692), path coercion and validation (config.py:710-728), the redundancy model validator (config.py:834-853), the live declaration `merge_on_conflict: [aidlc-docs/audit.md]` (fabriek/pipeline.yaml:49), docs (docs/pipeline.md:98, 260-276; docs/setup.md:192), qa templates (onboarding/templates/qa.agent.md:90, fabriek/sdk_agents/qa.agent.md:90), the error-guide row (agent_error_guide.md:5), and the test pins (test_agent_error_guide.py:44, 130, 135, 155, 168, 176; tests/test_029_merge_on_conflict.py in full).
- The lane boundary stays: engine-allowlist.yaml via allowlist.py, checked inside `sync_back` before any copy/delete/merge is applied (sync_back.py:291-308; the raise after the fact is isolation.py:1279-1286).
- `provider_wire.py` mentions `aidlc-docs/audit.md` only in a docstring (provider_wire.py:8); the audit file itself is written by the AI-DLC SDK, whose append path is external tooling (see Assumptions, Unverified 1).

## Files

**Create:** none.

**Modify:**

- `src/fabriek/engine/cli.py` (unified entry): drop the fanout dispatch (464-466) and help line (45). `main`'s default path splits: when `FABRIEK_FANOUT_TOKEN` is in `os.environ`, run the child run path (today's 485-534); otherwise run the orchestrator (fanout.py's `_run_fanout`). Add the 072 child-side machine-line emission (`_emit_outcome`, Design 4).
- `src/fabriek/engine/fanout.py` (orchestrator): `validate_entries` accepts 0..N entries and resolves zero-source runs through the loader's `default_source_slug` hook (Design 3); worktree reuse in the create phase (Design 2); the 072 token protocol (Design 4); the child argv re-roots document paths into the worktree (Design 9); the parser gains `--viz-port` and forwards it to children like `--no-viz` (Design 1).
- `src/fabriek/engine/registry.py`: `DocumentLoader` gains the optional `default_source_slug() -> str | None` hook (None by default); `src/fabriek/engine/extensions/aidlc.py` implements it via `get_current_unit`.
- `src/fabriek/engine/sync_back.py`: remove `merge_append_only`, the `baseline` parameter, host-added classification, and the merge-spec partition; `SyncBackReport` loses `merged_paths` and `host_added_paths` (Design 5, 6).
- `src/fabriek/engine/isolation.py`: remove `_reset_export_to_host`, `self._baseline`, the 029 merge loop, and the conflict raise; `_sync_back` calls `sync_back` without baseline/merge arguments (Design 5).
- `src/fabriek/engine/step_workspace.py`: drop the `_baseline` snapshot (line 152) and the `baseline=` kwarg in `StepWorkspace.sync_back` (178-188, the call at 186).
- `src/fabriek/core/config.py`: remove the `merge_on_conflict` field and its three validators (Design 6).
- `fabriek/pipeline.yaml`: remove the `merge_on_conflict` comment block and declaration (lines 46-49).
- `src/fabriek/engine/agent_error_guide.md`: remove the AE-SBX-016 row (line 5).
- `src/fabriek/engine/onboarding/templates/qa.agent.md` and `fabriek/sdk_agents/qa.agent.md`: drop the `merge_on_conflict` mention (line 90) and the `merge_append_only` example (line 102: `_snapshot` stays in the example) in both.
- `CHANGELOG.md`: add a one-line entry recording the `merge_on_conflict` removal and the worktree-only run mode.
- `docs/cli.md`: rewrite the fanout section (47-66) as the run mode, single-entry included, and record the `--viz-port` forwarding and the new `--dry-run` semantics (Design 1).
- `docs/pipeline.md`: update the `merge_on_conflict` row (98) and rewrite the sync-back section (260-276) for the conflict-free invariant.
- `docs/setup.md`: drop the AE-SBX-016 troubleshooting row (192).

**Modify (tests):**

- `tests/test_fanout.py`: TestValidateEntries flips to accept zero/one entries (173-181); TestStreamMatchers replaced by `match_outcome_line` tests (361-368); `consume_stream` Popen tests rewritten for machine lines (388-430); new reuse tests for the worktree create phase.
- `tests/test_055_cli.py`: machine-line emission tests with the token env set and unset; the existing KEEPALIVE_LINE tests stay green (the human line still prints).
- `tests/test_sync_back.py`: delete the conflict/merge/host-added tests (65, 218-387); keep the diff-copy, symlink, cache, exclude, and whole-tree tests, dropping their now-dead `report.conflicts == ()` assertions (47, 89, 105, 127, 159); the host-side-drift exclude test (178) drops its `baseline=` kwarg and its `.conflicts` assertions (173, 188); the determinism test (215) drops its `a.conflicts == ()` assertion and the `"conflict"` kind from its input changes dict (207); add a signature test for the new conflict-free `sync_back`.
- `tests/test_step_workspace.py`: the three `sync_back` round-trip tests (78, 89, 99) keep running with the baseline dropped and their `report.conflicts == ()` assertions (84, 109) removed.
- `tests/test_036_banned_commands_and_lane_boundary.py`: `TestSyncBackLaneBoundary` (139-187) keeps its four tests, but the `sync_back` calls drop `baseline=` (145, 158, 184) and `merge_on_conflict=` (171-173); `test_merged_path_is_checked_too` (165) stops asserting `report.merged_paths` (line 175) and checks the merged path's lane membership instead.
- `tests/test_isolation.py`: delete the conflict/merge/baseline tests (1229, 1304, 1331, 1371, 1408, 1454, 1490); keep the cache/exclude suite (1527+); the kept tests at 1214 and 1288 drop their dead `backend._baseline = ...` assignments.
- `tests/test_cli.py`: delete `TestFanoutDispatch` (396-405); drop `"fanout"` from `TOP_HELP_COMMANDS` (452) and the `("fanout", "fabriek.engine.fanout", "_fanout_parser")` entry from `SUBCOMMAND_PARSERS` (460); the help-output and parser-table assertions adjust accordingly.
- `tests/test_agent_error_guide.py`: drop AE-SBX-016 from AGENT_VISIBLE_CODES (44) and the five 016 assertions (130, 135, 155, 168, 176).

**Delete:**

- `tests/test_029_merge_on_conflict.py` (nine tests, the whole file).

**Read (context only):** `planning-docs/072-fanout-outcome-token.md` (the absorbed design), `src/fabriek/engine/loaders.py` (loader flags and stamping), `src/fabriek/engine/graph.py` (state dir and commit_allowed), `src/fabriek/engine/actions.py` (commit action), `src/fabriek/engine/hostboundary.py` (git-repo requirement).

## Design

### 1. One mode: worktree isolation for every run

`fabriek [PIPELINE] [doc flags]` always orchestrates: plan the worktrees, create or reuse them, spawn one child per entry, pump prefixed output, print the outcome table, keep-alive. The parent/child split is decided by the token env var, not by argv: a child invocation (`-m fabriek`, which fanout.py:195-198 already builds) sees `FABRIEK_FANOUT_TOKEN` set and runs the existing single-run path (cli.py:485-534) directly. Standalone interactive runs without the env var go through the orchestrator like everything else.

The unified parser keeps the run surface complete: it gains `--viz-port` (cli.py:125-128), forwarded to children like `--no-viz`, and `--dry-run` renders the orchestration plan (fanout.py:524) instead of the old single-run validation summary (cli.py:507-509); docs/cli.md records the change.

Guard: when the cwd is itself a loop worktree (its branch is under `loop/`), run in place instead of creating a nested worktree. This preserves the current manual workflow (the 070 implementation run inside its worktree) and prevents `git worktree add` inside a worktree.

Rejected: keeping the direct in-place run as the default mode (it is exactly the mode that produced the incident); keeping `fanout` as a separate command (the user's decision: fanout becomes the mode); an explicit `--in-place` flag (reintroduces a second mode the invariant excludes).

### 2. Worktree lifecycle: create once, reuse forever

Naming stays as today (fanout.py:194-203): worktree `<worktree-root>/fanout-<slug>`, branch `loop/fanout/<slug>`, forked from `--base-ref` (default HEAD). The create phase changes: when the worktree directory and the branch both exist, reuse them (no `git worktree add`, no SKIPPED); when neither exists, create as today; when the directory exists but the branch does not (a half state, e.g. after a branch delete that bypassed `git worktree remove`), fail with a loud usage error naming `git worktree remove <path>`.

Reuse is what keeps retries cheap: the deterministic worktree path gives the deterministic pipeline path, hence the deterministic state dir (config.py:924-931), so run artifacts and the checkpoint DB stay at a stable path. Re-runs do not auto-resume: graph.py:212-213 derives the thread id from `--resume` or a fresh uuid4, and only the `--resume` branch loads checkpoints (graph.py:216-223); the orchestrator forwards no `--resume` (fanout.py:537-545 forwards only `--max-attempts`/`--env`/`--no-viz`). Resume is a manual in-worktree step via the in-place guard: `cd <worktree> && fabriek <pipeline> --resume <thread> <doc flags>`. Reuse is only possible from a clean worktree: `check_tooling_integrity` (graph.py:156, hostboundary.py:112-140) runs before everything and hard-refuses a run when a tooling path is dirty relative to HEAD, and the commit action's own gate (graph.py:240, actions.py:42-47) skips loudly when the tree is dirty. Under Design 6 every run leaves tooling-path drift (the audit appends), so the operator commits that drift as the end-of-run step before re-running; a dirty reused worktree is refused by name, not silently reused.

Rejected: always re-creating the worktree (loses the stable artifact path and would strand salvageable uncommitted work); auto-removing a stale worktree (destructive, and the repo's delete rules require an explicit human decision).

### 3. Entry count: zero to N

`validate_entries` (fanout.py:138-146) drops the `len(entries) < 2` branch. Zero document sources (a bare `fabriek PIPELINE` with no `--plan`/`--aidlc-unit`/custom loader flag) resolves through the registry's defaultable loader, not to a fixed slug: `DocumentLoader` (registry.py:24-46) gains one optional hook, `default_source_slug() -> str | None` (returns None by default), and the orchestrator calls it when exactly one defaultable loader exists and no loader produced entries. The ai-dlc loader implements it via `get_current_unit` (engine/extensions/aidlc.py:98-115), so the single entry takes the current unit's slug. When no loader is defaultable, or the hook resolves to None (e.g. aidlc-state.md has no Current Stage), the entry uses slug `run` and the child runs unit-less (select_loader returns None, loaders.py:134-139). One source is a single worktree; many sources are the parallel fanout of today. The duplicate-slug check stays.

Rejected: making bare runs unconditionally unit-less (breaks today's bare-run autodetect, which this repo's dogfood loop uses: the child resolves the defaultable loader when no doc flag is present); special-casing the ai-dlc loader inside the generic orchestrator (the hook stays on the loader Protocol so other defaultable loaders can join); deriving the zero-source slug from the pipeline path hash (the slug should be readable and should match what the run actually builds).

### 4. Outcome protocol: absorb plan 072 verbatim

The token protocol replaces the substring markers: `TOKEN_ENV = "FABRIEK_FANOUT_TOKEN"` and `OUTCOME_PREFIX = "FABRIEK_FANOUT_OUTCOME:"` in fanout.py; the parent generates `uuid.uuid4().hex` once per run and passes it via `env=_child_env(token)` on the Popen (fanout.py:410-413); the child emits `FABRIEK_FANOUT_OUTCOME:<token>:SUCCESS`/`:FAILURE` with `flush=True` next to the existing human markers (cli.py:524-527); the pump matches exact prefixes via `match_outcome_line` and drops `is_finished_line`/`is_failed_line` (fanout.py:276-281). All 072 Design sections 1-6 apply as written, including the flush of the human keep-alive line and the deliberate `--no-viz` behaviors. Plan 072's plan doc is marked implemented by this plan.

Rejected: leaving the substring matchers in place (two live misclassification incidents already); implementing the token on the command line instead of env (072 Design 2's rejection stands: token visibility in `ps` and argv echoes).

### 5. Sync-back simplification: the conflict-free invariant

The invariant: the run worktree is engine-owned. It is created from a base commit, the only writer to its working tree is sync-back itself (the child runs against the export, and the commit action only commits), and nothing else may touch it. Under that invariant, `real` (the worktree snapshot) can only differ from `base` through sync-back's own previous copies, so the four-way classification collapses:

- `exp` missing, `real` present: deleted (the agent deleted the file).
- `real` missing, `exp` present: added.
- both present, differing: modified (the normal case; no baseline needed to distinguish it from a conflict, because a conflict is impossible).
- identical: no-op.

Remove the `baseline` parameter from `sync_back` (sync_back.py:216), the baseline plumbing in `isolation.py` (811, 950-951, 1272, 1320-1323, 1328-1330) and `step_workspace.py` (152, 186), `_reset_export_to_host` (isolation.py:1244-1253), the host-added branch (sync_back.py:245-252), the conflict classification and raise (isolation.py:1310-1330), and the now-dead conflict fields: `SyncPlan.conflicts` (sync_back.py:40), `SyncBackReport.conflicts` (sync_back.py:48), the `plan_sync_back` conflict bucket (sync_back.py:148, 152-153), and every `conflicts=` argument on the report constructions (sync_back.py:161, 305, 316, 330). The 036 lane boundary (sync_back.py:291-308) stays; the AE-SBX-016 raise site goes with the raise, and the error-guide row goes too (agent_error_guide.md:5). The lane check stays.

The invariant is stated in docs/pipeline.md and enforced by Design 1 (the in-place guard) plus Design 2 (the half-state error): nothing can silently start a second writer.

Rejected: keeping the detection as dead code (dead code rots and the user directed removal); keeping host-added detection via the baseline (it is the only remaining consumer of the baseline, and the invariant makes it unreachable).

### 6. merge_on_conflict removal

Delete the whole surface: the config field (config.py:692), the path coercion entry (config.py:710), the validator (config.py:725-728), the redundancy model validator (config.py:834-853), the live declaration and its comment (fabriek/pipeline.yaml:46-49), the in-file plumbing in isolation.py (the DockerBackend parameter at 772, the attribute at 809, the `_sync_back` call-site kwarg at 1274, and the `startup_sandbox` construction at 1883, whose `merge_on_conflict=list(cfg.merge_on_conflict)` argument must go when the field is removed), the `merge_on_conflict` parameter (sync_back.py:216), the sync_back partition (sync_back.py:263-287), the 029 merge loop in `_sync_back` (isolation.py:1291-1308), `merge_append_only` (sync_back.py:56-80), the doc rows and section (docs/pipeline.md:98, 260-276; docs/setup.md:192), the qa-template mentions (both files, line 90), and the test file (tests/test_029_merge_on_conflict.py).

`aidlc-docs/audit.md` stays a plain tracked file, but the end-state claim changes: tooling paths (`aidlc-docs`, `tools`) are excluded from the loop commit (hostboundary.py:34 TOOLING_DIR_NAMES, actions.py:230 tooling_exclude_pathspec, graph.py:157, 242), so the loop's per-run appends sync back into the worktree as an uncommitted tooling-path change. The operator commits the worktree's `aidlc-docs/` drift (the audit appends, and any other tooling-path change the run produced) inside the worktree before merging the branch (and before any re-run: check_tooling_integrity refuses a dirty worktree, Design 2); the merge into main then unions the append-only tails like any other file change. This preserves today's division of labor: the loop writes the audit log, the operator commits it (pre-073 that commit happened in the checkout; now it happens in the worktree).

Rejected: excluding `aidlc-docs/audit.md` from the tooling-exclusion pathspec so the loop commits it (loop-committing a tooling path breaks the operator-owned tooling invariant, and AI-DLC forbids the loop overwriting the audit file); keeping the field with an inert implementation (an accepted-but-ignored config key lies to pipeline authors); repointing the audit path at a cache (the audit log must stay in the repo).

### 7. Commit and stamping unchanged

The commit action (actions.py:206-260) and the plan stamp (`mark_plan_completed`, cli.py:522, loaders.py:33-59) are untouched in mechanism; the stamp's target moves: it writes the plan copy inside the worktree (Design 9), never main. The child commits on the worktree branch; the parent never merges, pushes, or lands (the operator merges each branch by hand, as fanout already documents).

### 8. Docs

docs/cli.md: the fanout bullet (47-66) becomes the run-mode description: worktree per source, N >= 0, zero-source resolution through the defaultable loader, reuse semantics, in-place guard, outcome table, exit codes, and the flag table records the `--viz-port` forwarding and the new `--dry-run` semantics. docs/pipeline.md: the sync-back section (260-276) states the invariant and the conflict-free copy rules, and documents the operator's landing step (commit the worktree's tooling-path drift, then merge the branch). docs/setup.md drops the 016 row (192).

### 9. Document sources resolve into the worktree

The `--plan` loader emits the document as an absolute host path (loaders.py:97: `invocation=("--plan", str(path.resolve()))`); fanout re-roots only the pipeline (fanout.py:178, 196). Under the unified mode the document path re-roots into the worktree like the pipeline: the child's `--plan` argument becomes `<worktree>/<path relative to the repo root>`, so the child reads the plan from the worktree's own tracked `planning-docs/` copy, and `mark_plan_completed` stamps the worktree's copy - which rides the loop commit (planning-docs is not a tooling path) and the operator's merge. Main's working tree is never read or written by a run. The `--aidlc-unit` loader is already isolated (it passes only the slug).

Rejected: stamp-in-main with the operator committing the stamp separately (violates Decision 4, main stays clean); leaving the `--plan` argument as the absolute main-checkout path (violates Decision 3 commit-first on the read side and Decision 4 on the write side).

## Dead code to remove

The dev agent MUST run its own sweep, not only verify the entries below: for every removed symbol, grep for siblings of the same kind (error-code members whose only readers were the removed path, call sites passing an always-null parameter, import-time registrations the removed feature no longer reaches, tests, docs, qa fixtures, and scripts referencing it). This list is a floor, not the set.

- `merge_append_only` (sync_back.py:56-80) and every caller/test: the 029 merge loop in isolation.py:1291-1308 and the merge tests in test_sync_back.py (218-341) and test_isolation.py (1331, 1454, 1490).
- `SyncBackReport.merged_paths`, `.host_added_paths`, and `.conflicts`, plus `SyncPlan.conflicts` and the `plan_sync_back` conflict bucket (sync_back.py:40, 48, 148, 152-153) and the `conflicts=` report arguments (sync_back.py:161, 305, 316, 330), and every consumer: isolation.py's merge loop and the audit record at isolation.py:1331-1337 (the merged_paths/host_added_paths keys at 1335/1336).
- `sync_back`'s `baseline` parameter (sync_back.py:216) and the whole baseline plumbing: isolation.py:811, 950-951, 1272, 1320-1323, 1328-1330, the `_baseline` snapshot and kwarg in step_workspace.py:152 and 186, plus `_reset_export_to_host` (isolation.py:1244-1253).
- The conflict raise and its error code: AE-SBX-016 in isolation.py:1310-1330, the guide row agent_error_guide.md:5, the AGENT_VISIBLE_CODES membership and five assertions in test_agent_error_guide.py (44, 130, 135, 155, 168, 176).
- `FINISHED_MARKER`/`FAILED_MARKER` (fanout.py:40-41) and `is_finished_line`/`is_failed_line` (fanout.py:276-281), replaced by the token matcher; the KEEPALIVE_LINE constant in tests/test_055_cli.py:16 stays (the human line still prints).
- The fanout dispatch and help line (cli.py:45, 464-466) and their test pins: TestFanoutDispatch (tests/test_cli.py:396-405), the `"fanout"` entry in TOP_HELP_COMMANDS (tests/test_cli.py:452), and the `("fanout", "fabriek.engine.fanout", "_fanout_parser")` entry in SUBCOMMAND_PARSERS (tests/test_cli.py:460).
- The `len(entries) < 2` branch of `validate_entries` (fanout.py:139-146).
- The `merge_on_conflict` config surface: config.py:692, 710, 725-728, 834-853; fabriek/pipeline.yaml:46-49; the in-file plumbing isolation.py:772, 809, 1274, 1883; tests/test_029_merge_on_conflict.py in full; the template mentions at qa.agent.md:90 and 102 (both copies).
- Docs referencing the removed surfaces: docs/pipeline.md:98 and 260-276, docs/setup.md:192, docs/cli.md:47-66. Historical records (planning-docs/029-era plans, aidlc-docs/construction/unit-5 documents) keep their original text by design.

## Assumptions

- Verified: state-dir derivation (config.py:924-931); commit gating (graph.py:240); fanout dispatch and child argv (cli.py:464-466, fanout.py:195-198, 410-413); entry-count and marker code (fanout.py:138-146, 40-41, 276-281); sync-back conflict rule and raise (sync_back.py:255-261, isolation.py:1310-1330); merge surface (config.py:692-853, fabriek/pipeline.yaml:46-49); test pins as enumerated above; lane boundary location (sync_back.py:291-308); baseline plumbing in step_workspace.py (152, 186); tooling-path commit exclusion (hostboundary.py:34, actions.py:230, graph.py:157, 242); the aidlc loader's defaultable flag and empty fanout_entries (engine/extensions/aidlc.py:123, 143-149).
- Unverified: (1) nothing outside the engine appends `aidlc-docs/audit.md` inside the run workspace during a run; `provider_wire.py` mentions the file only in a docstring (provider_wire.py:8) and the AI-DLC SDK's append path is external tooling. Resolved in the Verification plan. (2) Plan 072's unflushed-pipe delivery defect is user-observed live behavior recorded in 072's Evidence; this plan accepts 072's recorded probe as-is.

## Tests

- test_fanout.py: zero-entry run with a defaultable loader whose `default_source_slug` hook resolves a source yields one entry slugged after it (fake loader or the ai-dlc loader against a fixture aidlc-state.md); zero-entry run with no resolvable source yields one `run` entry; the hook default is None on loaders that do not implement it; one-entry run is valid (replaces 173-181); duplicate slugs still refused; reuse: existing worktree + branch reuses, missing-branch half state is a loud usage error; the in-place guard predicate (cwd branch under `loop/` -> in place, otherwise orchestrate) has a unit test; the child argv's `--plan` argument points into the worktree, not main (Design 9); `--viz-port` is accepted and forwarded to children (Design 1); `match_outcome_line` exact-prefix unit tests replace TestStreamMatchers (361-368); `consume_stream` Popen tests rewritten around machine lines with the early-return regression case (388-430); `_child_env` overrides a preexisting token env value.
- test_cli.py: the fanout dispatch, help entry, and parser entry are gone (396-405, 452, 460); the unified entry runs the orchestrator without the token env and the child path with it.
- test_055_cli.py: with the token env set, the child prints `FABRIEK_FANOUT_OUTCOME:<token>:SUCCESS` on success and `:FAILURE` on failure; without it, nothing new prints; KEEPALIVE_LINE tests stay green.
- test_sync_back.py: new signature tests (no baseline/merge params); deleted-file and added-file classification with no baseline; the whole-tree, symlink, cache, and exclude tests stay green.
- test_step_workspace.py: the three `sync_back` round-trip tests (78, 89, 99) keep running with the baseline dropped.
- test_036_banned_commands_and_lane_boundary.py: `TestSyncBackLaneBoundary` keeps its four tests with the removed kwargs dropped; `test_merged_path_is_checked_too` asserts lane membership of the merged path instead of `report.merged_paths`.
- test_isolation.py: a step that modifies a file syncs it (the exp != real, real == base case) with no baseline involved; the deleted conflict/merge/baseline tests are gone.
- test_agent_error_guide.py: 016 leaves AGENT_VISIBLE_CODES; no guide row references it; the remaining visible-code pairing tests stay green.

## Verification plan

- Gate: `pytest tests/ -m "not docker and not integration" --ignore=tests/smoke` plus the ASCII gate (tests/test_repo_ascii.py and the pre-commit hook; no em dash, no non-ASCII).
- Worktree reuse probe: run a plan twice from main. The operator commits the first run's tooling-path drift in the worktree (the end-of-run step, Design 6); the second run must pass `check_tooling_integrity` on the clean worktree, reuse the same worktree path and branch, print no SKIPPED line, and land run artifacts in the same state dir (the run itself restarts with a fresh brief; resume is manual, Decision 7).
- Single-entry live run: `fabriek fabriek/pipeline.yaml --plan planning-docs/<some-plan>.md` creates exactly one worktree, prints a one-row table, and stamps the plan copy inside the worktree on success; main's working tree stays clean (no stamp in the main checkout).
- In-place guard: run from inside a loop worktree; the engine runs in place and creates no nested worktree.
- Bare-run resolution: `fabriek fabriek/pipeline.yaml` with no doc flag in this repo (defaultable ai-dlc loader) creates one worktree named for the current unit from aidlc-docs/aidlc-state.md, not `run`.
- Unverified (1): during a live unit run, snapshot `aidlc-docs/audit.md` in the worktree before and after the run; if the file changed without a sync-back copy of it, the invariant is violated and the removal must be reconsidered. Confirm the appends land as uncommitted tooling-path drift in the worktree and that the operator-commit step (Design 6) carries them into main on merge. Record the check result in the plan.
- Unverified (2): accepted from 072's recorded probe; the flush behavior is covered by the machine-line tests.

## Out of scope

- Kubernetes/cloud-native execution (plan 068 direction), the ca_bundle TLS-inspection design, and everything in plan 070.
- Automating merge/push of the loop branches; the operator still merges by hand.
- Removing or changing the 036 lane boundary (engine-allowlist.yaml).
- The `run-status`, `report`, and `containers` subcommands.

## Sequencing

Independent unit: no other plan depends on it and it blocks nothing. It follows plan 070 (whose implementation is being reviewed and QA'd in its own worktree on branch `070-seccomp-superset-and-exec-liveness`). Note the chicken-and-egg: this unit is itself implemented and run through the pre-073 mode; the unified mode lands only after this unit's own run completes. Implemented in the fabriek repo under the repo's default user-driven mode (AGENTS.md): TDD red, green, refactor, no code written without the user's go-ahead. No tooling-path deliverables: `src/` and `tests/` are loop-committed paths, not tooling paths, so no human-commit note is needed (planning-docs/README.md).

## Decisions (recorded ready)

1. Every run executes in a dedicated worktree; direct in-checkout runs no longer exist (user verbatim: "Every run should be in a worktree, to avoid this shit in future").
2. Fanout becomes the only mode, allowing one run (user verbatim: "fanout becomes the only mode (obviously allowing one run)"); the `fanout` subcommand is dropped.
3. The loop sees only committed state: worktrees fork from HEAD, so commit-first is the flow (user confirmed).
4. Results land on the worktree branch; main stays clean; the operator merges by hand (user confirmed).
5. `merge_on_conflict` is removed, surface and mechanism (user verbatim: "merge_on_conflict - remove it").
6. Plan 072's token-based outcome protocol is absorbed into the unified runner and 072 is marked implemented here.
7. Worktree naming (`fanout-<slug>`, `loop/fanout/<slug>`) and the deterministic state-dir hash are preserved unchanged so retries keep a stable artifact path; resume is manual (`--resume <thread>` inside the worktree).
8. The 036 lane boundary is kept; only the concurrency machinery is removed.
9. Zero-source bare runs resolve the registry's defaultable loader (the ai-dlc current unit) for the entry slug; `run` is only the fallback when nothing resolves.
10. Tooling-path drift (`aidlc-docs/`, `tools/`) synced into the worktree is committed by the operator in the worktree before merging the branch; the loop never commits tooling paths.
11. Document paths re-root into the worktree: the child reads and stamps the worktree's own plan copy; main is never read or written by a run.

## Review findings (recorded ready)

Round 1, agent 1 (structure and coverage): no Critical. Two Important:
(1) The Tests bullet said to keep "the lane-boundary and cache/exclude suites (1527+)" in test_isolation.py, but test_isolation.py:1527 is TestDeclaredCachesAndSyncExcludes (cache/exclude only); the lane-boundary suite is tests/test_036_banned_commands_and_lane_boundary.py, TestSyncBackLaneBoundary (139-187), whose four tests call the removed surface (baseline= at 145, 158, 184; merge_on_conflict=["src/audit.md"] at 171-173; assert report.merged_paths at 175). Fixed: corrected the test_isolation.py bullet and added a test_036 Modify (tests) bullet naming the four tests and their required updates, plus a matching Tests bullet.
(2) The baseline-plumbing removal missed step_workspace.py: line 152 sets ws._baseline = _snapshot(...) and line 186 passes baseline=getattr(self, "_baseline", None) in StepWorkspace.sync_back (178-188), exercised by tests/test_step_workspace.py (78, 89, 99). Fixed: step_workspace.py added to Files/Modify, Design 5, Dead code, Assumptions, and a Tests bullet for the three test_step_workspace.py tests.
Four Minors: (3) test_029_merge_on_conflict.py has nine tests, not ten. Fixed. (4) cli.py ends at 534, so the child run path is 485-534. Fixed. (5) Loose line ranges corrected throughout: fanout.py create_worktree is 207-221 (the add at 216); sync_back.py conflict branch is 255-261, host-added classification 245-252, merge_append_only spans 56-80; isolation.py merge loop is 1291-1308 and the conflict raise 1310-1330; the lane check lives in sync_back.py:291-308 (isolation.py:1279-1286 is the raise after the fact); test_sync_back.py deletions run to 387 and the merge tests span 218-341. Fixed. (6) The merge_on_conflict parameter (sync_back.py:216) was never named with a line reference in Design 6 or Dead code; the signature test covered it, so it was an enumeration gap. Fixed by naming it in Evidence, Design 6, and Dead code. All naming references verified to resolve.

Round 1, agent 2 (assumptions and blind spots): one Critical, three Important, two Minor.

Critical 1: Design 6 claimed aidlc-docs/audit.md "stays a plain tracked file... branch merges into main are git's job" - contradicted by the code: tooling paths (hostboundary.py:34 TOOLING_DIR_NAMES = ("aidlc-docs", "tools")) are excluded from the loop commit (actions.py:230 tooling_exclude_pathspec, graph.py:157, 242), so the loop's per-run audit appends would sync back into the worktree, never be committed to the branch, and never reach main; the plan deleted the only path (pre-073 direct sync + merge_append_only) by which the loop's audit content reached the tracked repo. Fixed: Design 6 rewritten - the appends land as uncommitted tooling-path drift in the worktree and the operator commits them there before merging the branch (preserving today's division of labor); pipeline.yaml comment block 46-48 added to the removal; docs/pipeline.md landing-step note added; rejected alternative "exclude audit.md from the tooling pathspec" recorded with its reason; Decisions 10 and the Verification probe extended.

Important 2: tests/test_cli.py omitted - TestFanoutDispatch (396-405), TOP_HELP_COMMANDS (452), SUBCOMMAND_PARSERS (460) all reference the removed dispatch. Fixed: added to Files/Modify (tests), Dead code, and Tests.

Important 3: zero-source bare runs are undecided for the defaultable aidlc loader - the child autodetects the current unit (loaders.py:134-139, engine/extensions/aidlc.py:123), so a bare run would name the worktree `run` while building the current unit. Fixed: Design 3 rewritten - the orchestrator resolves the defaultable loader's default source for the entry slug, `run` only when nothing resolves; rejected alternative recorded; Decisions 9, a test pin, and a Verification probe added.

Important 4: the in-place guard (Design 1) had no automated test. Fixed: a guard-predicate unit test added to Tests.

Minor 5: Design 5's lane-boundary sentence read as if the boundary were removed with the raise. This was already resolved by the agent-1 fix pass (the sentence now says the lane boundary stays); confirmed no change needed.

Minor 6: test_sync_back.py:178 is the host-side-drift exclude test (028), not a conflict/merge test; it must be kept with only its baseline= kwarg dropped. Fixed in Files/Modify (tests).

Round 2, agent 1 (structure and coverage): no Critical, one Important: the merge_on_conflict removal surface missed the in-file plumbing (isolation.py:772 DockerBackend parameter, 809 attribute, 1274 _sync_back kwarg, 1883 startup construction). Fixed in Design 6 and Dead code. Two Minors: the qa.agent.md:102 merge_append_only example in both template copies; the Evidence cli.py:485-540 straggler. Fixed.

Round 2, agent 2 (assumptions and blind spots): no Critical, four Important: (1) the same isolation.py:772/809/1274/1883 gap; (2) the conflicts fields' fate undecided (SyncPlan.conflicts sync_back.py:40, SyncBackReport.conflicts 48, plan_sync_back conflict bucket 148/152-153, conflicts= report args 161/305/316/330) - fixed by enumerating their removal in Design 5 and the Dead-code bullet; (3) reuse vs check_tooling_integrity collision - fixed: Design 2 states reuse requires a clean worktree (graph.py:156, hostboundary.py:112-140 refuse dirty tooling paths first; the operator commits the drift as the end-of-run step) and the Verification probe asserts the re-run passes the integrity check; (4) the zero-entry loader seam missing (DocumentLoader Protocol, registry.py:24-46, has no default-source hook) - fixed: Design 3 adds the optional default_source_slug() -> str | None hook (ai-dlc implements via get_current_unit, aidlc.py:98-115), Files/Modify gains registry.py and extensions/aidlc.py, Tests pin it, and the rejected 'special-case ai-dlc' alternative is recorded. Two Minors: qa.agent.md:102 (same as agent 1); CHANGELOG.md one-liner missing from Files/Modify. Fixed.

Round 3, agent 1 (structure and coverage): no Critical, one Important: the conflicts-field removal has un-enumerated consequences in the plan's explicit keep-list - the kept tests assert report.conflicts == () at test_sync_back.py:47, 89, 105, 127, 159, 173, 188 and a.conflicts == () at 215 (whose input changes dict at 207 also carries a "conflict" kind that plan_sync_back no longer buckets), and test_step_workspace.py:84, 109; the claim that the host-side-drift test (178) "only drops its baseline= kwarg" is contradicted by line 188. Two Minors: the audit-record cite should be isolation.py:1331-1337 (the merged_paths/host_added_paths keys at 1335/1336), not 1335-1342; the kept test_isolation.py tests at 1214 and 1288 assign the removed backend._baseline and need dropping from the keep-enumeration. Fixed at the user's direction after hand-over: the Files/Modify (tests) bullets now enumerate the `.conflicts` assertion drops (test_sync_back.py:47, 89, 105, 127, 159, 173, 188, 215 with the changes-dict kind at 207; test_step_workspace.py:84, 109); the host-side-drift bullet names line 188; the audit-record cite is isolation.py:1331-1337; the test_isolation.py bullet drops the dead `_baseline` assignments at 1214 and 1288.

Round 3, agent 2 (assumptions and blind spots): one Critical: the resume claim contradicts the code - graph.py:212-213 derives thread_id from --resume or a fresh uuid4, only the --resume branch loads checkpoints (216-223), and the fanout parser has no --resume flag (fanout.py:509-534) while _shared_flags (537-545) forwards only --max-attempts/--env/--no-viz, so a deterministic state dir pins the checkpoint DB path but does NOT trigger resume; a re-run of a reused worktree restarts (fresh brief, cleared artifacts). Design 2's "a re-run resumes its checkpoint graph" claim is false as stated. One Important: the --plan document source is read from and stamped into the MAIN checkout - loaders.py:97 emits invocation=("--plan", str(path.resolve())) as an absolute host path, fanout re-roots only the pipeline (fanout.py:178, 196), so the child reads the plan from main's working tree and mark_plan_completed (cli.py:522, loaders.py:33-59) writes the COMPLETED stamp into main, violating Decision 3 (commit-first) on the read side and Decision 4 (main stays clean) on the write side. One Minor: the unified orchestrator's flag surface drops --viz-port (cli.py:125-128; the fanout parser has none) and changes --dry-run semantics (fanout.py:524 renders the fanout plan vs cli.py:507-509 single-run validation). Fixed at the user's direction after hand-over: (a) the resume claim is dropped - Design 2 and Evidence now state that reuse keeps a stable artifact path while resume requires an explicit --resume (graph.py:212-223), documented as a manual in-worktree step via the in-place guard; (b) Design 9 re-roots the --plan document path into the worktree so the child reads and stamps the worktree's own plan copy and main is never read or written; (c) --viz-port is forwarded to children and --dry-run renders the orchestration plan; recorded in Design 1, Files/Modify, Tests, the Verification probes, and docs/cli.md.

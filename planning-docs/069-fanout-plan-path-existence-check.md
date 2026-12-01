# Plan 069: Fanout plan path existence check

> **Status: COMPLETED**

**Goal:** Fanout validates that every `--plan` path exists before planning
anything, using the same check and message the single-run path uses, so a
typoed path (for example one with a stray trailing dot) fails fast at exit 2
before any worktree or branch exists.

**Size:** Small. One existence check in one method, three new tests, one
existing test fixture adjusted. No new modules, no interface changes.

**Tech stack:** Python CLI engine layer: `src/fabriek/engine/loaders.py`
(`PlanDocumentLoader.fanout_entries`), `src/fabriek/engine/fanout.py`
(`FanoutUsageError` reused; call order), `tests/test_fanout.py`.

## Evidence

- Incident (2026-11-30): a fanout invocation carried one `--plan` value with
  a stray trailing dot (`planning-docs/backend/011-per-site-asset-isolation.md.`).
  Fabriek created the worktree and branch anyway, named
  `fanout-011-per-site-asset-isolation.md` (the stray dot itself does not
  survive into the slug: on newer pathlib the trailing dot is the file's
  suffix (`.suffix == '.'`) so `.stem` drops it, and on older pathlib the
  dot survives into `.stem` where `default_slug` strips trailing dots at
  `fanout.py:95`; either way the `.md` stem is what persists), spawned the
  child, and the child died instantly with
  `Plan doc not found: .../011-per-site-asset-isolation.md.`. The sibling
  entry ran normally; the operator had to remove the stray worktree and
  branch by hand.
- The single-run path validates: `resolve_plan_docs` checks `path.is_file()`
  and raises `FileNotFoundError` with `Plan doc not found: {path}`
  (`src/fabriek/engine/loaders.py:16-18`).
- `PlanDocumentLoader.fanout_entries` builds one entry per `--plan` value
  with no existence check (`src/fabriek/engine/loaders.py:77-94`).
- The fanout flow runs entry collection before any git mutation:
  `collect_fanout_entries` (called at `src/fabriek/engine/fanout.py:495`)
  invokes `fanout_entries` (`fanout.py:132`);
  `validate_entries`, `resolve_repo_root`, and
  `plan_fanout` are read-only; worktrees are created only inside `_execute`
  (`fanout.py:386-404`, `create_worktree` call at 390). A check inside
  `fanout_entries` therefore fires before any worktree exists.
- `run_fanout` maps `FanoutUsageError` to `fabriek fanout: <msg>` on stderr
  and exit code 2 (`fanout.py:460-466`); any other exception produces a raw
  traceback.
- `fanout_entries` already lazily imports `FanoutEntry` and `default_slug`
  from `.fanout` (`loaders.py:80`); `FanoutUsageError` is defined at
  `fanout.py:49`, and `fanout.py` imports only `.registry` at module level
  (`fanout.py:32`), so adding `FanoutUsageError` to that import cannot
  create a cycle.
- Test impact: `tests/test_fanout.py:148-155`
  (`test_mixed_loaders_are_registry_ordered`) parses `--plan a.md` without
  such a file existing; the new check makes that test raise, so it must be
  updated to pass a real file.
- Single-run missing-plan coverage already exists at
  `tests/test_loaders.py:50`.

## Files

**Create:** none.

**Modify:**

- `src/fabriek/engine/loaders.py` - `PlanDocumentLoader.fanout_entries`
  (lines 77-94): per-value existence check before each entry is built;
  extend the lazy import to include `FanoutUsageError`; update the docstring
  to state the plan-time existence guarantee.
- `tests/test_fanout.py` - three new tests (in `TestPlanLoaderFanout` and
  `TestRunFanoutUsage`) and the fixture fix in
  `test_mixed_loaders_are_registry_ordered`.

**Delete:** none.

**Read (context only):**

- `src/fabriek/engine/fanout.py` - `FanoutUsageError`, the `_run_fanout`
  call order, the exit-2 mapping.
- `src/fabriek/engine/registry.py` - `DocumentLoader` protocol and registry
  ordering (the plan loader runs before the aidlc loader).
- `tests/test_loaders.py` - the existing single-run missing-plan test, to
  mirror its message shape.

## Design

### 1. Check location and timing

The existence check lives in `PlanDocumentLoader.fanout_entries`, one check
per `--plan` value, before each entry is built. Because entry collection
runs before `validate_entries`, `resolve_repo_root`, `plan_fanout`, and
`_execute` (`fanout.py:495` vs `fanout.py:386-404`), the check fails fast at
planning time: no git command has run, no worktree or branch exists.

Rejected alternatives:

- A generic check in `collect_fanout_entries` or `validate_entries`: those
  functions are loader-agnostic and know only slugs and invocations. A path
  check on `invocation[1]` would mis-validate the aidlc loader, whose
  invocation is a unit slug resolved inside the child's worktree, not a host
  path. It would also bake plan-loader semantics into the fanout core.
- A check in `_run_fanout` before collection: spreads loader knowledge into
  the CLI flow and leaves custom loaders with host-path flags uncovered.
  Each loader validates its own values; that is what `fanout_entries` is for.

### 2. Error type and message

Raise `FanoutUsageError` so `run_fanout` prints
`fabriek fanout: Plan doc not found: <path>` on stderr and exits 2,
consistent with every other fanout usage error (missing pipeline, non-repo
cwd, duplicate slug, single entry). The message text is identical to the
single-run path (`loaders.py:18`) so both surfaces speak the same line, and
the path is shown as typed (unresolved), matching the single-run path and
making the typo, such as a trailing dot, visible.

Rejected: letting `FileNotFoundError` propagate out of `fanout_entries`,
which produces a raw traceback and exit 1, inconsistent with the command's
usage-error contract.

### 3. Predicate and resolution semantics

The predicate is `path.is_file()`, exactly the single-run predicate
(`loaders.py:17`): missing files and directories both fail, real files pass.
Relative paths resolve against the invocation cwd, the same cwd the
single-run path uses, and the child invocation already carries
`str(path.resolve())` (`loaders.py:92`), so the file that is checked is the
file the child reads.

### 4. Failure ordering

The first bad value fails the whole fanout; no partial entry list survives.
Consequence, recorded as a decision: a single `--plan` with a bad path
reports the path error rather than the two-entry error, because collection
runs before `validate_entries` (`fanout.py:495-496`). Both are exit 2, and
the path error is the more specific diagnosis.

### 5. aidlc loader untouched

`AidlcDocumentLoader.fanout_entries` (`src/fabriek/engine/extensions/aidlc.py:143`)
takes unit slugs that resolve against `aidlc-docs` inside the child's
worktree, which does not exist at planning time, so no host-side existence
check is possible there. A wrong slug already fails loudly inside the child
at resolve time. No change.

## Assumptions

- Verified: `fanout_entries` runs before any worktree creation - checked
  against `fanout.py:495` (collection) and `fanout.py:386-404` (creation
  inside `_execute`).
- Verified: `FanoutUsageError` is the established loud-usage-error seam for
  this command; every other fanout usage failure already exits 2 through it
  (`fanout.py:460-466`). The `coding-standards-ddd.yaml` error_handling
  rules target domain and business conditions; CLI usage validation follows
  the command's existing exception-based seam, and the fail-fast ALWAYS
  rule (misconfiguration raises immediately and exits, never degrades
  silently) supports the loud failure.
- Verified: adding `FanoutUsageError` to the lazy import cannot create a
  cycle - `fanout.py` imports only `.registry` at module level
  (`fanout.py:32`).
- Unverified: none.

## Tests

All in `tests/test_fanout.py`, TDD red-green-refactor.

- `TestPlanLoaderFanout.test_fanout_entries_missing_plan_is_usage_error`:
  one real file plus a missing path in trailing-dot form
  (`tmp_path / "plan.md."`, mirroring the incident shape). Asserts
  `FanoutUsageError` matching `Plan doc not found` and that the typed path
  string appears in the message. RED before the fix: `fanout_entries`
  currently returns entries without raising.
- `TestRunFanoutUsage.test_missing_plan_exits_2_before_any_worktree`: in the
  `repo` fixture, run
  `run_fanout(["fabriek/pipeline.yaml", "--plan", "plan-a.md.",
  "--plan", "plan-b.md.", "--no-viz"])`. Both paths are
  missing (the fixture writes `plan-a.md` and `plan-b.md` without the
  trailing dot, `tests/test_fanout.py:59-60`), so in the RED state both
  children die instantly at plan resolution instead of running the
  pipeline, and `--no-viz` stops the parent from blocking at
  `_wait_for_interrupt` (`fanout.py:451-455`).
  Asserts exit code 2, stderr contains `Plan doc not found`,
  `git branch --list 'loop/fanout/*'` is empty, and no `../fanout-*`
  worktree directory exists. RED before the fix: exit code 1 with
  worktrees and branches created (the incident's observable harm).
- `TestRunFanoutUsage.test_single_missing_plan_exits_2`: in the `repo`
  fixture, run `run_fanout(["fabriek/pipeline.yaml", "--plan",
  "plan-z.md."])`. Asserts exit code 2 and that stderr contains
  `Plan doc not found` rather than the two-entry message. Proves Decision
  5's ordering: the path error fires before `validate_entries`, with no
  worktree or child involved.
- Update `TestCollectEntries.test_mixed_loaders_are_registry_ordered`
  (`tests/test_fanout.py:148-155`): write a real `a.md` (in `tmp_path` or
  the `repo` fixture) and pass that path, so the now-validating plan loader
  still contributes its entry.

Existing tests unaffected: `TestPlanLoaderFanout.test_fanout_entries_build_invocations`
and `tests/test_loaders.py:83-96` already build entries from real files.

## Verification plan

- `pytest tests/test_fanout.py tests/test_loaders.py` green.
- Full suite gate: `pytest tests/ -m "not docker and not integration"
  --ignore=tests/smoke`.
- Manual probe mirroring the incident: in a scratch git repo with a tracked
  pipeline, run fanout with one real and one missing plan in trailing-dot
  form. Expect exit 2, the `Plan doc not found` line, no `loop/fanout/*`
  branch, and no `fanout-*` worktree directory. This proves the incident can
  no longer create the stray worktree and branch.
- ASCII gate: no em dash in changed files (`tests/test_repo_ascii.py` and
  the pre-commit hook).

## Out of scope

- The aidlc loader's `fanout_entries`: unit slugs resolve inside the
  child's worktree; no host-side check at planning time (Design 5).
- Single-entry fanout refusal: unchanged (existing exit 2 pointing at the
  single-run path; a lone plan runs as a plain single-plan run).
- Operator-side cleanup of the incident's stray worktree and branch, and
  re-running the affected plan in the consumer repo: manual git work, not a
  fabriek code change.
- Directory paths passed as `--plan`: still rejected by `is_file`,
  identical to the single-run path.
- Pipeline-file validation: unchanged (`fanout.py:477-480` and
  `fanout.py:183-188`).

## Sequencing

- Independent unit; no other plan depends on it and it blocks nothing.
- Implemented in the fabriek repo itself under the repo's default
  user-driven mode (AGENTS.md): TDD red, green, refactor, no code written
  without the user's go-ahead. No tooling-path deliverables: `src/` and
  `tests/` are loop-committed paths, not tooling paths, so no human-commit
  note is needed (planning-docs/README.md).
- After this lands, the operator can re-run the affected plan in the
  consumer repo with the corrected path.

## Decisions (recorded ready)

1. The existence check lives in `PlanDocumentLoader.fanout_entries`, one
   check per `--plan` value, before each entry is built.
2. Error type is `FanoutUsageError`: clean stderr line, exit 2, consistent
   with every other fanout usage error.
3. Message text is identical to the single-run path:
   `Plan doc not found: {path}`, with the path shown as typed so the typo
   is visible.
4. Predicate is `path.is_file()`, the single-run predicate: missing files
   and directories both fail.
5. The first bad value fails the whole fanout; a single `--plan` with a bad
   path reports the path error rather than the two-entry error (both are
   exit 2).
6. The aidlc loader is untouched.

## Review findings (recorded ready)

Round 1, agent 1 (structure and coverage): no Critical, no Important.
One Minor: Decision 5's single-bad-path consequence (path error reported
before the two-entry error) had no committed test. Fixed: added
`TestRunFanoutUsage.test_single_missing_plan_exits_2` to the Tests section,
asserting exit 2 with `Plan doc not found` and no worktree or child. All
naming references verified to resolve: loaders.py:16-18, 77-94, 80, 92;
fanout.py:32, 49, 183-188, 386-404, 390, 460-466, 477-480, 495-496;
aidlc.py:143; test_fanout.py:109, 148-155; test_loaders.py:50, 83-96.
The import-cycle claim verified (fanout.py never imports loaders).

Round 1, agent 2 (assumptions and blind spots): no Critical. One
Important: the RED-test premise "spawns two fast-failing children" was
wrong for the e2e test as written (it passed one valid plan, which in the
RED state would run a full pipeline against an unset `TEST_LLM_KEY`). Fixed:
the e2e test now uses two missing trailing-dot paths, so both children die
instantly at plan resolution and no real pipeline runs in the RED state.
One Minor: the Evidence narrative claimed the stray dot "baked into" the
slug; the dot is dropped (empty suffix on newer pathlib, stripped by
`default_slug` at `fanout.py:95`) and the `.md` stem is what persists.
Fixed: Evidence now states this precisely. All cited line numbers and
behavioral claims verified against the code.

Round 2, agent 1 (structure and coverage): no Critical, no Important.
One Minor: the round-1 test addition was not propagated to the Size and
Files summaries, which still said "two new tests". Fixed: both now say
three new tests. All naming references re-verified against the tree.

Round 2, agent 2 (assumptions and blind spots): no Critical, no
Important. Three Minors, all fixed: (a) the Evidence mechanism wording
corrected to the version-dependent pathlib behavior (newer pathlib drops
the trailing dot as the suffix in `.stem`; older pathlib keeps it and
`default_slug` strips it at `fanout.py:95`); (b) the e2e argv literal now
includes `--no-viz`; (c) the collection citation now names the internal
invocation site (`fanout.py:132`) alongside the call site (`fanout.py:495`).
The round-1 Important fix (two missing trailing-dot paths, verified against
the fixture at `tests/test_fanout.py:59-60` and the parent block at
`fanout.py:451-455`) confirmed consistent with the code.

Loop stopped after round 2: no Critical or Important findings.

# Copilot review hardening - Plan

> **Status: COMPLETED**

**Goal:** Resolve all 15 open Copilot review threads on PR #4 without changing the cross-repo fanout model: harden worktree naming and child startup, make fanout shutdown reliable, stop the Analytics pages from fighting their own polling, and make live run reads WAL-aware.

**Size:** Large. The findings span three independent runtime surfaces (engine process lifecycle, browser polling and rendering, SQLite read semantics) and each needs a failing test before the fix.

**Tech stack:** Python engine (`src/fabriek/engine/`), Python reporting and viz view (`src/fabriek/reporting/`, `src/fabriek/viz/`), browser assets (`src/fabriek/viz/assets/`), generated page module (`src/fabriek/viz/page.py`), shell demo (`qa-e2e.sh`), pytest and the existing node vm JS tests.

## Evidence

PR #4 is open at https://github.com/lukedawilson/fabriek/pull/4 on branch `loop/fanout/077-cross-repo-fanout`. A GraphQL review-thread query found 15 unresolved Copilot threads. All 15 need fixing; none is already fixed and none is rejected. Thread ids and locations:

1. `PRRT_kwDOTuGUNs6_VM8D` `src/fabriek/engine/fanout.py:896` - `--worktree-prefix` is unvalidated; a value such as `foo/../../other` escapes `--worktree-root` through `worktree_name()`.
2. `PRRT_kwDOTuGUNs6_VM81` `src/fabriek/engine/repo_fanout.py:434` - `python -m fabriek` with cwd set to a target repo puts that repo on `sys.path`, so a repo-local `yaml.py` or package can execute on the host before boundary checks. The same pattern exists in `src/fabriek/engine/fanout.py:252`.
3. `PRRT_kwDOTuGUNs6_VM9b` `qa-e2e.sh:97` - a relative `--workdir` or `QA_E2E_WORKDIR` stays relative; after `cd "$WORK"`, `$WORK/fanout.yaml` doubles the relative path and cleanup points at the wrong directory.
4. `PRRT_kwDOTuGUNs6_VM96` `src/fabriek/engine/fanout.py:285` - `_worktree_branch_map()` returns `{}` when `git worktree list` fails, silently skipping the branch-conflict preflight.
5. `PRRT_kwDOTuGUNs6_VM-c` `src/fabriek/engine/fanout.py:402` - `create_worktree()` can raise `FanoutUsageError`, but `_execute()` catches only `OSError`, so one foreign target aborts every entry.
6. `PRRT_kwDOTuGUNs6_VM_J` `src/fabriek/engine/fanout.py:681` - the SIGTERM handler is installed only after every child is spawned; a signal during spawning leaves already-started children running.
7. `PRRT_kwDOTuGUNs6_VM_x` `src/fabriek/engine/repo_fanout.py:564` - parent and repo orchestrator both use a 10 second shutdown budget; the repo starts later and the parent can kill the repo before its descendants finish cleanup.
8. `PRRT_kwDOTuGUNs6_VNAk` `src/fabriek/viz/assets/runs.js` - `loadList()` has no request sequence guard; an older response can overwrite a newer filter result. The thread asks for a sequence guard, ignored superseded errors, and coalescing of identical in-flight polls. It is marked outdated but still describes current code.
9. `PRRT_kwDOTuGUNs6_VNBU` `src/fabriek/viz/assets/runs.js:1114` and `src/fabriek/viz/assets/stats.js:183-208` - every poll replaces the Runs rows, the Stats table rows, and metric controls; keyboard focus on a row, a Stats view link, or a control is lost.
10. `PRRT_kwDOTuGUNs6_VNCF` `src/fabriek/viz/assets/runs.js:1114` - metric `<details>` expanders are rebuilt closed on each poll; an open expander closes and its details disappear.
11. `PRRT_kwDOTuGUNs6_VNCl` `src/fabriek/viz/assets/runs.js:1115` - the poll calls `load()`, which re-applies URL filters to the form and reloads the detail charts and threads; it erases Search edits and rebuilds the detail view every 5 seconds.
12. `PRRT_kwDOTuGUNs6_VNDV` `src/fabriek/viz/assets/stats.js:297` - when a request consistently takes longer than 5 seconds, each poll supersedes the previous request and discards its response; the page never renders.
13. `PRRT_kwDOTuGUNs6_VNDz` `src/fabriek/viz/assets/stats.js:329` - switching from Custom to a 7/30/90 day preset leaves the old custom dates in From and To.
14. `PRRT_kwDOTuGUNs6_VNEL` `src/fabriek/viz/assets/stats.js:360` - Reset clears the dates but leaves whichever window radio was selected unchanged. With Custom selected, cleared dates mean all time; with a 7 or 90 day preset selected, the preset stays active while its dates are blank.
15. `PRRT_kwDOTuGUNs6_VNEu` `src/fabriek/viz/runs_view.py:201` - `read_dir()` opens SQLite with `mode=ro&immutable=1`; `immutable=1` ignores committed WAL updates, so live Runs and Stats can miss records or show stale status. The offline markdown path must keep the current immutable read so `tests/test_unit12_reporting.py:77-85` continues to prove it creates no `-wal` or `-shm` sidecars.

Current code facts supporting the fixes:

- `src/fabriek/engine/fanout.py:129` `worktree_name(slug, prefix)` joins `fanout-`, the prefix, `@`, and the slug with no validation. `--worktree-prefix` is registered at `:894`.
- `src/fabriek/engine/fanout.py:252` child argv is `(sys.executable, "-m", "fabriek", str(child_pipeline), *child_invocation, *shared_flags)`.
- `src/fabriek/engine/repo_fanout.py:430` `build_child_argv` is `[sys.executable, "-m", "fabriek", repo.pipeline, ...]`.
- `src/fabriek/engine/fanout.py:281` `_worktree_branch_map` runs `git worktree list --porcelain` and returns `{}` on a non-zero return. `branch_checkout_path` at `:296` and `worktree_conflict` at `:301` consume it.
- `src/fabriek/engine/fanout.py:390` `create_worktree` already raises `FanoutUsageError` for an existing directory without the branch and for a directory that is not this repository's registered checkout. A branch registered in another worktree is returned as a descriptive string by `worktree_conflict` at `:301` and is handled as `SKIPPED` by the existing `:665-669` path. It also returns strings for mkdir and git errors.
- `src/fabriek/engine/fanout.py:644` `_execute` catches only `OSError` around `create_worktree` at `:659`. It creates all worktrees, then spawns children, then installs the SIGTERM handler at `:698`.
- `src/fabriek/engine/fanout.py:606` `_make_sigterm_handler(states)` captures a static sequence; it terminates and then kills with `_SIGTERM_GRACE_SECONDS` at `:69` (10.0 seconds).
- `src/fabriek/engine/fanout.py:738` restores the previous SIGTERM handler in `finally`.
- `src/fabriek/engine/repo_fanout.py:52` `SIGTERM_GRACE_SECONDS = 10.0`; `_terminate` at `:557`; `_make_sigterm_handler` at `:576`; `execute_repos` installs its handler at `:602`; `_run_repo_fanout` installs the parent handler at `:881` and cleans up at `:912-915`.
- `qa-e2e.sh:77-83` assigns `WORK` from `--workdir` or `QA_E2E_WORKDIR` without resolving it; `cd "$WORK"` is at `:215`; the manifest path is `$WORK/fanout.yaml`.
- `src/fabriek/reporting/sources.py:346` `read_dir()` opens `file:{db_path}?mode=ro&immutable=1` at `:356` with `sqlite3.connect(uri, uri=True)` at `:358`.
- `src/fabriek/viz/assets/runs.js`: `renderCurrent()` at `:1021`, `load()` at `:1029`, `loadList()` at `:754`, `renderList()` at `:710`, `renderAggregate()` at `:500`, `renderCharts()` at `:985`, `renderDetail()` at `:992`, `loadDetail()` at `:1008`, `expanderHTML` at `:446`, `populateExpander` at `:459`, `wireExpanders` at `:468`. `expanderHTML` builds `<details class="metric-expander" id="details-<scope>">`; there is no `data-metric` on the details element. `data-metric` is only on metric cards and stats. The poll is `setInterval` at `:1112` with the `load()` call at `:1113`, and it also runs on `visibilitychange` at `:1109`. The submit handler at `:1055` calls only `preventDefault`; filters apply on change events.
- `src/fabriek/viz/assets/stats.js`: `windowPreset` at `:72`, `windowRange` at `:84`, `setWindowFromParams` at `:100`, `filtersFromInputs` at `:113`, `repoOptions` at `:126`, `renderTable()` at `:183`, `load` at `:285`, `init` at `:316`, poll at `:383`. `loadSequence` already exists but every poll bumps it. The submit handler also only calls `preventDefault`. There is no Search field on the Stats page.
- `src/fabriek/viz/runs_view.py` calls `read_dir()` at `:182` (`_read_record_dirs`) and `:327` (`detail_payload`). `src/fabriek/engine/cli.py:355` calls `read_dir()` for the offline markdown report.
- `tests/test_unit12_reporting.py:77-85` `test_read_dir_is_read_only_and_never_needs_wal` asserts the fixture directory has the same directory-entry names before and after the read, that no `-wal` or `-shm` files appear, and that two threads are read. `tests/fixtures/unit12/regen_fixture.py:260` opens the fixture with `immutable=1` for offline fixture generation.
- `tests/test_runs_js_filters.py:138-141` `test_submit_does_not_reload` asserts form submission creates no second fetch. `tests/test_fanout.py:336-337` and `tests/test_repo_fanout.py:284-285` contain exact argv assertions that must gain `-P`.
- `src/fabriek/engine/fanout.py:557-566` `_ChildState` has no status field. The existing skipped path stores a `FanoutStatus` record in the `skipped` dict at `:665-669`.
- `python -P` is available in this environment: Python 3.12.13, and `sys.path[0]` after `-P` is the stdlib zip, not the current directory.

## Files

**Create:** none.

**Modify:**
- `src/fabriek/engine/fanout.py` (validate `--worktree-prefix`; add `-P` to child argv; make `_worktree_branch_map` fail loud; catch `FanoutUsageError` per entry; install a live SIGTERM handler before spawning; keep the handler live through keep-alive).
- `src/fabriek/engine/repo_fanout.py` (add `-P` to repo child argv; introduce a longer parent termination grace; pass a live child collection to the SIGTERM handler).
- `qa-e2e.sh` (resolve `WORK` to an absolute path after selection).
- `src/fabriek/reporting/sources.py` (add a `live` read mode that is WAL-aware; keep the default immutable read; update the module docstring).
- `src/fabriek/viz/runs_view.py` (pass `live=True` from the list and detail read paths used by the viz server).
- `src/fabriek/viz/assets/runs.js` (list request sequence guard; coalesce identical in-flight list polls; preserve focus in the Runs table, aggregate controls, and repo Stats view links; preserve open metric expanders; make polling list-only and non-destructive to filters and detail).
- `src/fabriek/viz/assets/stats.js` (coalesce same-filter requests while unsettled; preserve focus on Stats view links; populate preset dates; restore the default window on reset).
- `src/fabriek/viz/page.py` (regenerated by `python tools/build_viz_page.py`; never hand-edited).
- `tests/test_fanout.py` (prefix validation; `-P` in child argv; hostile-module subprocess; branch-map failure; per-entry usage skip; live SIGTERM handler; update exact argv assertions).
- `tests/test_repo_fanout.py` (`-P` in repo child argv; hostile-module subprocess; parent grace; shutdown cleanup; update exact argv assertions).
- `tests/test_qa_e2e.py` (relative `--workdir` and relative `QA_E2E_WORKDIR` resolve to an absolute workspace).
- `tests/test_unit12_reporting.py` (live WAL-aware read; offline immutable read still creates no sidecars).
- `tests/test_runs_js_filters.py` (request sequencing and coalescing, focus, expander state, poll path, submit behavior unchanged).
- `tests/test_stats_js.py` (slow request coalescing, Stats focus, preset dates, reset radio).

**Delete:** none.

**Read (context only):**
- `src/fabriek/engine/cli.py` (`_load_env_file` and `_runs_in_place` behavior is unchanged by this plan; only `report --markdown` takes the direct offline immutable read at `:355`, while the `report` server uses `runs_view` and therefore the live read).
- `src/fabriek/viz/assets/runs.html` and `src/fabriek/viz/assets/stats.html` (existing DOM ids and markup reused by the JS fixes).
- `tools/build_viz_page.py` (regeneration and `--check` contract).
- `tests/test_build_viz_page.py` (existing `--check` drift test; no test change is expected).
- `tests/fixtures/unit12/regen_fixture.py` (real checkpoint DB shape for the WAL test; its `immutable=1` read is offline fixture generation and stays).

## Design

### 1. Validate the worktree prefix at the boundary (thread 1)

Add `validate_worktree_prefix(prefix: str) -> str` in `fanout.py`. It accepts only a non-empty value that `default_slug()` returns unchanged, and rejects any value containing `/`, `\\`, `..`, NUL, a leading `-`, a trailing `.` or `-`, or an absolute path. `worktree_name()` calls the validator defensively when the prefix is non-empty; a `None` or empty prefix keeps the existing single-repo `fanout-<slug>` name. `_fanout_parser` validates the `--worktree-prefix` value during argument parsing, producing a `FanoutUsageError` before any worktree is created.

Rejected alternative: normalising the prefix silently through `default_slug`. The prefix is operator input; silently changing `foo/../bar` to `foo-.-bar` hides a path escape attempt. Loud rejection is the repo's error-handling rule.

### 2. Start children without the target repo on sys.path (thread 2)

Add `-P` to both child launch paths:

```python
(sys.executable, "-P", "-m", "fabriek", ...)
```

`-P` stops Python from prepending the working directory to `sys.path`. The child still needs the fabriek package, which is provided by the installed environment or `PYTHONPATH`, not by the target repo. Add one test per argv builder asserting `-P` appears immediately after `sys.executable`. Add a subprocess test that creates a temporary cwd containing a hostile `yaml.py` that writes a marker, runs the same `sys.executable -P -m fabriek --help` shape with that cwd, and asserts the marker was not written. Run a companion `sys.executable -P -c "import yaml, pathlib; pathlib.Path(<probe>).write_text(yaml.__file__)"` with the same cwd and assert the reported `yaml` path is the environment copy, not the cwd file; `--help` itself does not expose the module path. The subprocess test must not run a real pipeline.

Rejected alternative: `-I` (isolated mode). It also disables `PYTHONPATH`, which the demo and test harness rely on to select the branch's source tree. `-P` closes the cwd injection without changing the environment contract.

### 3. Resolve the qa-e2e workspace before use (thread 3)

In `qa-e2e.sh`, after `WORK` is selected from `--workdir`, `QA_E2E_WORKDIR`, or the default, create it if absent and resolve it:

```sh
mkdir -p "$WORK"
WORK="$(cd "$WORK" && pwd)"
```

Do this before the non-empty check and before `cd "$WORK"`. Print the resolved path. The trap continues to remove the resolved path. Add a test that runs `--dry-run` with a path relative to the current directory pointing into `tmp_path`, and asserts the workspace and manifest exist at the absolute path and nothing is created in the repo checkout.

Rejected alternative: keeping `WORK` relative and using `cd "$ROOT"` before every access. The script changes directory to the workspace for the fanout invocation; one absolute path is simpler and removes the double-relative failure mode.

### 4. Fail loud when git cannot list worktrees (thread 4)

Change `_worktree_branch_map` to raise `FanoutUsageError` carrying the git stderr when `git worktree list --porcelain` exits non-zero. The preflight must not treat an unreadable worktree list as "no conflicts". Add a test with a temporary repository and a fake `git` executable on `PATH` that fails `worktree list`; assert the error names the failed command and includes stderr. Do not mock `subprocess`; the repo mock policy forbids it for local utilities.

Rejected alternative: returning an empty map and continuing. That is the silent fallback the repo forbids.

### 5. A worktree usage error skips one entry, not the run (thread 5)

In `_execute`, catch `(OSError, FanoutUsageError)` around `create_worktree`. On either error, store a `FanoutStatus` record with outcome `SKIPPED` in the existing `skipped` dict, record the error message, and continue creating the remaining worktrees. `_ChildState` has no status field; do not add one. The final table already renders `SKIPPED`; the aggregate exit code already treats it as a failure. Add a test with two entries where the first target is a foreign directory and the second is clean; assert the first is `SKIPPED`, the second spawns and passes. During execution, a global `git worktree list` failure is treated the same way: every entry receives a `FanoutStatus` with `SKIPPED` and the same git error, no child spawns, and the run exits failure. That is the loud, reviewable outcome; do not add a separate abort path. Dry-run keeps its existing single usage-error path through `check_plan_conflicts`. Add `test_execute_skips_all_entries_when_git_worktree_list_fails` and assert no child process starts.

Rejected alternative: abort the whole plan on the first usage error. The existing design creates every worktree before spawning any child so that one bad entry does not strand already-running entries; aborting all entries defeats that property.

### 6. Install the SIGTERM handler before the first spawn (thread 6)

Build the `states` dict before the spawn loop. Install `_make_sigterm_handler(states)` before the loop. Change `_make_sigterm_handler` to accept a live mutable collection (or a callable returning the current states) rather than a static sequence, so a child spawned after the handler is installed is included in the signal path. Restore the previous handler in the existing `finally`. Add a test that installs the handler, appends a fake state, invokes the handler, and asserts that appended child is terminated. Add a subprocess test that sends SIGTERM during spawn and asserts no child survives.

Rejected alternative: install the handler after the spawn loop and accept the small race. The review finding is exactly that race; a signal during a slow spawn is possible.

### 7. Give the parent a longer shutdown budget than the repo child (thread 7)

Add `PARENT_SIGTERM_GRACE_SECONDS = 30.0` in `repo_fanout.py`. Use it in every parent path that terminates repo orchestrators: the `_run_repo_fanout` `finally`, the `execute_repos` `KeyboardInterrupt` branch, and the `execute_repos` `except BaseException` branch. The `KeyboardInterrupt` branch must set `interrupted=True`, terminate with the parent grace, join the pump threads with the parent grace rather than the entry grace, and return normally with the existing `interrupted` flag; do not re-raise it. That preserves `progress.finish`, the final table and summary, and the existing exit code, and keeps the uncaught-traceback path out of `cli.main`. The `except BaseException` branch covers SIGTERM and other failures; it terminates with the parent grace and re-raises the original exception. The SIGTERM handler is the first path to run on SIGTERM, so `execute_repos` must install `_make_sigterm_handler(procs, grace=PARENT_SIGTERM_GRACE_SECONDS)` and `_run_repo_fanout` must install the same grace on its handler; leaving either at the 10 second default defeats this design. Keep the entry-child `_SIGTERM_GRACE_SECONDS = 10.0` in `fanout.py`; the parent now waits longer than a repo orchestrator's own budget, so the orchestrator can finish terminating its children before the parent kills it. Give `_terminate(procs, *, grace=SIGTERM_GRACE_SECONDS)` an optional keyword so existing direct test calls remain valid, and pass `grace=PARENT_SIGTERM_GRACE_SECONDS` from the parent paths. `_make_sigterm_handler` gains the same optional grace argument. Add tests asserting the parent handler and parent cleanup paths use 30 seconds and the entry path uses 10, a KeyboardInterrupt test that proves the longer grace is used on the ctrl+c path and that the run still reaches `progress.finish` plus the table/summary, and a subprocess test that SIGTERMs the parent while a repo child that takes longer than 10 seconds is shutting down and asserts the grandchild is gone.

Rejected alternative: raise the repo orchestrator budget to 30 seconds too. That lengthens every nested shutdown and still leaves no ordering guarantee. The parent must outwait its child, not match it.

### 8. Sequence `runs.js` list requests (thread 8)

Add `listSequence`, `listInFlight`, and `listInFlightSignature` to the `runs.js` state. `loadList()` computes a signature from the query parameters. If an identical signature is already in flight, return the existing promise instead of starting another request or bumping the sequence. If the signature changed, or no request is in flight, increment `listSequence`, start a new request, and let an older response be ignored. Both the success and error paths check the sequence before rendering or setting a notice. On settle, clear the in-flight marker only when the settled request is still the current one (sequence matches and the marker is this promise), so the next same-filter poll starts a fresh request. There is no wall-clock cutoff: a consistently slow endpoint is allowed to finish and render, which is the actual thread 12 failure. A request that never settles holds further same-filter polls until it fails or the page reloads; that is the deliberate trade for never discarding a slow response. Add node vm tests: two deferred fetch promises resolved out of order, assert only the newer response reaches the table; a slow endpoint polled several times, assert only one fetch occurs and its eventual response renders; a same-filter poll after a render starts a new fetch; a superseded request that rejects, assert its error does not overwrite the current notice; a current request that rejects, assert the in-flight marker clears and the next same-filter poll starts a new fetch.

Rejected alternative: a 30 second in-flight cutoff. It still discards a response that takes 31 seconds and reproduces thread 12 for latencies at or above the cutoff. Rejected alternative: abort the previous fetch with `AbortController`. The existing test driver does not model aborts, and the view only needs "last request wins"; ignoring a stale response is enough and works on the existing fetch stub.

### 9. Preserve focus across list rerenders (thread 9)

Before `renderList` replaces `runs-body`, `renderRepoStats` replaces `repo-stats-body`, or `renderAggregate` replaces `aggregate`, capture the active element when it is inside any of those containers: its tag, `href`, `id`, or `data-*` key, and its closest row's `data-run-id` or expander's `id`. After rendering, find the equivalent element and call `focus()`. Give each Runs row a stable `data-run-id`, each aggregate control a stable key, and each repo Stats `view` link a `data-repo-id`. If the element no longer exists, do not move focus. This covers row links, aggregate metric expander summaries, and the Runs page repo Stats view links; repo filter checkboxes are already preserved in place by `repoOptions` when the option set is unchanged. Apply the same pattern to `stats.js` `renderTable`: give each `view` link a `data-repo-id`, capture the focused link's repo id before replacing `stats-body`, and focus the matching new link after rendering. Add JS tests: focus a Runs row link, trigger a list render with unchanged data, assert the same row link is focused; focus a metric expander summary, rerender the aggregate, assert the summary is focused; focus a Runs repo Stats view link, trigger a list render, assert the matching view link is focused; focus a Stats page view link, trigger a stats render, assert the matching view link is focused. None of the tests may assert focus moved to the body.

Rejected alternative: skip rerendering while any element inside a table is focused. That would freeze the table indefinitely for a keyboard user who leaves focus there. Capture and restore is bounded.

### 10. Preserve open metric expanders (thread 10)

Before `renderAggregate` replaces the aggregate container, collect the `id` values of open `details.metric-expander` elements. The existing markup already gives each expander a stable `id` of `details-<scope>`, for example `details-loop-health`; there is no `data-metric` attribute on the details element, and an expander covers a group of metrics, not one metric. After rendering, reopen the details element with the same id and repopulate its `.metric-detail-body` through the existing `populateExpander`. Add a JS test that opens the `details-loop-health` expander, triggers a list render, and asserts it remains open with its detail body populated. `renderThreads` uses the same helper for per-thread expanders; the detail view does not poll, so per-thread expanders are rebuilt only on navigation or theme changes. The shared helper preserves their ids if that path rerenders, but no new test targets the detail view; the aggregate test proves the helper.

Rejected alternative: keep the entire aggregate DOM and patch values in place. That is a larger rewrite of `renderAggregate`; capturing open ids is the minimal change that satisfies the finding.

### 11. Separate polling from filter and detail initialization (thread 11)

Keep `load()` as the one-time route setup used by `init()`: it decides list or detail from the URL, shows the right view, applies URL filters to the form on a list route, and calls `loadList()` or `loadDetail()`. Do not add a second `loadFromLocation()` and do not bind the form submit handler to a reload; the existing submit handler stays `preventDefault`, and `tests/test_runs_js_filters.py:138-141` `test_submit_does_not_reload` stays green.

Add a separate `poll()` used by the 5 second interval and `visibilitychange`:

- In list mode, `poll()` calls `loadList()` with the current form values. It does not re-read the URL or reset the Search field.
- In detail mode, `poll()` returns without fetching or rendering. Detail charts and thread panels are a snapshot of one run; rebuilding them every 5 seconds is what destroys focus and chart state. The detail view refreshes on navigation or an explicit page reload, not on the list poll.

`loadList()` keeps its existing `history.replaceState` with the current filters, so filter changes and polls keep the URL shareable. It does not re-read the URL into the form, touch the detail view, or reset the Search input. Add JS tests: edit the Search field, poll, assert the edit survives and the URL still carries the query; open a detail route, poll, assert no fetch occurs and chart instances are unchanged.

Rejected alternative: let the detail poll fetch and rerender but try to preserve chart instances. That requires a targeted detail DOM patch and is out of scope for a review fix. List-only polling satisfies the thread's request to stop reinitializing controls and detail.

### 12. Coalesce same-filter stats requests (thread 12)

Track `inFlightSignature` and `inFlightPromise` in `stats.js`. `load()` computes a signature from the serialized filters. If a request with the same signature is unsettled, return the existing promise without starting a new request or bumping `loadSequence`. If the signature changed, or no request is in flight, bump the sequence and start a new request; the old response is ignored by the existing sequence guard. On settle, clear the in-flight marker only when the settled request is still the current one (sequence matches and the marker is this promise), so the next same-filter poll starts a fresh request. There is no wall-clock cutoff: a consistently slow endpoint is allowed to finish and render. Add JS tests: a slow same-filter request polled several times starts only one fetch and renders when it resolves; a same-filter poll after a render starts a new fetch; a changed filter starts a second fetch that renders; a stale error is ignored; a current request that rejects clears the in-flight marker and the next same-filter poll starts a fresh fetch.

Rejected alternative: remove the sequence guard and render every response. That reintroduces the out-of-order overwrite fixed by the previous round's Copilot thread 13.

### 13. Populate preset dates when the window changes (thread 13)

When the user selects a 7/30/90 day preset, compute `windowRange()` for that preset and write the resulting dates into the From and To inputs before calling `load()`. When the user selects Custom, leave the current dates editable. Also populate the inputs when `setWindowFromParams()` restores a preset from the URL, so a shared link shows the same dates it queries. Add two JS tests: start on Custom with old dates, select 7 days, assert the inputs contain the seven-day range and the fetch URL uses it; boot with `?window=7` and assert the inputs are populated with the seven-day range before the first fetch.

Rejected alternative: leave the inputs as display-only placeholders and ignore their values for presets. The finding is that stale custom dates remain visible and misleading; populating them removes the ambiguity.

### 14. Reset restores the default window (thread 14)

Reset must set the window radio to the default preset (30 days), clear repo selections and the fanout chip, populate the default date range, rewrite the URL to the default filters, and load. The Stats page has no Search field; do not add one. Add a JS test: select Custom with explicit dates and a repo, press Reset, assert the 30-day radio is checked, the date inputs show the 30 day range, the repo checkbox is cleared, the fanout chip is cleared, and the fetch URL carries `window=30`.

Rejected alternative: clear the dates and leave Custom selected. That makes Custom mean "all time" in `windowRange()`, which is the inconsistency in the finding.

### 15. Read SQLite with WAL support (thread 15)

Add `live: bool = False` to `read_dir()`. With `live=False`, keep the current `mode=ro&immutable=1` URI unchanged, so the offline markdown report and `test_read_dir_is_read_only_and_never_needs_wal` keep their current behavior and never create `-wal` or `-shm` sidecars. With `live=True`, open `file:{db_path}?mode=ro` without `immutable=1`, then execute `PRAGMA query_only=ON` and a bounded `PRAGMA busy_timeout`. The connection remains read-only, but it sees committed WAL frames and may create sidecar files beside a writable run directory; that is acceptable only for the live viz paths.

SQLite needs to create the `-shm` file for a WAL database even on a read-only connection. On a directory without write permission, `mode=ro` fails with `sqlite3.OperationalError: attempt to write a readonly database` (reproduced on a 0555 copy of `tests/fixtures/unit12/runs/111111111111/loop-checkpoints.sqlite`). In that case `read_dir(live=True)` must not fail the page: retry the whole read with `mode=ro&immutable=1`, set `data.notice` to `live WAL read unavailable: <error>; using immutable snapshot, which may be stale`, and return the records. Match only the readonly-database error. A different `sqlite3.connect` error keeps the existing `cannot open checkpoint database` notice; schema and row-read errors continue to propagate as they do today. Do not broaden the catch. This is an explicit, visible degradation, not a silent fallback. It is correct when the directory is genuinely read-only and no writer can append; if a WAL already contains committed frames, the notice tells the operator the snapshot may be stale.

Pass `live=True` from `src/fabriek/viz/runs_view.py` `_read_record_dirs()` at `:182` and `detail_payload()` at `:327`. Do not pass it from `src/fabriek/engine/cli.py:355`, which serves the offline markdown report. Update the `sources.py` module docstring: offline reads are immutable; live viz reads are read-only WAL aware, may create sidecars, and fall back to an immutable snapshot with a notice when the directory is not writable. The fixture generator at `tests/fixtures/unit12/regen_fixture.py:260` stays on `immutable=1` because it is an offline fixture-build step.

Add at least four tests: a WAL test that creates a SQLite database in WAL mode, commits a checkpoint-shaped record, keeps a reader open, inserts another record through a writer, and asserts `read_dir(..., live=True)` sees the new record; an offline sidecar test that copies the fixture to `tmp_path`, runs `read_dir(..., live=False)`, and asserts no `-wal` or `-shm` appears while the existing read-only test remains green; a read-only-directory test that copies the fixture, removes write permission from its directory, asserts `read_dir(..., live=True)` returns records with the immutable-snapshot notice, and asserts the source directory is unchanged; and a behavioral `list_payload` test that reads a committed WAL record through `runs_view` and asserts the record is present. The same temporary WAL database, read through `read_dir(..., live=False)`, must not see the uncheckpointed record; that is the offline negative case. Do not spy on `sqlite3.connect` or patch `read_dir` to assert the URI or a `live=True` argument: the repo mock policy forbids mocking file I/O and local utilities. Every fixture copy in these tests, and both manual copies in Verification step 6, must contain only the database and prose files; delete any copied `-wal` or `-shm` before reading or removing write permission, otherwise the result depends on sidecars left by an earlier run.

Rejected alternative: make every `read_dir()` live. That pollutes the fixture tree from `fabriek report --markdown` and breaks the committed read-only test. A parameter restricts the side effect to the live views that need it.

## Assumptions

- Verified: `python -P` is supported here - `/Users/luke/dev/work/dev-tooling/fabriek/.venv/bin/python -P -c ...` prints Python 3.12.13 and a stdlib `sys.path[0]`, so the flag is available and does not need a fallback.
- Verified: all 15 thread ids and locations above were returned by the GraphQL review-thread query and remain unresolved.
- Verified: `worktree_name` has no prefix validation - `src/fabriek/engine/fanout.py:129`.
- Verified: both child argv builders omit `-P` - `src/fabriek/engine/fanout.py:252`, `src/fabriek/engine/repo_fanout.py:430`.
- Verified: `_worktree_branch_map` returns `{}` on git failure - `src/fabriek/engine/fanout.py:281`.
- Verified: `_execute` catches only `OSError` around `create_worktree` - `src/fabriek/engine/fanout.py:644-659`.
- Verified: the SIGTERM handler is installed after the spawn loop - `src/fabriek/engine/fanout.py:698`.
- Verified: parent and repo both use 10 seconds - `src/fabriek/engine/repo_fanout.py:52`, `src/fabriek/engine/fanout.py:69`.
- Verified: `read_dir` uses `immutable=1` - `src/fabriek/reporting/sources.py:356`.
- Verified: a live `mode=ro` read of a copy in a 0555 directory fails with `attempt to write a readonly database` - local probe on `tests/fixtures/unit12/runs/111111111111/loop-checkpoints.sqlite`.
- Verified: `runs.js` has no list request sequence guard - `src/fabriek/viz/assets/runs.js:754`, and the poll is `setInterval` at `:1112` with the call at `:1113`.
- Verified: `stats.js` has a `loadSequence` but every poll calls `load()` - `src/fabriek/viz/assets/stats.js:285`, `:383`.
- Verified: `runs.js` expanders use `id="details-<scope>"` and have no `data-metric` - `src/fabriek/viz/assets/runs.js:446-455`.
- Verified: the Stats table builds `view` links in `renderTable()` - `src/fabriek/viz/assets/stats.js:183-208`.
- Verified: the Runs submit handler only prevents the default and `test_submit_does_not_reload` asserts no fetch - `src/fabriek/viz/assets/runs.js:1055-1058`, `tests/test_runs_js_filters.py:138-141`.
- Verified: the offline `report --markdown` path calls `read_dir` without a live flag - `src/fabriek/engine/cli.py:355`; the `report` server goes through `runs_view`.
- Unverified: a real browser's focus restoration after replacing table rows with `innerHTML`. Resolved by the JS tests and the browser check in the Verification plan.
- Unverified: a live WAL writer's commit timing against a read-only connection. Resolved by the database test with an explicit writer and busy timeout.

## Tests

### Engine and shell

- `tests/test_fanout.py`
  - `test_worktree_prefix_rejects_path_separators`, `test_worktree_prefix_rejects_parent_segments`, `test_worktree_prefix_rejects_all_unsafe_forms` (parameterized over NUL, leading `-`, trailing `.`, trailing `-`, and an absolute path), `test_worktree_prefix_accepts_normalized_slug`, `test_worktree_name_validates_defensively`.
  - `test_child_argv_includes_dash_p` and update the exact argv assertions at `tests/test_fanout.py:336-337`, plus the index assertions that follow (`argv[:4]`, `argv[4]`, `argv[5:7]`, `argv[-1]`, and the equivalent slices), because inserting `-P` after `sys.executable` shifts every index.
  - `test_child_does_not_import_cwd_yaml` (hostile-module subprocess).
  - `test_worktree_branch_map_raises_when_git_fails` and asserts stderr appears.
  - `test_execute_skips_entry_on_worktree_usage_error` with two entries; assert `FanoutStatus` records through the final table.
  - `test_execute_skips_all_entries_when_git_worktree_list_fails`; assert no child process starts.
  - `test_sigterm_handler_sees_child_spawned_after_install`.
  - `test_sigterm_during_spawn_reaps_started_child` (subprocess; proves the handler is installed before the first spawn).
  - `test_handler_stays_installed_through_keep_alive` (existing name at `tests/test_fanout.py:505`).
- `tests/test_repo_fanout.py`
  - `test_repo_child_argv_includes_dash_p` and update the exact argv assertions at `tests/test_repo_fanout.py:284-285`, plus the index assertions that follow (`argv[:4]`, `argv[4]`, `argv[5:9]`, `argv[9:11]`, `argv[-1]`, and the equivalent slices), because inserting `-P` after `sys.executable` shifts every index.
  - `test_repo_child_does_not_import_cwd_yaml` (hostile-module subprocess).
  - `test_parent_uses_longer_shutdown_grace`.
  - `test_repo_keyboard_interrupt_uses_parent_grace` proving the `execute_repos` ctrl+c branch terminates, joins with 30 seconds, returns `interrupted=True` without re-raising, and lets the caller reach `progress.finish` and the table/summary.
  - `test_parent_sigterm_reaps_repo_child_and_grandchild` using a scripted child; asserts the parent exits with the SIGTERM status rather than swallowing `SystemExit`.
  - `test_terminate_uses_default_grace` and `test_terminate_accepts_parent_grace`; the optional keyword keeps the direct calls at `tests/test_repo_fanout.py:523` and `:881` valid.
- `tests/test_qa_e2e.py`
  - `test_relative_workdir_is_resolved_to_absolute` (dry-run, assert manifest at the absolute path).
  - `test_relative_qa_e2e_workdir_is_resolved_to_absolute` (environment-variable path).
  - The existing dry-run two-repo test still passes.

### Analytics

- `tests/test_runs_js_filters.py`
  - `test_stale_list_response_is_ignored`.
  - `test_stale_list_error_is_ignored`.
  - `test_current_list_error_clears_in_flight_and_next_poll_refetches`.
  - `test_same_filter_poll_coalesces_in_flight_request`.
  - `test_slow_list_request_is_not_superseded_and_renders`.
  - `test_same_filter_poll_after_render_starts_new_fetch`.
  - `test_list_poll_preserves_focused_row_link`.
  - `test_list_poll_preserves_focused_metric_expander_summary`.
  - `test_list_poll_preserves_focused_repo_stats_view_link`.
  - `test_list_poll_preserves_open_metric_expander` using `details-loop-health`.
  - `test_list_poll_does_not_reset_search_input`.
  - `test_list_poll_keeps_url_in_sync`.
  - `test_detail_poll_does_not_fetch_or_reinitialize_charts`.
  - `test_submit_does_not_reload` remains green (no new submit path).
- `tests/test_stats_js.py`
  - `test_slow_request_is_not_superseded_by_same_filter_poll`.
  - `test_changed_filter_supersedes_in_flight_request`.
  - `test_same_filter_poll_after_render_starts_new_fetch`.
  - `test_stale_stats_error_is_ignored`.
  - `test_current_stats_error_clears_in_flight_and_next_poll_refetches`.
  - `test_stats_poll_preserves_focused_view_link`.
  - `test_preset_selection_populates_date_inputs`.
  - `test_set_window_from_params_populates_preset_dates` booting with `?window=7`.
  - `test_reset_restores_default_window_radio_and_dates` asserting repo and fanout clearing plus `window=30`.

### Reporting and generated page

- `tests/test_unit12_reporting.py`
  - `test_read_dir_live_sees_committed_wal_record` using a temporary WAL database.
  - `test_read_dir_live_falls_back_to_immutable_on_read_only_directory` using a sidecar-free copied fixture in a 0555 directory; assert records are returned and the notice names the immutable snapshot.
  - `test_read_dir_offline_uses_immutable_and_creates_no_sidecars` using a sidecar-free copied fixture; the existing `test_read_dir_is_read_only_and_never_needs_wal` at `:77-85` remains unchanged and green.
  - `test_list_payload_reads_committed_wal_record` and `test_detail_payload_reads_committed_wal_record` through the real `runs_view` path against a temporary WAL database; assert the committed record is visible without spying on `read_dir` or `sqlite3.connect`. The same database read with `live=False` does not see the uncheckpointed record, and `report --markdown` stays on the offline path.
  - Every copied-fixture test must copy only the checkpoint database and prose files, or delete any copied `-wal`/`-shm` before reading. Never live-read the committed fixture; the worktree currently has untracked sidecars beside `tests/fixtures/unit12/runs/111111111111/loop-checkpoints.sqlite`.
- `tests/test_build_viz_page.py`
  - Existing `--check` drift test remains green after `page.py` regeneration.
  - No new build behavior is introduced.

## Verification plan

Run every command below from the implementation worktree:
`cd /Users/luke/dev/work/dev-tooling/fanout-077-cross-repo-fanout`.

1. Before running, remove any untracked `tests/fixtures/unit12/runs/*/loop-checkpoints.sqlite-wal` and `-shm` files; do not commit them. Then run the targeted suites:
   - `PYTHONPATH=src /Users/luke/dev/work/dev-tooling/fabriek/.venv/bin/python -m pytest tests/test_fanout.py tests/test_repo_fanout.py tests/test_qa_e2e.py tests/test_unit12_reporting.py tests/test_runs_js_filters.py tests/test_stats_js.py tests/test_unit13_runs_viz.py -q`
2. Regenerate the page module with `PYTHONPATH=src /Users/luke/dev/work/dev-tooling/fabriek/.venv/bin/python tools/build_viz_page.py`, then run `PYTHONPATH=src /Users/luke/dev/work/dev-tooling/fabriek/.venv/bin/python -m pytest tests/test_build_viz_page.py -q` and `--check`; confirm no drift remains.
3. Run the full suite: `PYTHONPATH=src /Users/luke/dev/work/dev-tooling/fabriek/.venv/bin/python -m pytest -q`.
4. Run `bash -n qa-e2e.sh`; run `PYTHON=/Users/luke/dev/work/dev-tooling/fabriek/.venv/bin/python qa-e2e.sh --dry-run --workdir <relative path>` from the repo root and assert the workspace is absolute and contains both repos and the manifest; repeat with `PYTHON=/Users/luke/dev/work/dev-tooling/fabriek/.venv/bin/python QA_E2E_WORKDIR=<relative path> qa-e2e.sh ...`.
5. Run the hostile-module subprocess probes for both child argv builders; assert neither writes the cwd marker and both import the environment `yaml` package. Run the SIGTERM-during-spawn subprocess probe; assert the handler is installed before the first spawn and no started child survives.
6. Start a local `serve_history` against a temporary WAL database; write a new record through a second connection; request `/history/data` twice and assert the second response includes the new record. Copy only the fixture's checkpoint database and prose files to a temp directory, run `PYTHONPATH=src /Users/luke/dev/work/dev-tooling/fabriek/.venv/bin/python -m fabriek report --markdown`, and assert no `-wal` or `-shm` sidecars appear. Copy only the database and prose files to a 0555 directory and assert the live path returns records with the immutable-snapshot notice.
7. Start the fixture demo with `PYTHONPATH=src /Users/luke/dev/work/dev-tooling/fabriek/.venv/bin/python tests/smoke/viz_demo.py --fanout`; in a browser, focus a row link, wait for the 5 second poll, and confirm focus stays on the row; focus a metric expander summary, poll, and confirm focus stays there; focus a Runs repo Stats view link, poll, and confirm focus stays on the matching view link; focus a Stats page view link and confirm focus stays on that row's view link; open the `details-loop-health` expander and confirm it stays open; type in Search and confirm the text is not replaced; confirm the poll does not rewrite the Search value and keeps the URL filters; open a detail route and confirm the poll performs no fetch and does not reset charts.
8. On the Stats page served by the step 7 fixture demo, boot with `?window=7` and confirm the date inputs show the seven-day range; select Custom with old dates, switch to 7 days, confirm the date inputs show the seven-day range; press Reset and confirm the default radio, dates, repo selections, and fanout chip return to defaults; leave a request pending longer than 5 seconds, resolve it, and confirm one result renders; then confirm the next same-filter poll starts a new fetch. Also press ctrl+c during the parent fanout and confirm the parent waits the longer grace, reaps the repo child and grandchild, prints the final table and summary, and exits with the interrupted result rather than a traceback.
9. Run `python tools/check_no_em_dash.py` and `git diff --check`.
10. Remove any untracked `tests/fixtures/unit12/runs/*/loop-checkpoints.sqlite-wal` and `-shm` files produced by earlier live reads. Do not commit them. Confirm the PR worktree is clean and in sync after the implementation commit; do not merge.

## Out of scope

- Other Copilot findings or review comments outside the 15 listed threads.
- Existing `/fanout/<id>` landing-page behavior beyond the Analytics links and live reads this plan hardens.
- Changing the worktree naming scheme or branch naming used by cross-repo fanout.
- Changing the fanout manifest schema or repo discovery.
- Adding an AbortController-based fetch layer or replacing the existing node vm test driver.
- Changing the Stats aggregation model, the set of statuses, or the history/stats route set.
- Cluster mode, auth, SSE, or deployment behavior.
- Any refactor of `renderAggregate` or the detail charts beyond the state preservation described here.

## Sequencing

Slice 1, engine and shell safety:

1. Add failing tests for prefix validation, `-P`, hostile-module subprocess, branch-map failure, per-entry skip, live SIGTERM handler (including signal during spawn), and parent grace.
2. Implement the engine and `qa-e2e.sh` fixes.
3. Run `tests/test_fanout.py`, `tests/test_repo_fanout.py`, and `tests/test_qa_e2e.py`.

Slice 2, Analytics polling and rendering:

1. Add failing node vm tests for list sequencing and coalescing, focus on both pages, expander state, list-only polling, stats request coalescing, preset dates, and reset.
2. Implement the `runs.js` and `stats.js` changes.
3. Regenerate `src/fabriek/viz/page.py`.
4. Run `tests/test_runs_js_filters.py` and `tests/test_stats_js.py`.

Slice 3, WAL-aware reads:

1. Add the failing live WAL reader test, offline sidecar test, and read-only-directory fallback test. Use the behavioral tests, not a `sqlite3.connect` spy.
2. Add the `live` parameter to `read_dir()` and pass `live=True` only from `runs_view.py`.
3. Run `tests/test_unit12_reporting.py` and the full suite.

Before running, copy this plan into the implementation worktree and commit it there: the PR branch does not contain `planning-docs/080-copilot-review-hardening.md` yet, and `fabriek --plan` reads the plan from the worktree that owns the run. Do not implement from the main checkout.

Run the plan after approval with `fabriek --plan planning-docs/080-copilot-review-hardening.md` from the implementation worktree. The implementing agent owns the red-green-refactor loop; this plan does not implement or commit.

## Decisions (recorded ready)

1. Reject invalid worktree prefixes loudly instead of normalising them.
2. Add `-P` to every `python -m fabriek` child launch, not only the repo child.
3. Resolve the qa-e2e workspace to an absolute path before any directory change.
4. Treat a failed `git worktree list` as a usage error, not an empty conflict map.
5. Catch `FanoutUsageError` per entry and mark only that entry `SKIPPED`.
6. Install the SIGTERM handler before the first child spawn and give it a live child collection.
7. Use a 30 second parent shutdown budget against a 10 second repo budget.
8. Add a list request sequence guard and same-filter in-flight coalescing to `runs.js`; ignore stale successes and errors. There is no wall-clock cutoff: a slow request may finish and render, and a never-settling request holds same-filter polls until failure or reload.
9. Preserve focus by stable row and control keys across both Runs and Stats renders, including metric expander summaries and Stats view links.
10. Preserve open metric expanders by their existing `details-<scope>` id.
11. Poll list data only; keep the existing shareable URL rewrite; a detail route does not poll or rebuild charts, filters, or Search.
12. Coalesce same-filter stats requests while a request is unsettled; changed filters may supersede. There is no wall-clock cutoff, so a slow request renders when it settles.
13. Populate date inputs from the selected preset, including a preset restored from the URL; leave them editable for Custom.
14. Reset restores the default 30 day window radio and dates.
15. Add a `live` read mode that opens SQLite with `mode=ro`, `query_only`, and a busy timeout, without `immutable=1`; keep the offline default immutable, and fall back to immutable with a visible notice when the run directory is not writable.

## Review findings (recorded ready)

Round 1 used two read-only reviewers with fresh context:

- Structure and coverage: session `ses_dc26fcc8effeGMVQezBdP301dY`.
- Assumptions and blind spots: session `ses_dc26fc27effe7qEAWx5yp7ZscC`.

### Structure and coverage findings

- Critical: the plan named `data-metric` keys on `details.metric-expander`, but `expanderHTML` emits `<details class="metric-expander" id="details-<scope>">`; `data-metric` exists only on metric cards and stats. Fixed: Design 9 and Design 10 key open expanders by the existing `details-<scope>` id, and the tests assert `details-loop-health` plus a focused expander summary.
- Important: a live `mode=ro` SQLite read creates `-wal` and `-shm` sidecars and would break the offline read-only fixture test. Fixed: `read_dir(..., live=False)` keeps `mode=ro&immutable=1`; only `runs_view.py` passes `live=True`. The offline and live sidecar tests are both listed.
- Important: the plan contradicted itself on detail polling; `loadDetail()` rebuilds charts, while the plan said polling must not reinitialize charts. Fixed: Design 11 keeps `load()` as one-time route setup, adds a list-only `poll()`, and returns immediately in detail mode. The test asserts no fetch and unchanged chart instances on a detail poll.
- Important: the plan reintroduced a fetch on form submit through a new `loadFromLocation()` path, contradicting `test_submit_does_not_reload`. Fixed: no new submit path; the existing `preventDefault` handler remains.
- Important: thread 9 also covers Stats `view` links, not only Runs rows. Fixed: Design 9 and Tests preserve and assert focus on Stats view links.
- Important: thread 8 asks for in-flight coalescing, not only a sequence guard. Fixed: Design 8 adds list in-flight state, and the test list includes coalescing and stale-error coverage.
- Important: Section 2 required a hostile `yaml.py` subprocess test that Tests did not list. Fixed: both child argv builders have hostile-module subprocess tests, and the assertions require the environment `yaml`, not the cwd file.
- Minor: `_ChildState` has no status field; the skip path stores a `FanoutStatus` in `skipped`. Fixed in Design 5.
- Minor: Stats has no Search field. Fixed in Design 14 and the test list.
- Minor: exact child argv assertions need `-P`. Fixed in Tests at the current `tests/test_fanout.py:336-337` and `tests/test_repo_fanout.py:284-285`.
- Minor: `_terminate` needs an optional grace keyword so existing direct calls remain valid. Fixed in Design 7.
- Minor: line reference drift, the existing keep-alive test name, the `sources.py` docstring, `tests/test_build_viz_page.py` ownership, and the `QA_E2E_WORKDIR` relative case were corrected in the plan.
- Minor: Design 11 must not remove `load()`. Fixed: `load()` remains the initialization path.

### Assumptions and blind spots findings

- Critical: live `mode=ro` fails on a read-only run directory with `attempt to write a readonly database`, so the page would lose all threads. Fixed: Design 15 retries with `mode=ro&immutable=1`, returns records, and sets a visible `live WAL read unavailable: ...; using immutable snapshot` notice. A read-only-directory test and a Verification probe were added. The existing offline fixture test is unaffected because `live=False` is the default.
- Critical: a Runs sequence guard without coalescing would discard every response when `/history/data` takes longer than 5 seconds. The current plan already had coalescing; round 1 initially added a 30 second in-flight bound, and round 2 removed it as a new Important finding because it still discarded a request slower than the bound. The finding remains covered by coalescing plus the sequence guard.
- Important: focus preservation originally covered only `runs-body`; thread 9 also names aggregate metric controls and Stats view links. The current plan already covered both; a focused metric-expander test was added to make that explicit.
- Important: `loadDetail()` rebuilds charts, contradicting the detail-poll requirement. Fixed by the list-only `poll()` design: detail mode performs no fetch and does not call `loadDetail()`. `loadDetail()` remains the navigation-time renderer, which is not polling.
- Important: the poll split dropped URL synchronization and had no URL test. Fixed: `loadList()` keeps its existing `history.replaceState`, `poll()` calls `loadList()`, and `test_list_poll_keeps_url_in_sync` covers it.
- Important: Stats coalescing had no liveness bound, so a hung request could block every future poll. Round 1 added a 30 second bound; round 2 removed it because it still discarded a request slower than the bound. The accepted trade is that a never-settling request holds same-filter polls until it fails or the page reloads; a request that settles always renders.
- Minor: Evidence said `create_worktree` raises for a branch registered elsewhere. Fixed: that case is a `worktree_conflict` string and the existing `SKIPPED` path.
- Minor: `fanout.py:606` is the handler, while the 10 second constant is at `:69`; `qa-e2e.sh` is `77-83`. Both citations were corrected.
- Minor: Section 4 offered a mocked subprocess helper, against the repo mock policy. Fixed: the test uses a fake `git` on `PATH`; the mock option was removed.
- Minor: section 13's fetch URL claim was already true before the fix. Fixed: the test also asserts the From and To inputs are populated, and `setWindowFromParams()` populates a preset restored from the URL.
- Minor: section 14 did not assert `window=30` or that repo and fanout selections are cleared. Fixed in Design 14 and the test list.
- Minor: section 3's relative-workdir test could create a workspace in the repo. Fixed: the test uses a path relative to the current directory that points into `tmp_path` and asserts nothing is created in the checkout.
- Minor: section 10's `data-metric` wording was stale. The plan already uses `details-<scope>`; the remaining references in Evidence are explanatory and state that no `data-metric` exists there.
- Minor: Verification commands did not state the implementation cwd. Fixed: Verification starts with `cd /Users/luke/dev/work/dev-tooling/fanout-077-cross-repo-fanout`.

No finding was rejected without a recorded reason. The plan was still in round 1 when these fixes were applied; a fresh re-review followed because the round contained Critical and Important findings.

### Round 2 structure and coverage findings

Reviewer session `ses_dc265e986ffe5BePpxWV3M9ZCE`.

- Important: Design 6 committed to a SIGTERM-during-spawn subprocess test, but the Tests list and Verification plan omitted it. Fixed: `test_sigterm_during_spawn_reaps_started_child` is in `tests/test_fanout.py`, Verification step 5 runs the probe, and Sequencing slice 1 mentions the signal during spawn.
- Important: Design 13 required populating dates for a preset restored from the URL, but no test booted with `?window=7`. Fixed: `test_set_window_from_params_populates_preset_dates` is in `tests/test_stats_js.py`, and Verification step 8 boots with `?window=7`.
- Minor: Evidence said the read-only fixture test asserts the directory is byte-for-byte unchanged. Fixed to name the same directory-entry names, no `-wal`/`-shm`, and two threads read.
- Minor: Evidence item 14 conflated reset cases. Fixed: reset leaves whichever radio was selected; with Custom, cleared dates mean all time; with a 7/90 preset, the preset stays active while dates are blank.
- Minor: Files context said `report` keeps the offline immutable read, too broad. Fixed: only `report --markdown` takes the direct offline read at `cli.py:355`; the `report` server uses `runs_view` and therefore the live read.
- Minor: Design 9 omitted the Runs page `repo-stats-body` table, which `renderRepoStats` replaces and which contains `view` links. Fixed: Design 9 covers `runs-body`, `repo-stats-body`, and `aggregate`; repo Stats view links get `data-repo-id`; `test_list_poll_preserves_focused_repo_stats_view_link` was added.
- Minor: Design 10 committed to per-thread expander preservation without a detail-view test. Fixed by narrowing the commitment: the detail view does not poll, per-thread expanders rebuild only on navigation or theme changes, the shared helper preserves their ids, and the aggregate test proves the helper.
- Minor: live-read tests could pollute the committed fixture. Fixed: live tests use a temporary WAL database or a copied fixture under `tmp_path`, never the committed fixture.

### Round 2 assumptions and blind spots findings

Reviewer session `ses_dc265d9c6ffetvMg2VQP304oQW`.

- Important: the 30 second in-flight bound starves a consistently slow endpoint; a 31 second request is superseded before rendering. Fixed: the wall-clock cutoff is removed from Runs and Stats. Same-filter requests coalesce until settled, and the eventual response renders. A never-settling request holds same-filter polls until failure or reload, which is accepted and recorded in Design 8 and Design 12.
- Important: focus restoration omitted the Runs per-repo `view` links. The current plan already covers `repo-stats-body` and `test_list_poll_preserves_focused_repo_stats_view_link`; this was a stale reading of an earlier draft and is recorded as already covered, not rejected.
- Important: the parent 30 second grace was not applied or tested on ctrl+c paths. Fixed: Design 7 names the `_run_repo_fanout` `finally`, the `execute_repos` `KeyboardInterrupt` branch, and the `execute_repos` `except BaseException` branch; the ctrl+c branch joins pump threads with the parent grace and returns `interrupted=True` without re-raising, preserving `progress.finish` and the final table/summary. `test_repo_keyboard_interrupt_uses_parent_grace` and Verification step 8 cover it.
- Important: the 0555 fallback test is non-deterministic when copied fixture sidecars already exist. Fixed: Tests require the copy to contain only the database and prose files, with any `-wal` or `-shm` deleted before removing write permission. Verification step 10 removes untracked fixture sidecars and forbids committing them.
- Important: in-flight marker clearing was unspecified and untested. Fixed: Design 8 and Design 12 clear the marker only when the settled request is still current (sequence matches and the marker is that promise). `test_same_filter_poll_after_render_starts_new_fetch` covers Runs and Stats.
- Minor: `report` without `--markdown` is live; only `report --markdown` is the offline immutable path. Fixed in Files, Design 15, and Verification step 6.
- Minor: exact argv assertion ranges were incomplete; inserting `-P` after `sys.executable` shifts every index. Fixed: Tests name the `argv[:4]`, `argv[4]`, `argv[5:7]`, and `argv[-1]` families for the single-repo child, and `argv[:4]`, `argv[4]`, `argv[5:9]`, `argv[9:11]`, and `argv[-1]` for the repo child.
- Minor: the worktree is dirty with fixture sidecars, so the final clean check would fail. Fixed: Verification step 10 removes them and forbids committing them.
- Minor: Design 15 said "Add three tests" while Tests lists more. Fixed to "at least four tests" and names them.

Round 2 contained Important findings but no Critical findings. A fresh round 3 re-review followed the fixes.

### Round 3 assumptions and blind spots findings

Reviewer session `ses_dc25a3718ffea1fU7PYP9V4KBC`.

- Important: Design 7 named the 30 second grace for cleanup paths but left the SIGTERM handler installed by `execute_repos` at the 10 second default; the handler is the first path to run on SIGTERM. Fixed: Design 7 requires `_make_sigterm_handler(procs, grace=PARENT_SIGTERM_GRACE_SECONDS)` in `execute_repos` and the same grace in `_run_repo_fanout`; the subprocess test uses a repo child that takes longer than 10 seconds.
- Important: marker clearing on settle had no current-error test; a rejected current promise could stick. Fixed: Design 8 and Design 12 state that a current rejection clears the marker, and Tests add `test_current_list_error_clears_in_flight_and_next_poll_refetches` and `test_current_stats_error_clears_in_flight_and_next_poll_refetches`.
- Minor: a live-URI test would need to spy on `sqlite3.connect`, which the mock policy forbids. Fixed: `test_read_dir_live_uses_wal_aware_read_only_uri` was removed; the WAL behavior test and 0555 fallback are the proof. Design 15, Tests, and Sequencing record this.
- Minor: copied-fixture tests could start from the untracked `-wal`/`-shm` sidecars in the worktree. Fixed: every copied fixture contains only the database and prose files, or deletes copied sidecars; Verification step 1 removes them before running and step 10 forbids committing them.
- Minor: Verification steps used `qa-e2e.sh` and `fabriek` from PATH rather than the worktree interpreter. Fixed: step 4 pins `PYTHON=...`; step 6 uses `python -m fabriek report --markdown`; step 7 runs the demo with the pinned interpreter.
- Minor: Design 5 did not decide the global `git worktree list` failure case. Fixed: every entry becomes `SKIPPED` with the same git error, no child spawns, and `test_execute_skips_all_entries_when_git_worktree_list_fails` covers it.
- Minor: the Tests argv slice families were swapped. Fixed: single-repo child uses `argv[:4]`, `argv[4]`, `argv[5:7]`, `argv[-1]`; repo child uses `argv[:4]`, `argv[4]`, `argv[5:9]`, `argv[9:11]`, `argv[-1]`.
- Minor: the `report` versus `report --markdown` distinction was already corrected in Files, Design 15, and Verification step 6; no further change.

Round 3 assumptions review had no Critical findings.

### Round 3 structure and coverage findings

Reviewer session `ses_dc25a4117ffeUGz9WEWmLxLuY1`.

- Important: the plan's ctrl+c path proposed re-raising `KeyboardInterrupt`, which would skip `progress.finish`, the final table and summary, and the existing interrupted return, and would make the caller's `if not interrupted` branch unreachable. Fixed: Design 7 keeps the interrupted-return behavior; `execute_repos` sets `interrupted=True`, terminates with the parent grace, joins the pump threads, and returns normally. Only the `except BaseException` branch re-raises, for SIGTERM and other failures. `test_repo_keyboard_interrupt_uses_parent_grace` asserts `interrupted=True` without a re-raise and that `progress.finish` and the table/summary are reached. Verification step 8 checks for the final summary and no traceback.
- Important: sidecar cleanup was required only for the 0555 copy, while the offline sidecar test, the `runs_view` behavioral tests, and both manual copies in Verification step 6 also copy the fixture. Fixed: every copied fixture and both manual copies contain only the checkpoint database and prose files, and delete any copied `-wal` or `-shm` before the test. Verification step 1 removes the untracked sidecars before running, and step 10 forbids committing them.
- Important: Design 15 claimed other SQLite errors keep an existing notice, but only `sqlite3.connect` is wrapped; schema and row-read errors propagate. Fixed: only a readonly-database connect error triggers the immutable fallback. Other connect errors keep `cannot open checkpoint database`; schema and row-read errors continue to propagate. No broad catch was added.
- Important: `test_read_dir_live_uses_wal_aware_read_only_uri`, `test_runs_view_list_reads_live`, and `test_runs_view_detail_reads_live` asserted internal calls, which would need forbidden spies on file I/O or a local utility. Fixed: the tests are behavioral. `test_read_dir_live_sees_committed_wal_record` proves a live read sees a committed WAL record; `test_list_payload_reads_committed_wal_record` and `test_detail_payload_reads_committed_wal_record` prove the same through the real `runs_view`; the same temporary database read with `live=False` does not see the uncheckpointed record; `report --markdown` is the offline negative. No `sqlite3.connect` or `read_dir` spy remains.
- Minor: Design 6 described the unprotected window as slow worktree creation, but the handler is installed after worktree creation and before the spawn loop. Fixed to slow spawn.
- Minor: Design 1 said silently normalising `foo/../bar` would produce `bar`; `default_slug` produces `foo-.-bar`. Fixed the example while keeping the escape rejection.
- Minor: the hostile-`yaml.py` test claimed `--help` exposes the imported path. Fixed: `--help` proves the marker is not written, and a companion `python -P -c` probe writes `yaml.__file__` so the test can assert the environment copy.
- Minor: the Tests covered separators and parent segments but not every named unsafe prefix form. Fixed: parameterized `test_worktree_prefix_rejects_all_unsafe_forms` covers NUL, leading `-`, trailing `.`, trailing `-`, and an absolute path.
- Minor: Verification ran the build drift test before regenerating `page.py`. Fixed: step 1 runs the targeted suites without the build test, step 2 regenerates `page.py` and then runs `tests/test_build_viz_page.py` plus `--check`, and step 3 runs the full suite.
- Minor: verification commands left `qa-e2e.sh` and `fabriek` to PATH. Fixed: step 4 pins `PYTHON=/Users/luke/dev/work/dev-tooling/fabriek/.venv/bin/python`; step 6 uses `PYTHONPATH=src /Users/luke/dev/work/dev-tooling/fabriek/.venv/bin/python -m fabriek report --markdown`; step 7 runs the fixture demo with the pinned interpreter, and step 8 uses that server.
- Minor: the fallback notice said only that the snapshot was immutable, not that it might be stale. Fixed: `live WAL read unavailable: <error>; using immutable snapshot, which may be stale`.

Round 3 was the third review round. All Critical and Important findings from all three rounds are fixed and recorded. No round 4 was run under the plan skill's three-round stop rule; the remaining work is implementation and its verification.

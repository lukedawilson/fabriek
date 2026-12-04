# Unified fanout landing page - Plan

> **Status: COMPLETED**

**Goal:** Give every page-active top-level fanout invocation one live landing page that lists every loop it started, whether the invocation used a cross-repo manifest or the normal in-repo fanout, and keep the child graph, Analytics, and parent links available until the operator stops the process.

**Size:** Medium. The page, progress model, polling client, and cross-repo wiring already exist. The work is extracting shared state, adding the in-repo lifecycle, aligning single-entry behavior, and covering the extra branches with tests.

**Tech stack:** Python engine (`src/fabriek/engine/`), viz HTTP server (`src/fabriek/viz/`), generated page module (`src/fabriek/viz/page.py`), pytest, and the existing node vm browser-asset tests.

## Evidence

The user has settled these scope decisions:

- The primary scope is one landing page per command-line invocation, whether that invocation is `fabriek fanout <manifest>` or a bare in-repo `fabriek`. A machine-wide dashboard is not in this unit.
- The parent landing page opens for multi-entry invocations. A single-entry invocation opens its child graph directly, but the one-row landing page still exists and the child links back to it.
- Child graph pages do not auto-open their own tabs when a multi-entry parent page exists. They are reached from the parent's Live links.
- The parent page, its Analytics/History view, and child graph servers stay available after the runs finish until the operator interrupts the parent.
- There is one CLI. The engine has two internal paths: a top-level invocation in a normal checkout starts the fanout orchestrator; an invocation inside a `loop/` worktree, or with the internal child token, runs in place as a child. This plan owns the parent page from the top-level path only.

Current code facts:

- `src/fabriek/engine/fanout.py:935` `_run_fanout` parses the pipeline and entries, builds the plan, runs the dry-run checks, and calls `_execute(plan, no_viz=args.no_viz)`. It never starts a history server and never creates a `FanoutProgress`.
- `src/fabriek/engine/fanout.py:715` `_execute` already has the plan entries, the `states` child map, the `emit(row)` final-row hook, the planned protocol, the entry-started callback, the final table, and the keep-alive wait. It is the natural producer for the same progress events the cross-repo parent receives from child stdout.
- `src/fabriek/engine/repo_fanout.py:177` `FanoutProgress` is a thread-safe store with `repo_started`, `entry_planned`, `entry_started`, `entry_final`, `repo_outcome`, `finish`, and `snapshot`. It currently takes `ResolvedRepo` objects and creates `RepoRun` objects.
- `src/fabriek/engine/repo_fanout.py:825` `_start_history` calls `serve_history(args.viz_port, fanout=progress)`. `_run_repo_fanout` at :866 prints the Fanout and Analytics URLs, opens the parent page, executes the repos, finishes progress, and keeps the server alive until ctrl+c.
- `src/fabriek/viz/server.py:706` `serve_history(port, runs_root=None, audit_dir=None, fanout=None)` returns `(server, thread)` and serves the existing `FANOUT_PAGE` when progress is present. The page already polls `/fanout/<id>/data`, links to each entry's live URL, and links to Analytics (the existing History view); there is no separate Stats page.
- `src/fabriek/engine/graph.py:410` passes `fanout_url=os.environ.get(FANOUT_LANDING_ENV)` to `serve_viz`; :417 auto-opens the child graph only when `FANOUT_ID_ENV` is absent.
- `src/fabriek/engine/fanout.py:552` `_child_env` does not set `FANOUT_ID_ENV` or `FABRIEK_FANOUT_LANDING_URL`. In-repo children therefore auto-open their graph tabs and have no back link.
- `src/fabriek/engine/fanout.py:1022` `_shared_flags` forwards `--viz-port` only when `args.viz_port is not None`; otherwise children default to 8321. A page-active parent can pass `--viz-port 0` to children so they pick ephemeral ports instead of relying on the busy-port fallback and listener sweep.

## Files

**Create:**
- `src/fabriek/engine/fanout_progress.py` (shared `FanoutProgress`, `ProgressRepo`, progress row model, fanout id, age formatting, and state constants; stdlib only, no engine imports).
- `tests/test_fanout_progress.py` (new shared progress model and snapshot tests).

**Modify:**
- `src/fabriek/engine/fanout.py` (create the single-repo progress object, start and stop the parent history server, print the Fanout and Analytics URLs, feed planned/entry-started/entry-final/finish events, set child env, choose single-entry versus multi-entry browser behavior, pass `--viz-port 0` to children when the parent page is active).
- `src/fabriek/engine/repo_fanout.py` (import the shared progress and history-server helpers; remove the local copies; keep the cross-repo behavior and add single-entry parity).
- `src/fabriek/engine/cli.py` only if the single-run entry point needs a new argument or a return value; the preferred change keeps `run_fanout` responsible for the parent page and leaves `_run_single` alone.
- `src/fabriek/viz/server.py` only if the shared helper needs a small hook to set the bound fanout URL on the handler class; the routes and page assets remain unchanged.
- `src/fabriek/engine/graph.py` (add the `FABRIEK_FANOUT_AUTO_OPEN=1` branch so a child with `FANOUT_ID_ENV` set can still auto-open for a single-entry run; keep the existing absence check).
- `tests/test_fanout.py` (in-repo progress events, server lifecycle, single versus multi browser behavior, child env, port zero, keep-alive, shutdown, skipped entries).
- `tests/test_repo_fanout.py` (shared progress import, cross-repo regression, single-entry manifest behavior, build child env parity).
- `tests/test_unit13_runs_viz.py` (serve-history route coverage for the shared startup helper and the one-row snapshot).
- `tests/test_cli.py` (graph auto-open when `FANOUT_ID_ENV` is set and `FABRIEK_FANOUT_AUTO_OPEN=1`).
- `qa-e2e.sh` (add `--in-repo` mode: one temp repo, two plan entries, no manifest, bare `fabriek` run, parent Fanout URL printed).
- `tests/test_qa_e2e.py` (dry-run coverage for the new in-repo mode).
- `docs/cli.md` (document the unified landing page, single-entry child-first behavior, and the `--viz-port 0` child behavior).
- `CHANGELOG.md` (one consumer-facing entry for the unified landing page).

**Delete:** none. The old local definitions in `repo_fanout.py` are moved, not removed as functionality.

**Read (context only):**
- `src/fabriek/viz/assets/fanout.html`, `src/fabriek/viz/assets/fanout.js` (existing page markup and polling; no change expected).
- `src/fabriek/viz/page.py` (generated `FANOUT_PAGE`; regenerate only if assets change).
- `src/fabriek/engine/repo_fanout.py:825-925` (current cross-repo startup, browser, table, and cleanup sequence).
- `tools/build_viz_page.py` (drift check; no change expected).

## Design

### 1. Extract progress and server startup into a shared engine module

Move `FanoutProgress` and its row model out of `repo_fanout.py` into `src/fabriek/engine/fanout_progress.py`. The shared module must not import `fanout` or `repo_fanout`; it owns `ABORTED`, `FAILED`, `PASSED`, `SKIPPED`, `ProgressRepo(name, path)`, `_ProgressRow`, `new_fanout_id`, `_parse_iso`, `_format_age`, and `_utc_now`. `fanout.py` re-exports the four outcome constants so existing imports keep working.

Change `FanoutProgress.__init__` to accept `Sequence[ProgressRepo]` instead of `ResolvedRepo`. The shared module must not import `ResolvedRepo`, `RepoRun`, or `RepoEntry`. `repo_fanout` keeps `ResolvedRepo`, `RepoRun`, and `RepoEntry` for execution and maps each `ResolvedRepo` to a `ProgressRepo` before constructing progress. `execute_repos` must stop reading `progress.runs`; it keeps its own execution list and uses the `ProgressRepo` mapping only to emit progress events. Existing tests that assert `progress.runs` are updated to assert progress rows or the snapshot instead. The single-repo path passes one `ProgressRepo(repo_root.name, repo_root)`.

Move the history-server startup and browser-open helpers into `fanout_progress.py`. The startup helper returns `(server, thread)`; callers compute the actual `http://127.0.0.1:<port>/fanout/<id>` URL from the bound port. `repo_fanout` keeps thin `_start_history`, `_open_fanout_page`, and `_start_fanout_browser` wrappers that delegate to the shared helpers, so existing monkeypatch tests and call sites keep working; `fanout.py` imports the shared helpers directly. The progress model stays stdlib-only; the startup helper lazy-imports `fabriek.viz.server`.

Rejected alternative: leave `FanoutProgress` in `repo_fanout.py` and import it lazily from `fanout.py`. The local import would make the dependency direction implicit and leave two server startup implementations to drift. A small stdlib-only module is simpler and testable.

### 2. Start the parent server before running in-repo fanout

In `_run_fanout`, after the plan is built and the dry-run branch returns:

- If `PARENT_TOKEN_ENV` is set, this is a nested repo orchestrator. Do not create progress, start a history server, open a browser, or print `Fanout:`/`Analytics:`. Run `_execute` with `progress=None` and keep emitting the token-bound protocol for the outer parent.
- If `--no-viz` or `--dry-run`, do nothing. No server, no browser, no progress.
- Create `progress = FanoutProgress(new_fanout_id(), [ProgressRepo(repo_root.name, repo_root)])`.
- Resolve `parent_port = args.viz_port if args.viz_port is not None else 8321` and start `serve_history(parent_port, fanout=progress)` before `_execute`. Do not use `or`; explicit `--viz-port 0` must stay ephemeral.
- Compute the bound URL from `server.server_address[1]`, set it on the handler class, and print `Fanout:` and `Analytics:`.
- Pass the progress object and the landing URL into `_execute`.
- In `_run_fanout`'s `finally`, stop the server. `_execute` owns child cleanup in its own `finally`.

The cross-repo `_run_repo_fanout` uses the same helper, so both paths print the same lines and use the same bound-port logic. The `PARENT_TOKEN_ENV` guard is what keeps each nested repo child from creating a second page.

Rejected alternative: start the parent server after `_execute`. The landing page and child links would be unavailable during the run, which defeats the purpose. The server must be listening before the first child is spawned.

### 3. Feed progress directly from `_execute`

`_execute` already owns the plan and the child state. Add a `progress: FanoutProgress | None` argument and direct calls:

- Call `repo_started` for the single repo before planned entries, so the page state moves from `starting` to `running`.
- Before worktree creation, call `entry_planned` for every plan entry, with slug, label, and branch.
- When a child reports its first viz URL, call `entry_started` with the slug and URL.
- When a child finishes, call `entry_final` with the final status fields.
- When a worktree creation fails and the entry is skipped, call `entry_final` with the skipped outcome. The page shows the state only; the terminal row keeps the detailed reason.
- After every entry is resolved, call `repo_outcome` and then `finish(exit_code, interrupted)` before the keep-alive wait, so the live page reports `finished` while it is still served.

The parent page must not depend on the token-bound stdout protocol for in-repo fanout. It has the child state in-process, so direct calls are simpler and avoid a second parser. The token-bound protocol remains for cross-repo child output.

Rejected alternative: have the in-repo parent parse its own child stdout through the cross-repo protocol. That would duplicate the parent and child roles in one process and make a local run depend on its own machine protocol.

### 4. Use the existing page and polling client

Do not add a second landing page. Reuse `FANOUT_PAGE`, `/fanout/<id>`, `/fanout/<id>/data`, and `fanout.js`. The page already has:

- Fanout id and state badge.
- Summary cards for repos, runs, passed, and failed.
- Repo, Source, Branch, State, Age, Live, and Analytics columns.
- Links to child graphs and filtered Analytics; the header has one Analytics link and no separate Stats page.
- Polling every second, stopping at `finished`, and refetching on visibility change.

For in-repo runs the Repo column shows the repository directory name and the Source column shows the document-source slug. No new CSS, assets, or Carbon components are required.

Rejected alternative: build a separate in-repo page. That creates two visual languages and duplicates the polling and link logic for no user benefit.

### 5. Single-entry versus multi-entry browser behavior

For a page-active invocation (not `--no-viz`, `--dry-run`, or a nested repo orchestrator), the parent page exists. Browser opening differs by entry count:

- Multi-entry: open the parent landing page, set `FANOUT_ID_ENV` on every child to keep History filtered, and set `FABRIEK_FANOUT_LANDING_URL` so each child graph links back. Do not set the auto-open flag.
- Single-entry: do not open the parent page. Set `FANOUT_ID_ENV` on the child for filtered History and set `FABRIEK_FANOUT_AUTO_OPEN=1`; extend `graph.py` so this flag opens the child even when `FANOUT_ID_ENV` is present. Set `FABRIEK_FANOUT_LANDING_URL` so its header links back to the one-row page.

Nested repo orchestrators inherit the outer decision: pass `FANOUT_ID_ENV`, `FABRIEK_FANOUT_LANDING_URL`, and `FABRIEK_FANOUT_AUTO_OPEN` through unchanged; never recompute auto-open from the nested orchestrator's local entry count. `_child_env` uses `None` to preserve the inherited value and an explicit empty/False value to clear it, so a page-active top-level multi-entry run can suppress an inherited auto-open flag while `progress=None` does not strip the outer page's id, back link, or suppression.

For in-repo fanout, `len(plan.entries)` is known before execution. For cross-repo fanout, compute the same count from the manifest: each repo contributes one entry per declared `runs` item, or one default source when `runs` is absent. This is exact for the bundled loaders, which produce one fanout entry per flag value. Custom loaders that expand one item into several entries are outside the single-entry child-first guarantee; keep the parent page as the fallback for those runs. Pass an `auto_open` flag to `build_child_env` so cross-repo single-entry manifests use the same child-first behavior. Do not drop `FANOUT_ID_ENV` for single-entry runs; that empties the History filter.

Rejected alternative: always open the parent and also open the child for a single entry. That gives the operator two tabs for one run and contradicts the chosen single-entry behavior.

### 6. Child environment and port allocation

Extend `_child_env` with `fanout_id`, `landing_url`, and `auto_open`, and set:

- `FANOUT_ID_ENV` on every child when the parent page is active, so History and Analytics stay filtered.
- `FABRIEK_FANOUT_LANDING_URL` on every child when the parent page is active, so child graphs link back.
- `FABRIEK_FANOUT_REPO` and `FABRIEK_FANOUT_REPO_ID` as optional `repo`/`repo_id` arguments. `None` preserves the inherited value; set them only on the top-level in-repo path, so a nested repo child keeps the outer manifest alias instead of overwriting it with the directory basename.
- `FABRIEK_FANOUT_AUTO_OPEN=1` only for the single-entry child. Extend `graph.py` to auto-open when `FANOUT_ID_ENV` is absent or the auto-open flag is present.
- `--viz-port 0` on every child whenever the parent page is active, including cross-repo multi-entry. A child graph server picks an ephemeral port instead of colliding with the parent or sweeping listeners.

The entry-started callback records the actual child URL. The parent page's Live column uses that URL.

Rejected alternative: forward the parent port and rely on `_bind_server` falling back after `EADDRINUSE`. That works today but is accidental, can trigger the listener sweep, and makes the port assignment hard to test. Passing `0` is explicit.

### 7. Keepalive and shutdown

After all entries finish, the process must stay alive while the parent page is active, even when every entry failed or was skipped before reporting a viz URL. `_should_keep_alive` becomes `child-viz OR page-active`, so a nested repo orchestrator without a page keeps its document children alive for the outer parent. For `--no-viz`, no page exists and `_should_keep_alive` remains false, so the process returns without waiting. `_execute` currently only restores the SIGTERM handler; this plan adds child termination in its own `finally` so a KeyboardInterrupt during spawn or any exception cannot leave a child graph server behind. `_run_fanout` owns only the history-server shutdown in its `finally`. A ctrl+c, SIGTERM, exception, or normal return stops both layers.

For `--no-viz`, no server starts and the current final table remains the only index. For `--dry-run`, no server starts and the plan is printed as today. Update `docs/cli.md:66` and parser help at `fanout.py:1014-1016` and `repo_fanout.py:812-814` so they no longer say `--viz-port` is forwarded to every child; page-active children receive `0`. Rewrite `docs/cli.md:47-74,144-149,165,171-175` and `CHANGELOG.md:12` in place for in-repo landing pages, single-entry child-first behavior, one parent Analytics link, and no separate Stats page.

Rejected alternative: shut down the server as soon as every entry finishes. That would remove the page before the operator can inspect the completed runs.

### 8. Cross-repo parity

The cross-repo path already has a parent page. Update it only for the shared module and single-entry browser behavior:

- Import `FanoutProgress` and the shared startup helper.
- Map `ResolvedRepo` to `ProgressRepo` for progress rendering only; `execute_repos` keeps its own `ResolvedRepo` list for launch metadata.
- Count entries for the single-entry decision.
- Pass `auto_open=True` when the total entry count is one, so the child graph opens.
- Pass `--viz-port 0` to every child whenever the parent page is active, including multi-entry cross-repo; the parent keeps the requested port.
- Keep the existing multi-entry browser behavior otherwise.

Rejected alternative: leave cross-repo single-entry behavior alone. That would make the same one-entry invocation behave differently depending on whether it came from a manifest.

### 9. qa-e2e in-repo mode

Extend `qa-e2e.sh` with an `--in-repo` mode. It creates one temporary git repo with a committed mechanical pipeline and two plan files, writes no manifest, and runs bare `python -m fabriek --plan <a> --plan <b> --viz-port <port>` from that repo. It prints the parent Fanout URL, keeps the run alive for inspection, and asserts the parent page has two rows and no child tabs auto-opened. The default mode remains the existing two-repo cross-repo demo; the new mode is opt-in so both control paths can be exercised without duplicating the script.

Rejected alternative: replace the cross-repo demo with an in-repo demo. The cross-repo orchestration remains the larger integration path and must stay covered.

## Dead code to remove

No user-facing feature is removed. Only `FanoutProgress` and the history/browser helpers move out of `repo_fanout.py`. `RepoRun` and `RepoEntry` stay in `repo_fanout.py` because they carry `ResolvedRepo` and execution fields; moving them would pull engine types into a module that must stay stdlib-only.

The dev agent MUST run its own sweep for the moved symbols: grep for `FanoutProgress`, `_ProgressRow`, `STARTING`, `RUNNING`, `_parse_iso`, `_format_age`, `_utc_now`, `_start_history`, `_open_fanout_page`, `_start_fanout_browser`, and `new_fanout_id` across `src/`, `tests/`, `docs/`, and `qa-e2e.sh`; update every import and every test that constructs the old types. Do not move `RepoRun` or `RepoEntry`.

## Assumptions

- Verified: the user chose per-invocation scope, parent-page-only navigation, keep-until-ctrl+c, and all single-entry runs.
- Verified: `serve_history` already serves `FANOUT_PAGE` and `/fanout/<id>/data` when `fanout` is present - checked at `src/fabriek/viz/server.py:706`.
- Verified: `graph.py` auto-opens a child graph when `FANOUT_ID_ENV` is absent and links back when `FABRIEK_FANOUT_LANDING_URL` is set - checked at `src/fabriek/engine/graph.py:410-417`.
- Verified: `_shared_flags` forwards `--viz-port` only when `args.viz_port is not None`; otherwise children default to 8321 - checked at `src/fabriek/engine/fanout.py:1022-1031`. Page-active children receive `0` instead.
- Verified: a manifest with `runs` absent resolves exactly one default source through `resolve_default_entries` - checked at `src/fabriek/engine/fanout.py:223-236`; a real one-repo/one-entry manifest still proves the end-to-end behavior in the Verification plan.
- Unverified: a manifest with `runs` present always produces one fanout entry per declared item. The plan counts entries before execution and falls back to the parent page when a loader produces none; `tests/test_repo_fanout.py` covers a runs-present case.
- Unverified: `FanoutProgress` can be moved without changing the page payload shape. The Verification plan checks the snapshot keys and the page render.

## Tests

- `tests/test_fanout_progress.py` (new): repo placeholder, planned entry, started entry with URL, final entry, skipped entry, repo outcome, finish, snapshot summary, and age formatting.
- `tests/test_fanout.py`:
  - server starts before the first child and prints Fanout and Analytics URLs;
  - omitting `--viz-port` binds the in-repo parent on 8321;
  - progress moves to `running` after `repo_started` and reports `finished` before the keep-alive wait;
  - multi-entry opens the parent page and suppresses child auto-open;
  - single-entry does not open the parent, keeps `FANOUT_ID_ENV`, sets `FABRIEK_FANOUT_AUTO_OPEN=1`, and filtered History is non-empty;
  - nested repo orchestrators carrying `FABRIEK_FANOUT_PARENT_TOKEN` do not create a page, server, browser, or Fanout/Analytics line;
  - nested repo grandchildren inherit the outer `FANOUT_ID_ENV`, `FABRIEK_FANOUT_LANDING_URL`, `FABRIEK_FANOUT_AUTO_OPEN`, `FABRIEK_FANOUT_REPO`, and `FABRIEK_FANOUT_REPO_ID` unchanged, including a manifest alias that differs from the directory basename;
  - in-repo children carry `FABRIEK_FANOUT_REPO` and `FABRIEK_FANOUT_REPO_ID`, so Analytics shows the repository;
  - `FABRIEK_FANOUT_LANDING_URL` is present on children;
  - every page-active child receives `--viz-port 0`, including multi-entry cross-repo;
  - explicit in-repo `--viz-port 0` is preserved and the printed URL uses the bound ephemeral port;
  - `_execute` terminates its own children in `finally`; `_run_fanout` stops the history server;
  - a nested repo orchestrator without a page still keeps its document children alive for the outer parent;
  - all-failed and all-skipped runs keep the parent page alive until ctrl+c;
  - `repo_outcome` receives `SUCCESS`/`FAILURE`, not the integer exit code;
  - `--no-viz` and `--dry-run` start no server; `--no-viz` does not call `_wait_for_interrupt`;
  - ctrl+c and SIGTERM shut down the server and children;
  - a skipped worktree emits a skipped row without relying on a page error column.
- `tests/test_repo_fanout.py`: shared progress import, multi-entry regression, one-repo/one-entry manifest child-first behavior, runs-present manifest entry count, `build_child_env` parity, repo child argv `--viz-port 0` for page-active multi-entry runs, and the existing `flat_rows` `(orchestrator)` test kept with a separately constructed `RepoRun`.
- `tests/test_unit13_runs_viz.py`: the one-row snapshot served from `serve_history` and the `/fanout/<id>/data` route.
- `tests/test_cli.py`: graph auto-open with `FANOUT_ID_ENV` plus `FABRIEK_FANOUT_AUTO_OPEN=1`; add it to the targeted suite.
- `tests/test_qa_e2e.py`: `--in-repo --dry-run` builds one repo with two plan entries, no manifest, and the expected bare-fabriek invocation.
- `tests/test_fanout_js.py` and `tests/test_runs_layout.py` remain unchanged because the page assets do not change.

## Verification plan

Run from the implementation worktree.

1. Targeted suites: `pytest tests/test_fanout_progress.py tests/test_fanout.py tests/test_repo_fanout.py tests/test_unit13_runs_viz.py tests/test_cli.py -q`.
2. Full suite: `pytest -q`.
3. `python tools/build_viz_page.py --check` and the viz lint command from `frontend-development` if any asset or class changes; the plan expects no asset change.
4. Start a real in-repo run with two `--plan` entries. Confirm one `Fanout:` URL, one parent page, two rows, two Live links, and two child graph tabs only after clicking Live.
5. Start a real in-repo run with one entry. Confirm the child graph opens first, its header links back to the one-row landing page, and the landing page is reachable.
6. Start a one-repo/one-entry manifest. Confirm the same child-first behavior and the same back link.
7. Start a multi-repo manifest. Confirm the parent opens first and child tabs stay closed until clicked.
8. Press ctrl+c while entries are still running and after they finish. Confirm the parent page and child graphs stay available until ctrl+c, then all servers stop and no child process survives.
9. Run `tests/test_repo_ascii.py`, `python tools/check_no_em_dash.py`, and `git diff --check`.

## Out of scope

- A machine-wide dashboard or registry of every live run on the machine.
- A new page design, new Carbon components, or new CSS.
- Persisting or reopening a landing page after the parent process exits.
- Changing the cross-repo manifest schema or the nested execution model.
- Changing History or Stats aggregation.
- SSE for the parent page; the existing polling client stays.
- Cluster mode, auth, and remote run aggregation.

## Sequencing

1. Create `fanout_progress.py`, move the progress state, and update `repo_fanout.py` imports and tests.
2. Add the shared history-server helper and start it from both `_run_fanout` and `_run_repo_fanout`.
3. Feed in-repo progress events from `_execute`, add child env, and implement single versus multi browser behavior.
4. Add cross-repo single-entry parity and the child `--viz-port 0` path.
5. Add the in-repo and manifest verification runs, docs, and changelog.
6. Run the plan after approval with `fabriek --plan planning-docs/082-unified-fanout-landing-page.md`.

## Decisions (recorded ready)

1. One landing page per top-level fabriek invocation, never a machine-wide dashboard in this unit.
2. Reuse `FANOUT_PAGE` and `fanout.js`; add no new page or CSS.
3. Parent page opens for multi-entry runs; a single-entry run opens its child graph first and keeps the one-row page behind the back link.
4. The parent page, its Analytics/History link, and child graph servers stay alive until ctrl+c; there is no separate Stats page.
5. Every child of a page-active run gets `FANOUT_ID_ENV` for filtered History and `FABRIEK_FANOUT_LANDING_URL` for the back link.
6. Single-entry runs keep `FANOUT_ID_ENV` and set `FABRIEK_FANOUT_AUTO_OPEN=1`; `graph.py` opens the child when that flag is set even if the id is present.
7. Parent history server binds `args.viz_port` when set, including `0`, otherwise 8321; every child of a page-active run receives `--viz-port 0` and reports its actual URL through entry-started.
8. `FanoutProgress` becomes a shared stdlib-only engine module; `repo_fanout.py` and `fanout.py` both use it.
9. `_execute` feeds progress directly from its in-process child state; in-repo runs do not parse their own protocol lines.
10. `--no-viz` and `--dry-run` start no server and no browser.
11. Nested repo orchestrators carrying `FABRIEK_FANOUT_PARENT_TOKEN` never start their own page, server, or browser; only the outer parent owns the page.
12. `_execute` owns child termination in `finally`; `_run_fanout` owns only the history server. A page-active run stays alive until ctrl+c even when all entries failed or skipped.

## Review findings

Round 1 used two read-only reviewers with fresh context:

- Structure and coverage: session `ses_dbf7d1951ffe2De7thLuscE1BR`.
- Assumptions and blind spots: session `ses_dbf7d053affeJsA4HLDxMhcM3j`.

### Structure and coverage findings

- Critical: the in-repo `--viz-port` default is `None`, and `serve_history(None)` raises. Fixed: the plan binds `args.viz_port or 8321` and tests the no-flag path.
- Critical: the `ProgressRepo` change would break cross-repo spawning because `execute_repos` uses `progress.runs` for `pipeline`, `prefix`, and `runs`. Fixed: `RepoRun`/`RepoEntry` stay in `repo_fanout.py`; `execute_repos` keeps its own `ResolvedRepo` list and uses `ProgressRepo` only for display.
- Critical: nested repo children would start their own pages. Fixed: `_run_fanout` checks `PARENT_TOKEN_ENV` and skips the page, server, browser, and URL output when set; the outer parent owns the page.
- Important: single-entry runs would lose `FANOUT_ID_ENV`, emptying History and Stats. Fixed: always set `FANOUT_ID_ENV`; single-entry uses `FABRIEK_FANOUT_AUTO_OPEN=1` to open the child.
- Important: cross-repo multi-entry children kept the parent port. Fixed: every page-active child receives `--viz-port 0`; tests assert repo child argv.
- Important: keep-until-ctrl+c failed on all-skipped/all-failed runs. Fixed: keep-alive has a `has_page` path independent of child viz URLs; test added.
- Important: in-repo progress never called `repo_started`. Fixed: call it before planned entries and test the `running` state.
- Important: `finish` order relative to keep-alive was unspecified. Fixed: `finish` runs before the keep-alive wait, so the page reports `finished` while served.
- Minor: corrected the `FABRIEK_FANOUT_LANDING_URL` env name, the page column inventory (Analytics, no separate Stats page, no elapsed card), the stale docs/changelog claim, the skipped error-text claim, and the sweep list for the moved progress symbols.

### Assumptions and blind spots findings

- Critical: nested repo orchestrators would each open a page. Fixed by the `PARENT_TOKEN_ENV` guard and a dedicated test.
- Critical: the in-repo parent port was undefined and passed as `None`. Fixed by the 8321 default.
- Critical: single-entry runs lost `FANOUT_ID_ENV`, which would empty filtered History. Fixed by keeping the id and adding the auto-open flag.
- Critical: the shared progress model could not carry cross-repo launch metadata. Fixed by keeping execution repositories in `execute_repos` and limiting shared progress to `ProgressRepo(name, path)`.
- Important: cleanup ownership was ambiguous. Fixed: `_execute` terminates children in its own `finally`; `_run_fanout` stops the history server.
- Important: keep-alive dropped the page when no child had a viz URL. Fixed by the page-active keep-alive.
- Important: `--viz-port 0` was specified inconsistently. Fixed: all page-active children get `0`, including multi-entry cross-repo.
- Important: skipped error text had no progress field or page column. Fixed: the page shows the state only; the terminal row keeps the reason.
- Minor: docs/changelog contradictions, the nonexistent elapsed card, the missing progress test file, and the default-source assumption were corrected.

No finding was rejected without a recorded reason. Round 2 followed because round 1 contained Critical and Important findings.

### Round 2 findings

Structure and coverage: session `ses_dbf763d06ffetKI9s2U4I01PTS`. Assumptions and blind spots: session `ses_dbf763117ffeASa3RbuWiygFWL`.

- Critical: nested repo orchestrators could choose child auto-open from their own local entry count. Fixed: nested children inherit the outer `FANOUT_ID_ENV`, `FABRIEK_FANOUT_LANDING_URL`, and `FABRIEK_FANOUT_AUTO_OPEN` unchanged; a grandchild inheritance test was added.
- Critical: the shared progress module needed the outcome constants. Fixed: `ABORTED`, `FAILED`, `PASSED`, `SKIPPED`, `_ProgressRow`, `new_fanout_id`, `_parse_iso`, `_format_age`, and `_utc_now` move to `fanout_progress.py`; `fanout.py` re-exports the constants.
- Critical: `args.viz_port or 8321` turned an explicit `0` into 8321. Fixed: explicit `None` check preserves `0`; cross-repo ephemeral-port tests stay valid.
- Important: Files omitted the required `graph.py` auto-open branch and the `tests/test_cli.py` counterpart. Fixed: `graph.py` is a definite Modify entry and the CLI test is in Files, Tests, and Verification.
- Important: docs/help still said `--viz-port` is forwarded to every child and that the page opens for every fanout. Fixed: plan names `docs/cli.md:66,144-149,165,171-172`, parser help, and `CHANGELOG.md:12`; page-active children get `0`, and single-entry behavior is stated separately.
- Important: `--no-viz` keep-alive was incorrectly described as retained. Fixed: no page and no keep-alive for `--no-viz`; test asserts the process returns.
- Important: the `flat_rows` `(orchestrator)` test would lose its `RepoRun` construction. Fixed: keep a separately constructed `RepoRun` for that test.
- Important: in-repo children had no repo attribution. Fixed: set `FABRIEK_FANOUT_REPO` and `FABRIEK_FANOUT_REPO_ID`; tests assert both.
- Important: nested `_child_env` `None`/`False` semantics were unspecified. Fixed: `None`/`False` preserves inherited values; test covers inherited landing URL and auto-open.
- Important: helper location and monkeypatch targets were ambiguous. Fixed: helpers live in `fanout_progress.py`; `repo_fanout.py` keeps thin wrappers so existing monkeypatch tests keep working.
- Minor: the page has one Analytics link, not History and Stats; the parent page exists only for page-active runs; `_shared_flags` forwards the port only when set; a runs-present manifest entry count is Unverified and covered by a test.

No round 2 finding was rejected. Round 3 used two fresh reviewers:

- Structure and coverage: session `ses_dbf6abb62ffethHf82MbEr2AwR`.
- Assumptions and blind spots: session `ses_dbf6aafa9ffeUAo0edIjAd1J3j`.

### Round 3 structure findings

- Important: nested repo children would overwrite the manifest alias with the directory basename. Fixed: `FABRIEK_FANOUT_REPO`/`REPO_ID` are optional and preserve inherited values when unset; the top-level in-repo path sets them.
- Important: explicit parent `--viz-port 0` had no test. Fixed: a `tests/test_fanout.py` case asserts the history helper receives `0` and the printed URL uses the ephemeral bound port.
- Important: docs targets omitted `docs/cli.md:174-175` and the in-repo section at `47-74`. Fixed: the plan rewrites both.
- Important: helper wrappers versus monkeypatch seams were ambiguous. Fixed: helpers live in `fanout_progress.py`; `repo_fanout.py` keeps thin wrappers and uses them as the call path.
- Minor: added `STARTING`/`RUNNING` to the ownership list; made the no-`--no-viz` wait test explicit; clarified that the progress model is stdlib-only and the history helper lazy-imports viz; removed remaining Stats references.

### Round 3 assumptions findings

- Important: nested grandchildren lost repo attribution. Fixed by preserving inherited `FABRIEK_FANOUT_REPO`/`REPO_ID` through `None` arguments.
- Important: `_execute` did not currently terminate children in a `finally`. Fixed: the plan states this is new work and tests interrupt during spawn.
- Important: a page-only keep-alive rewrite could break nested no-page runs. Fixed: `_should_keep_alive` is child-viz OR page-active, with a nested no-page test.
- Important: `docs/cli.md:174-175` still claimed no single-repo landing page. Fixed by adding it to the rewrite range.
- Minor: remaining Stats references were removed; custom-loader expansion is documented as outside the single-entry guarantee; a single-entry run with no child viz opens the parent page; `repo_outcome` maps exit code 0/1 to `SUCCESS`/`FAILURE`; child Analytics links are scoped to the parent page; the in-repo docs section is included; the 8321 test uses a fake helper; `_start_history` keeps its two-value return; `None` means preserve and explicit unset means suppress; the Goal is scoped to page-active invocations.

No round 3 finding was rejected. The plan is ready for final checks and hand-over.

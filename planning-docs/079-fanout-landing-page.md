# Fanout landing page - Plan

> **Status: COMPLETED**

**Goal:** Give a live cross-repo fanout its own landing page at
`/fanout/<fanout_id>`, with one row per repo or source, live child graph
links, links into the filtered History and Stats views, and a terminal that
prints and opens that page when the fanout starts.

**Size:** Medium. One new page, one parent-side progress object, two new
child protocol lines, and small route and build changes. No database, schema,
or migration work.

**Tech stack:** Python engine (`repo_fanout.py`, `fanout.py`), viz HTTP
server (`viz/server.py`), authored and generated viz assets
(`src/fabriek/viz/assets/`, `tools/build_viz_page.py`), pytest, node-vm JS
tests, docs, and the `qa-e2e.sh` demo.

## Evidence

The parent fanout run starts the history server and prints only two links:

```text
Runs: http://127.0.0.1:<port>/history?fanout=<id>
Stats: http://127.0.0.1:<port>/stats?fanout=<id>
```

`_start_history` calls `serve_history(args.viz_port)` (`repo_fanout.py:523`),
and `serve_history` serves `RUNS_PAGE` at `/` in history mode
(`viz/server.py:457`, `serve_history` at `viz/server.py:659`). There is no
`/fanout` route. Opening `/` during a fanout therefore shows the historical
Runs page, not a live list of the repos in that fanout. The user reported
exactly that: "http://127.0.0.1:50194/ shows a load of fabriek history stats,
not a table of live runs".

The child prints `Live graph viz: <url>` when its viz server binds
(`src/fabriek/engine/graph.py:414`), and the repo child relays every
entry-child line prefixed `[<slug>]` (`fanout.py:520`), so the parent stream
does carry the slug and URL. The prefix is human log formatting, not a
machine protocol; parsing it would couple the parent to log text. The plan
adds a structured entry-started line instead. The child emits final entry
rows only at the end of its run (`fanout.py:_emit_repo_protocol` at :703). A
live page needs a planned-entry line before worktree creation and a
structured entry-started line when the viz URL appears.

Plan 077 explicitly chose the existing `/history` page over a dedicated page
(`planning-docs/077-cross-repo-fanout.md:21`, Design 8 at :185, Decision 6 at
:354). That decision is now superseded: the user asked for a dedicated page
after using the flat history view during a real fanout.

The existing pages supply the presentation pieces: `runs.html` has the
header, theme toggle, panel, metric, table, and badge patterns; `styles.css`
has `.runs-shell`, `.metric-card`, `.runs-table`, `.badge.status-*`, and
`.hdr-link`; and `tools/build_viz_page.py` already inlines authored assets
into generated page constants. Reusing those pieces avoids a new visual
language and new CSS.

## Files

**Create:** `planning-docs/079-fanout-landing-page.md` (this plan; it lives in
the main checkout and must be copied into the implementation worktree before
the plan-driven run).
**Create:** `qa-e2e.sh` (the real two-repo fanout demo; it is currently
untracked in the PR worktree and must be committed with this unit. Update its
header comment to name the fanout page alongside history and stats. Its
`usage()` function prints a fixed `sed` range, so update that range with the
comment; the help text is expected to change. The script's own echo lines stay
unchanged; the parent gains the `Fanout:` line described in Design 6).
**Create:** `tests/test_qa_e2e.py` (dry-run workspace and manifest coverage
for `qa-e2e.sh`; also currently untracked and must be committed).
**Create:** `src/fabriek/viz/assets/fanout.html` (the authored live fanout
page shell).
**Create:** `src/fabriek/viz/assets/fanout.js` (poll, render, links, theme).
**Create:** `tests/test_fanout_js.py` (node-vm behavior tests for fanout.js).
**Create:** `tests/test_fanout_layout.py` (static page shape and wireframe
fields).

**Baseline commit before slice 1:** the PR worktree already contains
uncommitted fixture-demo and keep-alive changes that are not part of this
unit's page diff: `docs/development.md`, `tests/smoke/viz_demo.py`, and
`tests/test_viz_demo.py`. Commit them, together with the currently untracked
`qa-e2e.sh` and `tests/test_qa_e2e.py` and the current keep-alive/flush edits
in `src/fabriek/engine/fanout.py`, `src/fabriek/engine/repo_fanout.py`, and
`tests/test_fanout.py`, as one baseline commit before slice 1. Slice 1 then
starts from a clean worktree. Do not use `git add -A` at the end of the unit.

**Modify:** `src/fabriek/engine/fanout.py` (add the planned-entry and
entry-started protocol prefixes, emit planned entries before worktree
creation, and emit entry-started when a child viz URL is captured).
**Modify:** `src/fabriek/engine/repo_fanout.py` (add `FanoutProgress` with
the `repo_started`/`entry_planned`/`entry_started`/`entry_final`/
`repo_outcome`/`finish` lifecycle, parse both new child lines, pass progress
to history, print the Fanout URL, auto-open it with `webbrowser.open`, and
keep the final table behavior). `build_child_env` already sets
`FABRIEK_FANOUT_ID`; no extra browser flag is needed.
**Modify:** `src/fabriek/engine/graph.py` (skip entry-child browser
auto-open when `FABRIEK_FANOUT_ID` is present; keep printing and serving the
child graph). The id is the cross-repo-only signal, separate from
`FABRIEK_FANOUT_TOKEN`, which normal single-repo fanout children also carry
and which `tests/conftest.py` sets for every test.
**Modify:** `src/fabriek/viz/server.py` (store optional progress, add
`/fanout` routes and redirects, add the header back-link replacement).
**Modify:** `src/fabriek/viz/assets/runs.html` (add the `<!--fanout-back-->`
marker).
**Modify:** `src/fabriek/viz/assets/stats.html` (add the `<!--fanout-back-->`
marker).
**Modify:** `tools/build_viz_page.py` (add `FANOUT_HTML`, `FANOUT_JS`,
`render_fanout_page`, and `FANOUT_PAGE` emission).
**Modify:** `src/fabriek/viz/page.py` (regenerated output; never hand-edit).
**Modify:** `tests/test_repo_fanout.py` (progress state, planned line,
snapshot, multiple-entry, crash, spawn failure, concurrent snapshot,
browser-open, and row tests).
**Modify:** `tests/test_fanout.py` (planned and entry-started protocol
emission, ordering before worktree creation, mixed-loader emission order,
capture of the child viz URL, and the `FABRIEK_FANOUT_ID` effect on
`graph.py`).
**Modify:** `tests/test_cli.py` (existing auto-open tests stay green because
`FABRIEK_FANOUT_ID` is separate from `FABRIEK_FANOUT_TOKEN`; add one test
that `FABRIEK_FANOUT_ID` suppresses the graph's auto-open while
`Live graph viz:` is still printed).
**Modify:** `tests/test_unit13_runs_viz.py` (fanout routes, redirects,
payload, wrong id, plain-server absence, marker links).
**Modify:** `tests/test_build_viz_page.py` (fanout page is generated and drift
is checked).
**Modify:** `tests/test_runs_layout.py` (fanout marker in runs and stats
sources; generated page contains the marker replacement path).
**Modify:** `docs/cli.md` (describe the Fanout link, the `/fanout/<id>`
page, the terminal `Fanout:` line, and the auto-open behavior).
**Modify:** `CHANGELOG.md` (Unreleased Added entry for the live fanout page
and its terminal auto-open).

**Read (context only):** `src/fabriek/viz/assets/runs.js` (theme helpers,
metric-card markup, table rendering, escaping).
**Read (context only):** `src/fabriek/viz/assets/stats.js` (metric and theme
patterns).
**Read (context only):** `frontend/viz-register.md` (only if a new class is
unavoidable).
**Read (context only):** `planning-docs/077-cross-repo-fanout.md` (the
superseded decision and the existing wireframes).

## Design

### 1. A dedicated live page, owned by the parent server

`serve_history` gains one optional argument:

```python
serve_history(port, runs_root=None, audit_dir=None, fanout=None)
```

When `fanout is None`, behavior is unchanged: `/` serves `RUNS_PAGE`, and
`/fanout` and `/fanout/<id>` are 404. When a `FanoutProgress` is supplied:

- `GET /` returns `302` with `Location: /fanout/<fanout_id>`.
- `GET /fanout` returns the same `302`.
- `GET /fanout/<fanout_id>` returns `200` with `FANOUT_PAGE`.
- `GET /fanout/<fanout_id>/data` returns `200` with the JSON snapshot.
- `GET /fanout/<any-other-id>` and `/fanout/<id>/data` with the wrong id
  return `404`.
- `/history`, `/history/data`, `/history/<run_id>`, `/stats`, and
  `/stats/data` keep their current routing and payloads; the live parent adds
  the back-link marker replacement from Design 8.

The page is live-only. It is not added to `fabriek report`, which has no
in-flight run to poll. A restarted parent gets a new fanout id and a new page.

Rejected: putting live rows on `/history`. The page needs a polling source,
live child links, and a distinct summary; overloading the historical list
would mix two data models and make the History filters ambiguous.

Rejected: serving the page from the child servers. The parent owns the
fanout-wide view and the manifest order; a child sees only its own repo.

### 2. `FanoutProgress` is a small thread-safe state object

Add `FanoutProgress` to `repo_fanout.py`. It is created from the resolved
repos before `_start_history`, so the server has a snapshot as soon as it
binds. It owns the same `RepoRun` and `RepoEntry` objects that the parent
already uses:

```python
class FanoutProgress:
    fanout_id: str
    runs: list[RepoRun]
    def __init__(self, fanout_id: str, repos: list[ResolvedRepo]) -> None
    def repo_started(self, repo: str) -> None
    def entry_planned(self, repo: str, payload: dict[str, str]) -> None
    def entry_started(self, repo: str, payload: dict[str, str]) -> None
    def entry_final(self, repo: str, payload: dict[str, str]) -> None
    def repo_outcome(self, repo: str, outcome: str) -> None
    def finish(self, exit_code: int, interrupted: bool) -> None
    def snapshot(self) -> dict[str, object]
```

The object exposes `fanout_id` for the route comparison and link builder, and
`runs` so `execute_repos` can attach the token to each existing `RepoRun`.
Every mutator takes an internal `threading.Lock`; `snapshot` takes the same
lock and returns plain dictionaries. The object has no repository, service,
or transport layer.

`FanoutProgress` owns a private, locked row store and is the only writer of
that store. `_pump_repo` still appends final `RepoEntry` objects to
`run.entries` for `flat_rows` and `render_summary`; it also reports the same
final line to `progress.entry_final` for the page snapshot. A poll therefore
never reads a list that the pump thread is mutating, and the terminal table
keeps every row it has today.

The initial state has one run per resolved repo in manifest order, with no
entries, `outcome=None`, and `started_at` set to the creation time. A snapshot
before any child line therefore has one row per repo with `source` equal to
`(resolving)` and `state` equal to `starting`. `FanoutProgress` builds these
pending rows itself; `flat_rows` stays final-only.

`execute_repos` takes an optional `progress` recorder. When present it uses
`progress.runs` (assigning each run its token), calls `repo_started` when it
spawns a child, passes `progress` to `_pump_repo`, and calls
`progress.repo_outcome` for every run whose pump ends without an outcome
(treated as `FAILURE`). The existing `OSError` branch that fails a repo before
starting a pump also calls `progress.repo_outcome(..., "FAILURE")`, so a spawn
failure replaces its placeholder with the same synthetic `(orchestrator)` row
the CLI shows. `_pump_repo` calls `repo_outcome` itself as soon as it parses
the repo outcome line, so the page reflects completion without waiting for
all repos. When `progress` is absent, behavior is unchanged so existing
direct tests keep working.

`_run_repo_fanout` calls `progress.finish(exit_code, interrupted)` immediately
after `execute_repos` returns and before it prints the table. The top-level
snapshot state therefore changes to `finished` when the run ends even if some
rows are `failed`.

### 3. Planned-entry protocol fills rows before the run finishes

Add the planned-entry protocol line to `fanout.py`:

```text
FABRIEK_FANOUT_PLANNED:<json>
```

The JSON object for one planned entry is:

```json
{"slug":"demo","label":"plan demo.md","branch":"loop/fanout/demo"}
```

`_emit_planned_protocol(plan)` emits one line per `FanoutPlanEntry` after
`plan_fanout` returns and before `create_worktree` is called. It only emits
when `PARENT_TOKEN_ENV` is set. The child still emits the existing final
`FABRIEK_FANOUT_ENTRY:` rows and the repo outcome line unchanged.

Planned rows live only in `FanoutProgress`'s private row store. They are not
inserted into `RepoRun.entries`, so a repo that crashes after planning still
produces the existing synthetic `(orchestrator)` row in the final CLI table.

The parent parses `FABRIEK_FANOUT_PLANNED:` in `_pump_repo` and calls
`progress.entry_planned`. The first planned line for a repo replaces that
repo's `(resolving)` placeholder with a real entry row in state `starting`;
each later planned line for the same repo appends in the child's emission
order. That order is registry order across loaders, then argument order within
one loader (`collect_fanout_entries` at `src/fabriek/engine/fanout.py:155`),
not the order of the manifest's `runs` list. The parent does not reorder
entries. The parent stamps `started_at` when it receives the planned line, so
Age is meaningful before the entry finishes. The later final
`FABRIEK_FANOUT_ENTRY:` line for the same slug updates that row with the final
outcome, viz URL, and finish time. If a final line arrives without a planned
line (older child or out-of-order defensive path), the parent still appends
the final `RepoEntry` to `run.entries` for the CLI table and adds a completed
row to the progress store. If a planned entry never receives a final line,
`repo_outcome` marks it `aborted` rather than leaving it `starting` forever.

The child also emits one entry-started line when a child viz server binds:

```text
FABRIEK_FANOUT_ENTRY_STARTED:<json>
```

The JSON object is `{"slug":"demo","viz_url":"http://127.0.0.1:50201"}`.
`consume_stream` gains an optional callback fired once when `extract_viz_url`
first matches; `_pump` emits the line only when `PARENT_TOKEN_ENV` is set. The
parent parses it in `_pump_repo` and calls `progress.entry_started`, which
sets that row to `running`, stores the live URL, and stamps `started_at` if it
is still blank. The page therefore has a live child link while the entry is
still running, not only after completion. If an entry-started line names an
unknown slug, `_pump_repo` prints a protocol notice and ignores it; the pump
must not raise or leave the repo without an outcome. `repo_started` sets the
top-level state to `running` but leaves a repo placeholder in `starting`
until a planned or entry-started line promotes it.

This gives the live page a row and intended branch within the first seconds of
a fanout, without pretending to know pipeline-step progress.

Rejected for this unit: per-step progress lines from the child. The child
already has a live graph per entry; duplicating stage state into the parent
would require a second event stream and a new state model. The fanout page
shows repo/entry state only.

### 4. Snapshot shape and row vocabulary

`snapshot()` returns:

```json
{
  "fanout_id": "20261203T163341Z-82300",
  "state": "running",
  "started_at": "2026-12-03T16:33:41+00:00",
  "finished_at": "",
  "interrupted": false,
  "summary": {
    "repos": 2,
    "runs": 2,
    "passed": 0,
    "failed": 0,
    "elapsed_seconds": 12
  },
  "rows": [
    {
      "repo": "alpha",
      "source": "demo",
      "branch": "loop/fanout/demo",
      "state": "starting",
      "age": "<1m",
      "live": ""
    }
  ]
}
```

Top-level `state` is `starting` before any repo starts, `running` after the
first child starts, and `finished` after `execute_repos` returns.

Row `state` is `starting`, `running`, `passed`, `failed`, `aborted`, or
`skipped`. The constants `PASSED`, `FAILED`, `ABORTED`, and `SKIPPED` keep
their current names in the engine; planned entries use a new `STARTING`
constant in `repo_fanout.py`, and an entry-started line uses a new `RUNNING`
constant. The snapshot lower-cases every engine state for display. The
snapshot maps `RepoEntry.viz_url` to the row key `live`; `flat_rows` keeps its
existing `viz` key for the CLI table.

`summary` is computed from the display rows, not from raw entries:
`summary.repos` counts manifest repos, `summary.runs` counts entry rows plus
synthetic `(orchestrator)` rows, and excludes `(resolving)` placeholders.
`summary.passed` counts `passed` rows; `summary.failed` counts `failed`,
`aborted`, and `skipped` rows, including a failed `(orchestrator)` row.
`summary.elapsed_seconds` runs from `started_at` to `finished_at`, or to now
while running.

`flat_rows` is unchanged and stays the final CLI table builder. `FanoutProgress`
has a private row builder for the pending snapshot: one `(resolving)` row per
repo with no entries and `outcome is None`; one row per planned or final entry;
and one synthetic `(orchestrator)` row when a repo finishes non-`SUCCESS`
without any entry. This avoids the current `flat_rows` behavior, which would
emit an `(orchestrator)` failure for the initial `outcome=None` state.

A repo that fails after planning entries keeps those rows and marks each
unresolved planned row `aborted`. A repo that fails before any planned entry
replaces its placeholder with the single `(orchestrator)` failed row.

### 5. Page layout

`FANOUT_HTML` reuses the existing shell and Carbon components:

```text
+--------------------------------------------------------------------------------+
| fabriek fanout      [Fanout]  [History]  [Stats]            [theme]             |
+--------------------------------------------------------------------------------+
| Fanout 20261203T163341Z-82300                    [RUNNING]                      |
| +-------------+ +-------------+ +-------------+ +-------------+                  |
| | Repos       | | Runs        | | Passed      | | Failed      |                  |
| | 2           | | 2           | | 0           | | 0           |                  |
| +-------------+ +-------------+ +-------------+ +-------------+                  |
|                                                                                |
| +----------------------------------------------------------------------------+ |
| | Repo       Source   Branch             State    Age  Live        History   | |
| | ---------- -------- ------------------ -------- ---- ----------- --------- | |
| | alpha      demo     loop/fanout/demo   starting <1m  -           [history] | |
| | beta       demo     loop/fanout/demo   starting <1m  -           [history] | |
| +----------------------------------------------------------------------------+ |
| Press ctrl+c in the terminal to stop the fanout and its live servers.          |
+--------------------------------------------------------------------------------+
```

The summary uses the existing `.aggregate-body`, `.metric-grid`, and
`.metric-card` markup, not `cds-tile`. The page root is `id="fanout-root"`.
The table uses `cds-table` with `class="runs-table"`, `cds-table-head`,
`cds-table-body`, and status badges. The page loads `ui-shell.min.js` and
`data-table.min.js` only; it does not load ECharts.

State badges map to existing classes, so no new `status-*` CSS is needed:

```text
starting, running  -> badge status-running
passed             -> badge status-success
failed, aborted    -> badge status-failed
skipped            -> badge status-interrupted
```

The `Fanout` nav entry is current and marked `aria-current="page"`. The
header `History` link is `/history?fanout=<id>`; the header `Stats` link is
`/stats?fanout=<id>`. `fanout.js` updates both hrefs once it knows the id.
A real entry row's `History` cell (`cds-table-cell`) adds `&q=<source>`; the
`(resolving)` row renders `-`, and the `(orchestrator)` row links to
`/history?fanout=<id>` without `q`, because no run record carries either
synthetic source. The `q`
filter is a case-insensitive substring match over repo, source, branch, and
subject, so the per-row link is a best-effort source filter rather than an
exact source filter. Exact source filtering remains out of scope.

The table patches rows in place. Real entry rows use a
`repo + "\u0000" + source` key; a placeholder row uses a stable
`repo + "\u0000(resolving)"` key. When the first planned line replaces a
placeholder, the renderer updates that existing `cds-table-row` in place,
including its source cell, and adopts the new key. New rows are inserted at
their index in the snapshot row array, not blindly appended, so the repo
placeholder order in the manifest survives a repo that is still resolving when
a later repo plans. Entry rows within a repo stay in child emission order.
Stale rows are removed. The renderer does not replace the table body on every
poll, so scroll position and a selection in an unchanged row survive a tick.

The Live cell is `-` until the entry-started line reports a viz URL. Once it
arrives, the cell becomes a link to that child graph and remains linked through
the final `passed` or `failed` state.

### 6. Navigation and user journeys

1. An operator runs `fabriek fanout <manifest>`. The terminal prints
   `Fanout: http://127.0.0.1:<port>/fanout/<id>` before the existing Runs and
   Stats links, and opens that Fanout URL in the default browser. The
   operator lands directly on the live page.
2. The page starts with one row per manifest repo in `(resolving)` state.
   As each child emits planned entries, those placeholders become real rows
   with source, branch, and `starting` state. The run then progresses to
   `passed` or `failed`; the summary updates.
3. `Live` in a row opens that entry's existing child graph in a new tab. It
   is `-` until the child reports its viz URL while the entry is running, then
   remains linked through completion. `History` opens the historical run list
   filtered to this fanout and source. `Stats` opens the per-repo aggregation
   filtered to this fanout.
4. When all repos finish, the page shows `finished` and keeps the final rows
   and links. The child live links stay available until the parent exits.
5. The History and Stats pages, when served by the live parent, show a
   `Fanout` header link back to `/fanout/<id>`. A plain `fabriek report`
   server has no progress object and shows no such link.
6. With `--no-viz` or `--dry-run`, no parent server starts and no page exists.
   The final CLI table remains the index. When the parent exits, the page is
   no longer reachable, exactly like the Runs and Stats pages.

`_run_repo_fanout` prints the Fanout URL, then calls
`_start_fanout_browser(url)`, which starts a daemon thread running
`_open_fanout_page(url)`. The helper checks the return value of
`webbrowser.open` and catches exceptions; if it returns false or raises, the
helper prints a notice naming the URL and the fanout continues. Opening on a
daemon thread means a blocking console browser cannot delay child spawn.
`--no-viz` and `--dry-run` never print the Fanout URL or open a browser.

Entry child graph pages must not auto-open during a cross-repo fanout, or one
child tab per entry steals focus from the landing page. The cross-repo parent
already sets `FABRIEK_FANOUT_ID` on each repo child; the repo child's
`_child_env` copies its environment into each entry child, so the id reaches
`graph.py`. `graph.py` skips its `webbrowser.open(url)` call when
`FABRIEK_FANOUT_ID` is present; it still prints `Live graph viz: <url>` and
serves the page, so the landing page's Live column remains the way in. A
normal single-repo fanout does not set the id, so its entry child keeps
today's auto-open behavior, including `fabriek --plan a --plan b`.

### 7. Polling and failure behavior

`fanout.js` extracts the id from `location.pathname` with
`^/fanout/([^/]+)/?$`, encodes it into the data URL, fetches immediately, and
then polls every 1000 ms while `state !== "finished"`. It stops on
`finished`, re-fetches once on `visibilitychange` when the tab becomes
visible, and keeps the last good rows visible on a transient fetch error while
showing a notice. It never uses `innerHTML` with unescaped server data.

No SSE. The child live page already uses SSE for pipeline events; the fanout
page has one small JSON snapshot per second and does not need a second event
transport.

### 8. Server marker links and the build

`runs.html` and `stats.html` get one marker in their header:

```html
<!--fanout-back-->
```

`_runs_page` and `_stats_page` replace it with
`<a class="hdr-link" href="/fanout/<id>">Fanout</a>` when `viz_fanout` is
present, and leave the comment untouched otherwise. A plain `fabriek report`
server therefore serves bytes identical to `RUNS_PAGE` and `STATS_PAGE`,
including the invisible marker comment. The marker remains after the build
because it is a plain HTML comment.

`tools/build_viz_page.py` adds `FANOUT_HTML`, `FANOUT_JS`, and
`render_fanout_page()`, following `render_runs_page()`: exactly one occurrence
of the theme link, style link, and fanout script marker; inline the theme and
styles; inline `fanout.js`; ASCII-encode the result. `render_page_module`
emits `FANOUT_PAGE` alongside `PAGE`, `RUNS_PAGE`, and `STATS_PAGE`.
`--check` covers it.

### 9. Styling and component reuse

No new CSS is planned. The page reuses `.runs-shell`, `.panel`, `.panel-h`,
`.aggregate-body`, `.metric-grid`, `.metric-card`, `.table-wrap`,
`.runs-table`, `.badge` status classes, `.mono`, `.empty`, and `.hdr-link`.
If implementation discovers a missing layout primitive, the developer must
add the smallest class, register it in `frontend/viz-register.md` with a
genuine Figma mapping or a written justification, and run the viz lint in the
same change. A new class with no call site is forbidden.

The theme toggle copies the existing `applyTheme` and `initialTheme` behavior
from `runs.js` (`runs.js:55-84`, click handler at :1053). The page uses the
same Carbon `cds-header`, `cds-header-name`, and
`cds-header-global-action` markup as `runs.html`.

## Assumptions

- Verified: `serve_history` currently serves `RUNS_PAGE` at `/` in history
  mode and has no fanout routes - `src/fabriek/viz/server.py:457`,
  `:659`.
- Verified: final parent entry rows are only available after a child
  finishes, but the child prints `Live graph viz: <url>` earlier
  (`src/fabriek/engine/graph.py:414`); the new entry-started line promotes
  that URL to a structured row while the run is live.
- Verified: `_pump_repo` already owns the line parser and can update a
  progress object without a new thread model -
  `src/fabriek/engine/repo_fanout.py:258`.
- Verified: `flat_rows` is the final-row builder; `FanoutProgress` owns the
  pending-row builder and does not change `flat_rows` -
  `src/fabriek/engine/repo_fanout.py:403`.
- Verified: `render_runs_page` establishes the exact inlining and ASCII
  pattern for a new page - `tools/build_viz_page.py:109`.
- Verified: `runs.html` already gives the page shell, theme toggle, and
  marker precedent - `src/fabriek/viz/assets/runs.html:1-42`.
- Verified: `qa-e2e.sh` starts a real two-repo fanout; the parent URLs are
  printed by `_run_repo_fanout`, not by the script. Both `qa-e2e.sh` and
  `tests/test_qa_e2e.py` are currently untracked in the PR worktree and must
  be committed in the first slice.
- Verified: the `q` History filter is a case-insensitive substring over repo,
  source, branch, and subject (`viz/runs_view.py:165-171`); the per-row
  `History` link is best-effort, not an exact source filter.
- Verified: `webbrowser.open` is the existing browser-opening primitive used
  by `tests/smoke/viz_demo.py:169-170` and `:380`,
  `src/fabriek/engine/graph.py:415`, and
  `src/fabriek/engine/claude_auth.py:280`; the parent can call it after
  `serve_history` binds, and `graph.py` already gates its own call on viz
  configuration.
- Verified: entry children run with `FABRIEK_FANOUT_TOKEN` set
  (`fanout.py:_child_env` at :477-487), so a token check would suppress
  auto-open for every normal single-repo fanout child too. The cross-repo
  parent also sets `FABRIEK_FANOUT_ID` in `repo_fanout.build_child_env` at
  :228; `_child_env` copies it into entry children. A normal single-repo
  fanout has no `FABRIEK_FANOUT_ID`, so `graph.py` can suppress only the
  cross-repo entry tabs. `tests/conftest.py:31-35` sets
  `FABRIEK_FANOUT_TOKEN` for every test but not the id, so existing auto-open
  tests stay valid.
- Unverified: keyed row patching preserves scroll position and selection in
  the actual browser DOM. Resolved by the explicit browser check in
  Verification: scroll mid-table, select text in an unchanged row, wait one
  poll interval, confirm both survive.
- Unverified: no new CSS class is needed. Resolved by the viz lint and the
  page screenshot check; any new class follows the register rule.
- Unverified: repos that deliberately store run state outside the parent
  runs root will not appear in the linked History or Stats views. Accepted
  and documented in `docs/cli.md`; the fanout page still shows their live
  rows and child links.

## Tests

`tests/test_repo_fanout.py`:
- `FanoutProgress` starts with one `(resolving)` row per repo in manifest
  order and top-level state `starting`; `repo_started` moves the top-level
  state to `running`.
- A planned line replaces the placeholder with a `starting` entry carrying
  slug, label, and branch; the summary runs count becomes one. The planned
  payload carries no worktree.
- A final entry line updates that same row to `passed` and a viz URL; no
  duplicate row appears, and the final CLI `FABRIEK_FANOUT_ENTRY:` protocol
  line still carries the worktree.
- Planned rows are not inserted into `RepoRun.entries`, so `flat_rows` keeps
  the existing synthetic `(orchestrator)` row for a repo that crashes after
  planning. The same final line appears once in the snapshot and once in the
  CLI row set.
- A failed repo with no entries produces one `(orchestrator)` failed row in
  the snapshot, including the `OSError` spawn-failure path that never starts a
  pump.
- A repo that fails after planned entries marks every unresolved planned row
  `aborted`.
- A second planned line for the same repo appends a second row rather than
  replacing the first; a mixed-loader repo keeps both rows in child emission
  order (registry order, then argument order within one loader), not the
  manifest `runs` order.
- An entry-started line promotes the matching planned row to `running`,
  stores the live URL, and stamps `started_at` when it was blank.
- An entry-started line with an unknown slug is ignored with a protocol
  notice and does not abort the pump.
- A final entry line with no planned line appends a completed row and a
  final `RepoEntry`, keeping the defensive out-of-order path working.
- A planned row and an entry-started row both show a non-empty age.
- `summary.failed` counts a synthetic `(orchestrator)` row as one failure.
- `finish` sets `finished`, `finished_at`, and an elapsed value.
- Concurrent mutator threads and a snapshot thread do not raise and every
  snapshot contains a complete row set; the lock is exercised rather than
  assumed.
- `_parse_planned_line` and `_parse_entry_started_line` accept valid JSON and
  reject malformed or non-object payloads without crashing the pump.
- `_run_repo_fanout` prints `Fanout: <url>` before the Runs and Stats lines
  and starts `_open_fanout_page` with the same URL when the history server
  starts; `--no-viz` and `--dry-run` call neither.
- `_open_fanout_page` prints the URL notice when `webbrowser.open` returns
  false and when it raises, and does not change the exit code.
- `_start_fanout_browser` runs `_open_fanout_page` on a daemon thread, so a
  blocking opener does not delay child spawn.
- A blocking `_open_fanout_page` test drives `_run_repo_fanout` and asserts
  `execute_repos` is entered before the opener returns; the same test asserts
  `serve_history` ran before the opener started. This pins the order that
  makes the daemon thread useful, not only the thread type.

`tests/test_cli.py`:
- `FABRIEK_FANOUT_ID=test-fanout` suppresses the graph's `webbrowser.open`
  call while `Live graph viz: <url>` is still printed.
- The existing auto-open tests remain green without changing
  `tests/conftest.py`, because `FABRIEK_FANOUT_ID` is separate from the
  autouse `FABRIEK_FANOUT_TOKEN` fixture.

`tests/test_fanout.py`:
- `_emit_planned_protocol` writes one `FABRIEK_FANOUT_PLANNED:` line per
  planned entry with slug, label, and branch, and writes nothing when the
  parent token is absent. The planned line has no worktree field.
- The final `FABRIEK_FANOUT_ENTRY:` line still carries the worktree.
- The entry-started callback fires once when `extract_viz_url` first matches
  and emits `FABRIEK_FANOUT_ENTRY_STARTED:` with the slug and URL only when
  the parent token is present.
- Planned and entry-started lines are ordered before the final entry line
  and the repo outcome line.
- Planned lines are emitted before `create_worktree`; the test records the
  `create_worktree` call and the protocol output and asserts the planned line
  comes first.
- `graph.py` skips `webbrowser.open` when `FABRIEK_FANOUT_ID` is present but
  still prints `Live graph viz: <url>`; a run without the id keeps the
  auto-open call. A run with only `FABRIEK_FANOUT_TOKEN` set still auto-opens,
  proving the normal single-repo fanout path is unchanged, including
  `fabriek --plan a --plan b`.

`tests/test_unit13_runs_viz.py`:
- With a fake progress object, `/` and `/fanout` return 302 to
  `/fanout/<id>`, `/fanout/<id>` returns 200 and contains `FANOUT_PAGE`
  markers, and `/fanout/<id>/data` returns the snapshot JSON.
- A wrong id returns 404 for both the page and data routes.
- A plain `serve_history(0)` keeps `/` on `RUNS_PAGE`, serves bytes identical
  to `RUNS_PAGE`, keeps the `<!--fanout-back-->` comment in the served bytes,
  and returns 404 for `/fanout/<id>`.
- `/history` and `/stats` include the replaced `Fanout` link when progress is
  present and retain the untouched comment when it is absent.

`tests/test_fanout_js.py`:
- Boot `fanout.js` in a node vm with a recording DOM and fetch stub.
- The first fetch runs without waiting for the poll interval.
- A second fetch occurs after 1000 ms while state is running; no fetch occurs
  after a finished payload.
- Visibility change triggers one refetch when hidden to visible.
- A transient fetch failure keeps the last good rows visible and shows the
  notice; the next successful poll clears the notice.
- Rows render repo, source, branch, state, age, Live, and History links;
  `Live` is omitted or `-` when empty; the header History link carries only
  `fanout`, a real entry row adds `q=<source>`, a `(resolving)` row shows
  `-`, and an `(orchestrator)` row links without `q`.
- State text maps to the existing badge classes: `starting`/`running` to
  `status-running`, `passed` to `status-success`, `failed`/`aborted` to
  `status-failed`, and `skipped` to `status-interrupted`.
- A second render reuses the existing row keyed by repo and source, updates
  its text, links, and badge class in place, and does not duplicate it.
- When repo 1 is still `(resolving)` and repo 2 has already planned, repo 1's
  first planned row replaces its placeholder in place without moving behind
  repo 2.
- Server strings containing HTML are escaped.

`tests/test_fanout_layout.py`:
- `FANOUT_PAGE` contains the header title, Fanout/History/Stats nav, summary
  metrics, table columns Repo/Source/Branch/State/Age/Live/History, the
  ctrl+c footer, and the Carbon ui-shell and data-table scripts.
- It contains no ECharts script and no inline style attributes.
- The generated page is ASCII.

`tests/test_build_viz_page.py`:
- `render_fanout_page()` returns a page containing `id="fanout-root"`.
- `render_page_module` emits `FANOUT_PAGE`.
- `--check` reports drift when the generated page is stale.

`tests/test_runs_layout.py`:
- `runs.html` and `stats.html` each contain exactly one `<!--fanout-back-->`
  marker.
- The generated history and stats pages retain the marker so server
  replacement has a target.

## Verification plan

- Run the targeted suites: `tests/test_repo_fanout.py`,
  `tests/test_fanout.py`, `tests/test_cli.py`,
  `tests/test_unit13_runs_viz.py`, `tests/test_fanout_js.py`,
  `tests/test_fanout_layout.py`, `tests/test_build_viz_page.py`,
  `tests/test_runs_layout.py`, and `tests/test_qa_e2e.py`.
- Run the full non-docker pytest gate.
- Run `python tools/build_viz_page.py --check`.
- Run `python tools/vendor_carbon_wc.py --check`.
- Run `node frontend/scripts/lint-figma-primitives.mjs --assets
  src/fabriek/viz/assets --register frontend/viz-register.md`.
- Run `python tools/check_no_em_dash.py` and `git diff --check`.
- Probe a fake-progress history server with real HTTP requests: `/` 302,
  `/fanout` 302, `/fanout/<id>` 200, `/fanout/<id>/data` JSON, wrong id 404,
  plain server `/fanout/<id>` 404, plain server `/` byte-equal to
  `RUNS_PAGE`, `/history?fanout=<id>` 200, `/stats?fanout=<id>` 200.
- Run `qa-e2e.sh` with Docker. Confirm the terminal prints the Fanout URL
  before Runs and Stats, the default browser opens only that landing page,
  the page shows two repos and two entries, each row reaches `passed`, Live
  opens the child graph in a new tab, History opens the filtered list, Stats
  opens the filtered aggregate view, and ctrl+c makes the page unreachable.
- In the browser, scroll the table mid-list, select text in an unchanged row,
  wait one poll interval, and confirm both the scroll position and the
  selection survive. Then switch tabs away and back and confirm one refetch.
- Open the page in light and dark themes at desktop and narrow widths; no
  horizontal overflow outside the table wrapper, no new CSS class without a
  register entry.

## Out of scope

- SSE or a second event stream for the fanout page. Polling is the transport.
- Per-step or per-node progress inside a child run. The child live graph is
  the detailed view.
- Persisting fanout progress or reopening a historical fanout page from
  `fabriek report`.
- Entry run ids and direct `/history/<run_id>` links from the fanout table.
  The History link is a filtered list because the child protocol does not
  carry a run id.
- Changes to `/history` or `/stats` aggregation, filtering, or metadata.
- Cluster mode, remote fanout, authentication, and multi-user coordination.
- Choosing a specific browser or suppressing the parent's automatic open.
  The platform default browser is used whenever the parent history server
  starts; entry child pages do not auto-open during a cross-repo fanout,
  while normal single-repo fanout children keep their current auto-open.
- Backfilling History or Stats rows for repos that use an external
  `state_dir` outside the parent runs root. The fanout page shows their live
  rows; the linked historical views follow existing discovery rules.
- New visual design, new CSS framework, or Carbon re-vendoring.

## Sequencing

Land in three reviewable slices from this plan.

Before slice 1, commit the current dirty baseline as its own commit: the
fixture demo in `docs/development.md`, `tests/smoke/viz_demo.py`, and
`tests/test_viz_demo.py`; the keep-alive and flush edits in
`src/fabriek/engine/fanout.py`, `src/fabriek/engine/repo_fanout.py`, and
`tests/test_fanout.py`; and the untracked `qa-e2e.sh` and
`tests/test_qa_e2e.py`. This leaves slice 1 on a clean worktree and keeps the
page diff out of the earlier demo changes.

1. Add the planned-entry and entry-started protocols, `FanoutProgress`,
   pending rows, and their engine tests.
2. Add the `/fanout` routes, generated `FANOUT_PAGE`, `fanout.html` and
   `fanout.js`, the build changes, the terminal Fanout URL and auto-open, and
   the route, JS, and parent URL tests.
3. Add the History and Stats back links, docs, changelog, and the
   end-to-end browser check, including the scroll and selection check.

Slice 2 depends on slice 1's snapshot shape. Slice 3 depends on slice 2's
page route.

This plan file lives in the main checkout. Copy it into the implementation
worktree before the plan-driven run so the child can read and stamp its own
copy, or pass the absolute path and accept that the main copy is stamped.
The recommended path is to copy it to
`/Users/luke/dev/work/dev-tooling/fanout-077-cross-repo-fanout/planning-docs/079-fanout-landing-page.md`
first.

Run through the repo's normal plan-driven loop after user approval:
`fabriek --plan planning-docs/079-fanout-landing-page.md`. This planning task
does not implement or commit the change.

## Decisions (recorded ready)

1. The live fanout view is a dedicated page at `/fanout/<fanout_id>`, not a
   mode of `/history`. This supersedes plan 077 Decision 6.
2. The parent history server serves the page while a fanout is live and keeps
   it available after all repos finish until the parent exits; `fabriek
   report` never exposes it.
3. The parent root redirects to the fanout page when progress exists, so
   opening the printed host root reaches the live view.
4. A small `FanoutProgress` object owns thread-safe row state; there is no
   new service layer or persistence.
5. Planned-entry lines are emitted before worktree creation so rows appear
   before a run finishes; there is no per-step progress protocol.
6. Final entry lines update the planned row by slug rather than appending a
   duplicate.
7. The snapshot exposes repo, source, branch, state, age, and live URL per
   row; the page builds History links from the fanout id and source slug.
8. The page polls every second and stops on `finished`; it does not use SSE.
9. The page reuses existing Carbon components and CSS classes; any new class
   requires a register entry and lint.
10. History and Stats get a Fanout back link only when served by a live
    parent with progress.
11. `--no-viz` and `--dry-run` keep their current no-server behavior.
12. `_run_repo_fanout` prints the Fanout URL before Runs and Stats and opens
    it in the default browser on a daemon thread; the script's own echo lines
    are unchanged, while the parent gains the Fanout line.
13. If the browser cannot be opened (false return or exception), the terminal
    keeps the URL and prints a notice; the fanout run continues.
14. Entry child graph pages do not auto-open during a cross-repo fanout, so
    the landing page remains the operator's tab; the child still prints and
    serves its Live graph URL. The cross-repo parent's `FABRIEK_FANOUT_ID` is
    the signal, so normal single-repo fanout children keep auto-open.

## Review findings (recorded ready)

### Round 1

Two fresh-context reviewers read this plan against the PR worktree.

Structure and coverage reviewer (`ses_dc33429daffe6eVIOvZ1IUVoGN`):

- Critical: `flat_rows(include_pending=True)` contradicted the existing
  orchestrator-row behavior for `outcome=None`, and `STARTING` did not exist.
  Fixed: `FanoutProgress` owns the pending row builder, `flat_rows` stays
  final-only, `STARTING` is added in `repo_fanout.py`, and tests cover
  initial, failed-before-entries, and failed-after-planned states.
- Important: `summary.failed` did not count a synthetic `(orchestrator)`
  row. Fixed: the summary counts display rows, including that row.
- Important: the new states had no badge classes. Fixed: the plan specifies
  the mapping to existing `status-*` classes and no new CSS.
- Important: `qa-e2e.sh` cannot print the parent URL; only the engine can.
  Fixed: `_run_repo_fanout` prints it, and the script is no longer listed as
  a modified file.
- Important: the child-side planned protocol had no test. Fixed:
  `tests/test_fanout.py` covers planned and entry-started emission.
- Important: a repo with multiple document sources had no row behavior.
  Fixed: the first planned line replaces the placeholder, later lines append,
  and a two-source test is required.
- Important: a planned entry with no final line was undefined. Fixed: a
  non-SUCCESS repo outcome marks every unresolved planned row `aborted`.
- Important: full-table re-rendering was assumed to preserve scroll and
  selection. Fixed: rows patch in place by repo and source, with a browser
  check.
- Minor: the snapshot key was inconsistent (`live` versus `viz`). Fixed:
  the snapshot maps `RepoEntry.viz_url` to `live`; `flat_rows` keeps `viz`.
- Minor: `.legend` was listed as reused but is undefined. Fixed: removed.
- Minor: the Evidence overstated when live links exist. Fixed: it now records
  the early `Live graph viz:` line and the new entry-started protocol.
- Minor: the planned payload carried an unused worktree. Fixed: removed.
- Minor: the fanout root marker test was undefined. Fixed:
  `id="fanout-root"` is the asserted marker.

Assumptions and blind-spots reviewer
(`ses_dc33429d7ffeDGdE7ziaOU4QFZ`):

- Critical: the page would have no live child link during a run because the
  plan wrongly claimed child viz URLs arrive only at completion. Fixed: the
  child emits `FABRIEK_FANOUT_ENTRY_STARTED:` when `extract_viz_url` first
  matches, the parent calls `FanoutProgress.entry_started`, and the row shows
  the live link while running.
- Important: failure transitions and the summary were underspecified.
  Fixed: `_pump_repo` reports the parsed repo outcome, `execute_repos`
  supplies a `FAILURE` fallback when a pump ends without one, unresolved
  planned rows become `aborted`, and the summary counts the synthetic row.
- Important: multi-source repos were undefined. Fixed as above.
- Minor: the `qa-e2e.sh` change was misdirected. Fixed as above.
- Minor: the no-new-CSS claim did not cover the new states. Fixed by the
  explicit badge mapping.
- Minor: the snapshot key was inconsistent. Fixed as above.
- Minor: planned rows would show an empty age. Fixed: the parent stamps
  `started_at` when it receives the planned line.

Round 1 had Critical and Important findings, so round 2 uses fresh-context
reviewers after these fixes.

### Round 2

Structure and coverage reviewer (`ses_dc32bf77bffeKzMazQxwwz2VZX`):

- Critical: stripping the `<!--fanout-back-->` marker on a plain server
  changed `RUNS_PAGE` bytes and broke the existing byte-equality test. Fixed:
  the server leaves the marker comment untouched when no progress object is
  present; the plain-server test asserts byte equality with `RUNS_PAGE` and
  the retained comment.
- Important: the `FanoutProgress` interface omitted `entry_started`, `runs`,
  `fanout_id`, and a `RUNNING` constant. Fixed: all are in the interface and
  state vocabulary; `repo_started` and `entry_started` transitions are
  explicit.
- Important: the keyed-row-patching claim had no browser proof. Fixed:
  Verification now scrolls mid-table, selects text in an unchanged row, waits
  one poll, and confirms both survive.
- Important: planned-entry tests still asserted a `worktree` field that the
  payload no longer carries. Fixed: planned tests assert slug, label, and
  branch; the final entry line keeps the worktree assertion.
- Important: planned rows could enter `RepoRun.entries` and change
  `flat_rows` on crash-after-planning. Fixed: planned rows live only in
  `FanoutProgress`; `_pump_repo` still appends final entries to
  `run.entries`, and a crash-after-planning test keeps the synthetic
  orchestrator row.
- Important: replacing a `(resolving)` placeholder changed its key and could
  reorder rows. Fixed: the renderer updates the placeholder `cds-table-row`
  in place and inserts new rows at their snapshot index; a JS test covers
  repo 1 resolving while repo 2 plans.
- Important: History links were undefined for the header and synthetic rows.
  Fixed: header History is `/history?fanout=<id>`; real entry rows add
  `q=<source>`; `(resolving)` renders `-`; `(orchestrator)` links without
  `q`; `q` substring behavior is documented.
- Minor: the patch description said `<tr>` although the table uses Carbon
  custom elements. Fixed: it names `cds-table-row` and `cds-table-cell`.
- Minor: the plan said "one new child protocol line" although it adds two.
  Fixed: Size says two.

Assumptions and blind-spots reviewer
(`ses_dc32bf76bffexevjJuF82eKfoe`):

- Important: the plan file lives in the main checkout while the code root is
  the PR worktree. Fixed: Files and Sequencing require copying the plan into
  the worktree before the plan-driven run; the recommended absolute target is
  recorded.
- Important: planned payload and test bullets disagreed. Fixed as above.
- Important: entry-started was not assigned to a sequencing slice. Fixed:
  slice 1 now includes the entry-started protocol and progress transition.
- Important: `qa-e2e.sh` and `tests/test_qa_e2e.py` were untracked and absent
  from Files. Fixed: both are Create entries and slice 1 commits them.
- Important: progress ownership between the pump thread and the snapshot was
  ambiguous. Fixed: `FanoutProgress` owns a private locked row store and is
  the only writer; final `RepoEntry` updates remain separate for `flat_rows`.
- Important: placeholder key reorder was undefined. Fixed as above.
- Important: synthetic History links were dead. Fixed as above.
- Important: the parent URL print was not tested. Fixed: `_run_repo_fanout`
  has a terminal-output and browser-open test in slice 2.
- Minor: header History cannot carry a source. Fixed: header link has no
  `q`; only real rows add it.
- Minor: `q` is a substring filter, not an exact source filter. Fixed:
  documented as best-effort and accepted in scope.
- Minor: unknown-slug and out-of-order protocol lines were undefined. Fixed:
  unknown entry-started is ignored with a notice; a final line without a
  planned line appends a completed row and keeps the final CLI entry.
- Minor: repos with an external `state_dir` do not appear in History/Stats.
  Fixed: documented as an accepted limitation, not claimed as merged.
- Minor: planned rows had empty age. Fixed in Round 1 and still tested.

After round 2 the user approved the plan subject to one change: the terminal
must point at the landing page and auto-open it. Design 6, Decisions 12-14,
Files, Out of scope, Tests, and Verification now record that requirement.

Round 2 had Critical and Important findings, so round 3 used fresh-context
reviewers.

### Round 3

Structure and coverage reviewer (`ses_dc3228abfffePhFcwxn4mvxlSR`):

- Critical: planned rows were said to append in manifest order, but
  `collect_fanout_entries` emits registry order across loaders, then argument
  order within one loader (`fanout.py:155`). Fixed: Design 3 and the
  two-source test now say child emission order and add a mixed-loader test;
  the snapshot's repo placeholders stay in manifest order.
- Important: the auto-open requirement was missing from Files. Fixed:
  `repo_fanout.py` lists `webbrowser.open`; `tests/test_repo_fanout.py` lists
  browser-open and failure tests.
- Important: "ordering before worktree creation" had no test. Fixed: the
  `tests/test_fanout.py` block records a `create_worktree` sentinel and
  asserts the planned line comes first.
- Important: the thread-safe `FanoutProgress` had no concurrent test. Fixed:
  a mutator/snapshot concurrency test is required.
- Minor: `repo_fanout.py:519` was the `_start_history` definition, not the
  `serve_history` call; the `runs.js` theme click handler is at :1053.
  Fixed both citations.
- Minor: Design 3 said "Add one protocol line" although the unit adds two.
  Fixed.
- Minor: transient fetch error retention had no JS test. Fixed: the JS test
  keeps the last good rows and shows and clears the notice.
- Minor: `qa-e2e.sh`'s header still says only history and stats. Fixed: Files
  requires updating its header comment and the `usage()` `sed` range together;
  the help text is expected to change, while the script's own echo lines do
  not (the parent gains the Fanout line).
- Minor: Decision 2 said the page is served only while running, while Design
  6 keeps it until the parent exits. Fixed: Decision 2 now matches Design 6.

Assumptions and blind-spots reviewer
(`ses_dc3228abeffeeCbsB95GJFB1GQ`):

- Critical: the plan claimed the parent could not associate the child's
  `Live graph viz:` line with an entry, but the repo child prefixes every
  entry line with `[<slug>]` (`fanout.py:520`) and the parent reads it. Fixed:
  Evidence now says the prefix is human log formatting, not a machine
  protocol, and keeps the structured entry-started line as a deliberate
  protocol improvement.
- Important: entry child graph pages also auto-open (`graph.py:415`), so a
  normal fanout would open one tab per entry and steal focus from the landing
  page. Fixed: `graph.py` skips its browser call when the cross-repo-only
  `FABRIEK_FANOUT_ID` is present, still prints and serves the child graph, and
  `tests/test_fanout.py` covers both the id and no-id paths. Round 4 replaced
  the initial `FABRIEK_FANOUT_TOKEN` condition because normal single-repo
  fanout children also carry that token.
- Important: the browser-open failure test did not pin the real signals.
  Fixed: Design 6 and the tests require handling both a false return and a
  raised exception, with the notice; the helper is tested directly.
- Important: a repo spawn `OSError` (`repo_fanout.py:331-341`) never starts a
  pump, so the page could keep a `(resolving)` row and a wrong summary.
  Fixed: the `OSError` branch calls `progress.repo_outcome(..., "FAILURE")`,
  and the spawn-failure test asserts the synthetic orchestrator row.
- Important: auto-open sat between server bind and `execute_repos`, so a
  blocking console browser could stall the fanout. Fixed: `_run_repo_fanout`
  calls `_start_fanout_browser`, which runs `_open_fanout_page` on a daemon
  thread after printing the URL.
- Minor: docs and changelog did not mention the terminal Fanout line or
  auto-open. Fixed: both Files entries now require it.
- Minor: Design 1 said `/history` and `/stats` keep their current behavior
  while Design 8 changes their HTML. Fixed: routing and payloads stay
  unchanged; the live parent adds the back link.
- Minor: the `repo_fanout.py` Files summary omitted the entry-started parse
  and progress lifecycle. Fixed: the summary lists the full lifecycle.

Round 3 still had Critical and Important findings. The plan skill's stop rule
would have stopped at three rounds; the user explicitly requested round 4, so
it was run and this plan is now on round 4, not handed over as final.

### Round 4

Round 4 was requested by the user after the round-3 handover.

Structure and coverage reviewer (`ses_dc3177279ffe6FNaph6iAVCAQ1`):

- Important: suppressing child auto-open on `FABRIEK_FANOUT_TOKEN` also
  disables it for the top-level single-repo multi-source path, including
  `fabriek --plan a --plan b`; no landing page replaces those tabs. Fixed:
  suppression now keys on the cross-repo-only `FABRIEK_FANOUT_ID`, which
  `repo_fanout.build_child_env` already sets at `repo_fanout.py:228`; normal
  single-repo fanout has no id.
- Minor: the `_child_env` citation pointed at `:347-348`. Fixed: `:477-487`.
- Minor: the `viz_demo.py:240` citation was a heartbeat, not
  `webbrowser.open`. Fixed: `:169-170` and `:380`.
- Minor: "qa-e2e.sh runtime output is unchanged" conflicted with the new
  parent `Fanout:` line. Fixed: the script's own echo lines are unchanged;
  the parent gains the Fanout line, and the help text changes with the header.
- Minor: the round-2 record said Design 5 named `cds-table-cell` while the
  body described the source cell. Fixed: Design 5 names the element.
- Minor: the round-3 stop-rule note was stale now that round 4 ran. Fixed:
  the record now says round 4 was explicitly requested and is the current
  round.

Assumptions and blind-spots reviewer
(`ses_dc3177278ffeIahNVnLzvuQrqI`):

- Important: suppressing child auto-open on `FABRIEK_FANOUT_TOKEN` would also
  suppress it for normal single-repo fanout children, including
  `fabriek --plan a --plan b`, leaving those runs with no browser tab at all.
  Fixed: `graph.py` suppresses only when the cross-repo-only
  `FABRIEK_FANOUT_ID` is present; `_child_env` copies that id to entry
  children; normal single-repo fanout does not set it. `tests/test_cli.py` and
  `tests/test_fanout.py` cover both paths.
- Important: `tests/conftest.py:31-35` sets `FABRIEK_FANOUT_TOKEN` for every
  test, and `tests/test_cli.py:248-249`, `:291-292`, `:310-311` assert
  `webbrowser.open`. A token-based suppression would fail the full gate and
  required edits to `tests/conftest.py`. Fixed by using the separate
  `FABRIEK_FANOUT_ID`; the plan lists `tests/test_cli.py` and explicitly
  leaves `tests/conftest.py` unchanged.
- Important: the daemon-thread requirement did not pin the call order.
  Fixed: the plan requires a test that blocks `_open_fanout_page`, drives
  `_run_repo_fanout`, and asserts `serve_history` ran before the opener and
  `execute_repos` was entered before the opener returned.
- Important: the PR worktree already had six modified tracked files and two
  untracked files, but the plan only committed the two untracked ones. Fixed:
  Files and Sequencing now require a baseline commit for the fixture demo
  (`docs/development.md`, `tests/smoke/viz_demo.py`,
  `tests/test_viz_demo.py`), the keep-alive/flush edits, and the qa-e2e files
  before slice 1.
- Minor: the Assumptions citations for `viz_demo.py` and `_child_env` were
  wrong. Fixed: `viz_demo.py:169-170` and `:380`; `_child_env` at `:477`.
- Minor: changing the qa-e2e header without its `usage()` `sed` range would
  drift `--help`. Fixed: Files requires updating both and states that help
  text changes while the script's own echo lines do not (the parent gains the
  Fanout line).

Round 4 returned no Critical findings. Both reviewers independently found the
same Important single-repo auto-open regression; it is fixed with the
cross-repo-only `FABRIEK_FANOUT_ID`. Every Minor finding is fixed. No fifth
review round was started because the user asked for round 4 specifically; the
plan is ready for the implementation decision.

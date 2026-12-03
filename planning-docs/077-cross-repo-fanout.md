# Cross-repo fanout - Plan

> **Status: COMPLETED**

**Goal:** Add `fabriek fanout <manifest>` so one command fans out across locally checked-out sibling repos, each repo running its own pipeline and document sources independently, and present the resulting runs in one flat, filterable run list with per-repo stats.

**Size:** Large. It adds a parent orchestrator and manifest format, a repo-to-parent status protocol, run metadata, worktree namespacing, and viz list and stats changes.

**Tech stack:** Python 3.12 stdlib engine and HTTP server, pydantic manifest validation, pytest, and the vendored Carbon Web Components viz assets built by `tools/build_viz_page.py`.

## Evidence

- Every run currently fans out only inside one repo: `src/fabriek/engine/cli.py:504-506` dispatches to `run_fanout`, and `src/fabriek/engine/fanout.py:567-609` resolves one repo root from the current directory, one pipeline, and one registry.
- Worktrees are named `fanout-<slug>` beside the repo (`src/fabriek/engine/fanout.py:195-233`). Two sibling repos with the same document slug would collide at the same parent directory.
- A flat in-process parent cannot safely load each repo's extensions. `_registry_for` loads extensions exactly once per process (`src/fabriek/engine/cli.py:148-158`), `Registry.add_tool` rejects a second registration of a tool name (`src/fabriek/engine/registry.py:198-224`), and extension modules are imported by module name, so same-named modules in different repos would collide in `sys.modules`.
- The AI-DLC loader resolves its default source from the relative `aidlc-docs` directory, and plan paths are checked against the current directory. Per-repo source resolution therefore belongs in a process whose working directory is that repo.
- The existing history page is already the flat run listing: `/history` and `/history/data` are served at `src/fabriek/viz/server.py:439-452`, filters are parsed at `:495-507`, and `list_payload` returns records plus metrics at `src/fabriek/viz/runs_view.py:128-151`.
- Run records have no repo, fanout, branch, or source-slug field (`src/fabriek/reporting/sources.py:177-194`); `record_summary` exposes thread, run dir, subject, timestamps, status, attempts, and verdicts (`src/fabriek/viz/runs_view.py:100-110`). Cross-repo list and stats views need explicit metadata, not path inference.
- Run status values are the existing history vocabulary (`success`, `failed`, `interrupted`, `running`, `unreadable`; `src/fabriek/reporting/sources.py:28`), which differs from the fanout table's `PASSED`, `FAILED`, `ABORTED`, `SKIPPED`. The viz keeps its existing vocabulary, including unreadable records in counts and rates.
- The unit-6 design already settled the presentation model: a flat run list whose cards carry repo name, git ref, state, age, step progress, and a per-run link, with per-repo aggregation in a separate reporting view (`aidlc-docs/construction/unit-6/functional-design/frontend-components.md`). FD-5 keeps aggregation off the landing list.
- User decisions in brainstorming: independent repo runs, not a matrix; manifest only, with an explicit path; call the feature `fanout`; nested execution with flat presentation; flat but filterable; extend `/history` rather than adding a dedicated fanout page; Carbon and existing viz components or patterns are mandatory.
- The viz Carbon baseline is hard: vendored entries are accordion, button, checkbox, code-snippet, copy-button, data-table, link, notification, tag, tile, and ui-shell (`tools/vendor_carbon_wc.py:43-58`). There is no vendored dropdown, multi-select, or date picker. Custom viz classes must be registered in `frontend/viz-register.md` and pass the viz lint.

## Files

**Create:**
- `src/fabriek/engine/repo_fanout.py` - strict manifest model and parser, per-repo child environment and argv construction, parent execution, repo-level table, and parent history-server startup.
- `src/fabriek/viz/assets/stats.html` - per-repo stats page using the existing page shell and filter patterns.
- `src/fabriek/viz/assets/stats.js` - stats filter handling, aggregate table, runs-over-time chart, and drill-down rendering.
- `tests/test_repo_fanout.py` - manifest validation, child argv, parent stream matching, aggregation, dry-run, and interrupt behavior.

**Modify:**
- `src/fabriek/engine/cli.py` - dispatch `fanout <manifest>` before `_runs_in_place()` (`main`, :464-509), make `_runs_in_place` (:454-461) honor the parent-orchestrator override before the `loop/` branch guard, and add the command to `_TOP_HELP` (:31-54).
- `src/fabriek/engine/fanout.py` - add `--worktree-prefix`; prefix worktree names with an unambiguous `@` separator in `plan_fanout` (:195-233); translate manifest run items through `registry.cli_option_owners` and the existing non-fanout-loader refusal after the repo registry is loaded; reject document paths outside the repo in manifest mode; add a shared branch-checkout/worktree preflight used by dry-run and `create_worktree` (:260-283); forward repo/fanout metadata in `_child_env` (:347-348); emit per-entry JSON rows and a repo outcome when a parent token is set; record entry start/finish times in `_execute` (:450-529).
- `src/fabriek/engine/companions.py` - make the existing strict `${VAR}` expansion helper public so the manifest uses exactly the companion expansion rules; no behavior change.
- `src/fabriek/engine/graph.py` - add optional fanout metadata keys to `LoopState` (:67-100) and populate them from the environment in the fresh-run initial state (:274-302). Resume leaves existing checkpoints untouched.
- `src/fabriek/reporting/sources.py` - add `RunRecord` properties for `fanout_id`, `fanout_repo`, `fanout_repo_id`, `fanout_branch`, and `fanout_slug`, read from `final`; older checkpoints return empty strings.
- `src/fabriek/reporting/metrics.py` - add pure per-repo aggregation keyed by stable repo id (all five existing status counts and rates, total wall time, and runs per day) beside `pure_metrics`; no HTTP or viz code.
- `src/fabriek/viz/runs_view.py` - extend `record_summary` with repo display name, stable repo id, fanout, branch, source, and current-step fields; add repo/fanout/search filtering to `list_payload`; add `stats_payload` that only serializes the reporting aggregation.
- `src/fabriek/viz/server.py` - parse the new list query parameters in `_runs_list` (:495-507), serve `/stats` and `/stats/data` beside the history routes (:435-466), and pass the stats page into `serve_history` (:626-637).
- `src/fabriek/viz/assets/runs.html` - add the Repo filter group, Fanout active-filter chip, search input, Stats header link, and the new table columns.
- `src/fabriek/viz/assets/runs.js` - render and compose the new filters, columns, and drill-down links; keep the existing status vocabulary and metrics rendering.
- `src/fabriek/viz/assets/styles.css` - only classes required by the new controls and columns, each registered; reuse existing filter, panel, table, badge, notice, and chart classes first.
- `src/fabriek/viz/page.py` - regenerated by `tools/build_viz_page.py`; never edited directly.
- `tools/build_viz_page.py` - inline `stats.html` and `stats.js` into the generated page module and extend drift checks.
- `frontend/viz-register.md` - register every new viz class or explicitly record that no new class is needed.
- `docs/cli.md` - document `fabriek fanout <manifest>`, the manifest schema, nested execution and the `loop/`-branch rule, `@`-separated worktree naming, branch-checkout conflicts and operator migration commands, exit codes, dry-run, Runs and Stats URLs, id-valued repo filters, and the explicit external `state_dir` discovery exclusion.
- `docs/pipeline.md` - state that fanout metadata is informational run state and that old runs have blank repo fields.
- `tests/test_fanout.py` - worktree-prefix planning, metadata forwarding, entry-row and repo-outcome emission, and unchanged single-repo behavior without a parent token.
- `tests/test_unit12_reporting.py` - metadata properties on old and new checkpoints, and per-repo aggregation numbers.
- `tests/test_unit13_runs_viz.py` - summary fields, list filters, stats payload, route query parsing, and invalid-filter responses.
- `tests/test_runs_js_filters.py` - repo/fanout/search filter composition and reset behavior.
- `tests/test_runs_layout.py` - new columns and stats link in the rendered runs markup.
- `tests/test_build_viz_page.py` - stats assets are inlined and generated drift is detected.

**Read (context only):**
- `planning-docs/067-fanout-cli-command.md`, `planning-docs/073-worktree-isolated-runs.md` - worktree, branch, token, and depth invariants.
- `planning-docs/076-companion-repo-mounts.md` - explicit declaration and strict path-validation precedent.
- `src/fabriek/engine/loaders.py` - loader flags, entry labels, and default-source resolution.
- `src/fabriek/engine/registry.py` - process-global tool-registration constraint.
- `src/fabriek/viz/assets/page.html`, `src/fabriek/viz/assets/page.js` - live-run link target and shared shell conventions.
- `aidlc-docs/construction/unit-6/functional-design/frontend-components.md` - run-card and per-repo reporting model.

## Design

### 1. Command and manifest

`fabriek fanout <path>` always takes an explicit manifest path. There is no default filename lookup, sibling discovery, or repeated `--repo`/`--plan` pairing. Bare `fabriek` keeps today's single-repo behavior.

```yaml
repos:
  api:
    path: ../api
    pipeline: fabriek/pipeline.yaml
    runs:
      - plan: planning-docs/042-auth.md
      - aidlc-unit: unit-7
  web:
    path: ../web
```

- Top-level keys: `repos` only. Repo keys are display names and worktree prefixes. Duplicate resolved repo paths and duplicate prefixes after `default_slug` normalization are rejected before any child starts.
- Repo keys: `path` required, `pipeline` optional (default `fabriek/pipeline.yaml`), `runs` optional. Unknown keys are rejected with pydantic `extra="forbid"`.
- `path` resolves relative to the manifest file, with the companions' strict `${VAR}` and `~` expansion. It must exist and be a git worktree root. An absolute path is allowed. The resolved path is also the stable repo identity used by Stats; the display key can change without merging unrelated repos.
- `pipeline` is repo-relative, must stay inside that repo, and must be tracked in that repo's base commit, preserving the existing re-rooting rule.
- Each `runs` item is a one-key mapping: the loader flag without `--`, and a scalar string value. Multiple items repeat the flag. A list value, an empty mapping, or multiple keys in one item is a usage error. Absent `runs` means the repo resolves its own default source; `runs: []` is rejected rather than silently meaning the default.
- The parent passes the items to the repo child as JSON in `FABRIEK_FANOUT_RUNS`; it does not translate them or know loader names. After loading its own registry, the repo child resolves each `--<key>` through `registry.cli_option_owners`, the existing dynamic map of option string to loader name (`src/fabriek/engine/registry.py:142`, `:188-194`). Unknown keys and orchestration options such as `base-ref`, `worktree-root`, and `max-attempts` have no loader owner and are usage errors, never forwarded. Valid items become `--<key> <value>` in declaration order. The repo child then calls the existing `build_fanout_parser(registry, argv)`: its `_refuse_non_capable` check sees those raw argv flags and rejects a loader without multi-value or `fanout_entries` support instead of silently falling back to the default source. `collect_fanout_entries` remains the only entry collector, so custom fanout-capable loaders work without a second plugin model.

Rejected: ordered pairing of repeated CLI flags (ambiguous), path-implied repos (surprising and still ambiguous for multiple plans), and auto-discovery (the companions design already rejected implicit host reads).

### 2. Nested execution

The parent spawns one stock `python -m fabriek` per repo with `cwd` set to that repo. Each repo child is today's single-repo fanout orchestrator: it loads that repo's extensions once, resolves sources in that repo's working directory, creates its worktrees, and spawns its own single-run children.

`FABRIEK_FANOUT_PARENT_TOKEN` is an explicit orchestrator override in `_runs_in_place`: `FABRIEK_FANOUT_TOKEN` still means run in place, but otherwise the parent token selects fanout even when the repo checkout is on a `loop/` branch. Without either token, the existing branch guard is unchanged. This is required because a manifest may legitimately name a repo currently checked out on a loop branch.

This is process isolation, not a new execution engine. A broken repo extension cannot poison another repo, and the parent never imports repo extension code.

Rejected: a flat parent over all entries (requires per-repo extension loading and working-directory mutation in one process), and a flat parent with a planning-only registry (same-named extension modules still collide and extension semantics change).

### 3. Child invocation and dry-run

For each repo the parent builds:

```text
FABRIEK_FANOUT_RUNS='[{"plan":"planning-docs/042-auth.md"}]' \
python -m fabriek <pipeline> --base-ref <ref> --worktree-prefix <repo-slug>
                  [--worktree-root <root>] [shared flags]
```

The JSON environment variable is omitted when `runs` is absent, so the repo resolves its default source. The repo child performs the loader-owned translation and validation defined in section 1 before planning any worktree.

`--max-attempts`, `--env`, `--no-viz`, and `--viz-port` follow the existing forwarding rules in `_shared_flags` (`src/fabriek/engine/fanout.py:642-653`). The pipeline positional precedes all optional flags. The parent removes `FABRIEK_FANOUT_TOKEN` from the repo child's environment so an inherited token can never turn the repo orchestrator into a single run, and sets the parent token described in section 5.

In manifest mode, every absolute document path in a collected entry's invocation must resolve inside that repo. This catches `plan` values that are absolute or escape through `..` before any worktree is created. The existing re-rooting then makes the child read and stamp the worktree's own copy. Two repos cannot silently share and modify one external plan file. Values that are not filesystem paths, such as `aidlc-unit: unit-7`, are unaffected.

Without `--dry-run`, all repo children start concurrently. With `--dry-run`, the parent starts no history server and runs each repo child sequentially with `--dry-run`, prefixing its output with the repo name. This validates loader-owned flags, fanout capability, and document containment and prints the real per-entry plan without creating worktrees. Dry-run returns 0 when every repo plan is valid and 2 when any repo reports a usage error.

### 4. Worktree and branch names

`plan_fanout` accepts an optional prefix. A cross-repo child names worktrees `<worktree-root>/fanout-<repo>@<slug>` and keeps branches at `loop/fanout/<slug>`. `@` is the separator because the existing `default_slug` never emits it in either a repo prefix or a document slug. The full path is therefore unambiguous even for cases such as repo `api` with source `unit-7` versus repo `api-unit` with source `7`. Single-repo runs pass no prefix and keep `fanout-<slug>` unchanged.

The default worktree root remains each repo's own parent, so the worktree has the same depth as the main checkout and pipeline-relative tooling paths keep resolving identically. The prefix is a slug produced by the existing `default_slug`; manifest validation rejects two repo keys that normalize to the same prefix so names remain readable. A user-supplied `--worktree-root` applies to every repo and has the same depth caveat it has today.

A shared preflight, used by both dry-run and `create_worktree`, parses `git worktree list --porcelain` to find where an entry branch is already checked out before attempting `git worktree add`. If the target path is absent and the branch is checked out anywhere, dry-run reports a usage error. During execution, the existing create-all-worktrees-first phase marks that entry `SKIPPED` before any child starts for it; other ready entries still proceed:

- At the legacy unprefixed `fanout-<slug>` path, the error names `git worktree move <legacy-path> <prefixed-path>` as the migration command and `git worktree remove <legacy-path>` as the discard alternative. After the operator moves it, normal reuse applies.
- At the repo root or any other worktree, including a checkout currently on `loop/fanout/<slug>`, the error names the actual path and instructs the operator to switch that checkout to another branch or remove that worktree before rerunning. The engine never switches, moves, or removes an existing checkout implicitly.

This general check covers arbitrarily named checkouts as well as the legacy-path migration; a repo on a nonmatching `loop/` branch orchestrates normally, while a matching entry branch gets the explicit operator procedure rather than a raw Git failure.

Rejected: nesting `<root>/<repo>/fanout-<slug>` (breaks the depth invariant), namespacing branch names (unnecessary because branches are per repo), a hyphen-only prefix (ambiguous when both parts contain hyphens), and automatic checkout migration (an existing checkout may contain operator work).

### 5. Repo-to-parent status protocol

The parent sets a fresh `FABRIEK_FANOUT_PARENT_TOKEN` per repo child. It does not set `FABRIEK_FANOUT_TOKEN`; that variable remains the single-run in-place guard. The parent token also selects orchestrator mode on a `loop/` branch as defined in section 2. `_child_env` removes the parent token and `FABRIEK_FANOUT_RUNS` before spawning single-run grandchildren, while retaining the informational metadata in section 6.

When the parent token is present, the repo child emits exact-prefix machine lines:

```text
FABRIEK_FANOUT_ENTRY:{"slug":"unit-7","label":"aidlc-unit unit-7","branch":"loop/fanout/unit-7","worktree":"../fanout-api@unit-7","viz_url":"http://127.0.0.1:8322","outcome":"PASSED","started_at":"...","finished_at":"..."}
FABRIEK_FANOUT_REPO_OUTCOME:<token>:SUCCESS
```

- Entry rows are emitted when the repo child's final rows are known. JSON is compact and ASCII-safe.
- The repo outcome is `SUCCESS` only when the repo's existing `aggregate_exit_code` is 0, otherwise `FAILURE`.
- The parent reuses the stream-pump approach but matches the new prefixes; it never scrapes the human table. A repo child that exits without its outcome is `FAILED`; entries without a final row are `ABORTED`.
- The parent synthesizes one `(orchestrator)` row only when a repo fails before reporting any entries. It does not invent document entries.

Rejected: nested human tables (ambiguous and not filterable), and reusing `FABRIEK_FANOUT_TOKEN` for the repo child (would select single-run mode).

### 6. Run metadata

The parent sets `FABRIEK_FANOUT_ID`, `FABRIEK_FANOUT_REPO`, and `FABRIEK_FANOUT_REPO_ID` on each repo child. `FABRIEK_FANOUT_REPO` is the manifest display key; `FABRIEK_FANOUT_REPO_ID` is the resolved absolute repo-root path. The repo child forwards those and adds `FABRIEK_FANOUT_BRANCH` and `FABRIEK_FANOUT_SLUG` for each single-run child. The fanout id is `<UTC timestamp>-<parent pid>`; it identifies one invocation, not a persistent project.

A fresh single run copies these five values into optional `LoopState` keys. `RunRecord` exposes them as empty strings for older checkpoints. There is no migration and no backfill. Resume does not rewrite them.

These fields are informational only: they do not participate in checkpoint selection, state-dir hashing, resume, or pipeline behavior. Stats groups by `fanout_repo_id`, not by the mutable display alias, and displays the newest run's `fanout_repo` label for each group. Renaming a manifest key therefore does not split a repo's history, and reusing that key for a different path does not merge two repos.

### 7. CLI output and exit codes

Child output is prefixed `[<repo>]`. The final CLI table is flat, in manifest order then repo entry order. It keeps fanout outcome vocabulary and the live viz URL; step progress stays in the viz, where checkpoint data already exists, rather than adding a second step-progress protocol.

```text
$ fabriek fanout ./fanout.yaml
[api]  planning 2 entries
[web]  planning 1 entry
[api]  ...child stream...
[web]  ...child stream...

Repo  Source     Branch                   State   Age   Viz
api   unit-7     loop/fanout/unit-7       PASSED  14m   http://127.0.0.1:8322
api   plan-auth  loop/fanout/plan-auth    FAILED  19m   http://127.0.0.1:8323
web   unit-3     loop/fanout/unit-3       PASSED  9m    http://127.0.0.1:8324

3 runs across 2 repos: 2 passed, 1 failed. Exit 1.
Runs: http://127.0.0.1:8321/history?fanout=20261203T120000Z-4210
Stats: http://127.0.0.1:8321/stats?fanout=20261203T120000Z-4210
```

Execution exit codes: 0 only when every entry passes, 1 for any failed/aborted entry or repo orchestrator failure, and 2 for manifest or invocation usage errors before execution. One ctrl+c follows the existing terminate-then-kill behavior across repo children. Nothing pushes, merges, or rebases.

### 8. Runs page: flat and filterable

The fanout list is the existing `/history` page, not a new `/fanout` page. Unless `--no-viz` is set, the parent starts `serve_history` before spawning repo children and prints a URL pre-filtered by fanout id. The returned server thread runs during execution; after the final table, the parent keeps it alive until the same ctrl+c that stops the run viz servers. `--no-viz` starts no parent server and prints no Runs or Stats URL, and dry-run never starts one. The existing `_bind_server` port fallback applies, so the parent and run viz servers can share the preferred starting port safely.

New query parameters:

- `repo`, repeatable, OR within the group. Each value is an exact `fanout_repo_id`, not a display alias; the reserved value `(unattributed)` selects records with no repo metadata. Values are not comma-split because filesystem paths may contain commas.
- `fanout`, one exact fanout id, shown as an active-filter chip with Clear.
- `q`, case-insensitive substring over repo display name, source, branch, and subject.

Groups compose with AND; existing `since`, `until`, and `status` behavior is unchanged. Repo checkboxes are populated from the returned records: each checkbox value is `repo_id`, while its visible label is the newest display alias (or `(unattributed)`). Active-filter text likewise displays the alias, while the underlying query and every handoff carry the id. Search is a plain input, and source/sort selectors use native controls because no Carbon dropdown is vendored. The State group exposes all five statuses, adding the previously missing `unreadable` checkbox so no existing record class is unfilterable.

The table adds Repo, Source, Branch, Step, and Age without removing any populated content. The new columns appear to the left of the existing Status, Subject, Thread, Started, Attempts, Verdicts, and Run dir columns; those seven existing columns remain in their current order and the detail view is unchanged. The ASCII wireframes below show only the new left-hand columns plus State for readability, not a replacement column set. State remains the existing run status (`success`, `failed`, `interrupted`, `running`, `unreadable`). Step is the first pending node for a running record, otherwise the latest attempt's terminal step, both already present on `RunRecord`. Repo, branch, and source are blank on old runs. Only the new columns are hidden when they have no values anywhere in the current result, so pre-fanout and single-repo views do not gain empty columns.

Every row links to `/history/<run_id>`, the existing detail view. While a run is live, its graph viz URL remains in the CLI table and in that run's own live server; the history server does not proxy live SSE.

Central discovery deliberately keeps the existing `discover(runs_root)` semantics: it reads direct children of the default global runs root. A pipeline with an explicit `state_dir` outside that root still runs, appears in the CLI table, and keeps its own live viz, but its history record is not merged into these central Runs and Stats pages. `docs/cli.md` states this exclusion; broadening discovery to arbitrary external stores is out of scope for this unit.

```text
+--------------------------------------------------------------------------------+
| fabriek runs                                      Stats   Current run   Theme  |
+--------------------------------------------------------------------------------+
| Filters                                                                        |
|   Repo    [x] api   [x] web   [x] docs                                         |
|   State   [x] running [x] success [x] failed [x] interrupted [x] unreadable     |
|   Since [2026-12-03]  Until [__________]   Search [____________]   [Reset]      |
|   Fanout  20261203T120000Z-4210                                       [Clear]  |
+--------------------------------------------------------------------------------+
| Runs   6 shown / 6 total                              Sort: newest first       |
| +------+-----------+------------------------+-------------+----------+-----+   |
| | Repo | Source    | Branch                 | State       | Step     | Age |   |
| +------+-----------+------------------------+-------------+----------+-----+   |
| | api  | unit-7    | loop/fanout/unit-7     | running     | dev      | 4m  |   |
| | web  | unit-3    | loop/fanout/unit-3     | running     | test     | 6m  |   |
| | api  | plan-auth | loop/fanout/plan-auth  | failed      | review   | 19m |   |
| | web  | plan-nav  | loop/fanout/plan-nav   | success     | qa       | 22m |   |
| | docs | unit-2    | loop/fanout/unit-2     | success     | done     | 31m |   |
| | api  | unit-6    | loop/fanout/unit-6     | interrupted | dev      | 44m |   |
| +------+-----------+------------------------+-------------+----------+-----+   |
| 2 running  2 success  1 failed  1 interrupted  0 unreadable  6 runs / 3 repos |
+--------------------------------------------------------------------------------+
```

Filtered view:

```text
+--------------------------------------------------------------------------------+
| Filters                                                                        |
|   Repo    [x] api   [ ] web   [ ] docs                                         |
|   State   [ ] running [ ] success [x] failed [ ] interrupted [ ] unreadable     |
|   Since [2026-12-03]  Until [__________]   Search [____________]   [Reset]      |
+--------------------------------------------------------------------------------+
| Runs   1 shown / 6 total    active: repo=<api-id>, status=failed     [Clear]    |
| +------+-----------+------------------------+--------+--------+-----+          |
| | Repo | Source    | Branch                 | State  | Step   | Age |          |
| +------+-----------+------------------------+--------+--------+-----+          |
| | api  | plan-auth | loop/fanout/plan-auth  | failed | review | 19m |          |
| +------+-----------+------------------------+--------+--------+-----+          |
| 1 failed                                              1 run across 1 repo        |
+--------------------------------------------------------------------------------+
```

Rejected: a repo-to-runs hierarchy (nested execution is an implementation detail), a separate fanout page (duplicates the table, filters, and detail view), and an interactive terminal UI.

### 9. Stats page

`/stats` is a peer of Runs, linked from its header. It answers per-repo trends over a time window; it is not a per-invocation dashboard and does not move per-repo cards onto the Runs page.

`fanout` and id-valued `repo` selections carry from Runs to Stats. Aggregation groups by `fanout_repo_id` (the resolved repo path) and displays the newest run's `fanout_repo` label. Each stats row includes that id, and its `view` link returns to `/history?repo=<urlencoded-repo-id>` with the window applied; `(unattributed)` uses the reserved filter value. Consequently an alias rename cannot make drill-down omit older records, and two paths reusing one alias cannot make it include the other repo. Runs without repo metadata form one `(unattributed)` group with an empty id so totals reconcile with the run list; no old data is hidden.

Aggregation lives in `reporting.metrics`: count, all five existing status counts and rates (`success`, `failed`, `interrupted`, `running`, `unreadable`) with the same all-records denominator as `_aggregate_loop`, total wall time from record timestamps, and runs per day. `stats_payload` only serializes those values. The chart uses the vendored ECharts bundle and existing chart-grid and legend patterns. The explicit-`state_dir` discovery exclusion in section 8 applies here too.

```text
+--------------------------------------------------------------------------------+
| fabriek stats                                       Runs    History    Theme   |
+--------------------------------------------------------------------------------+
| Filters                                                                        |
|   Repo    [x] api   [x] web   [ ] docs   [ ] (unattributed)                    |
|   Window  ( ) 7 d   (x) 30 d   ( ) 90 d   ( ) custom   From [____] To [____]   |
|   Fanout  all                                                [Reset]             |
+--------------------------------------------------------------------------------+
| Repo   Runs   Success   Failed   Interrupted   Running   Unreadable   Rate    |
| api    42     31        8        3             0         0            74%     |
| web    17     15        1        1             0         0            88%     |
| Each row also shows total wall time and a `view` drill-down link.              |
+--------------------------------------------------------------------------------+
| Runs over time                                                                   |
|   ECharts line chart, one series per repo, existing chart grid and legend        |
+--------------------------------------------------------------------------------+
| Drill-down                                                                       |
|   The same runs table as /history, filtered to the selected repo and window      |
+--------------------------------------------------------------------------------+
```

Rejected: computing aggregates in JavaScript or in the viz view model (the existing rule is that reporting owns metrics), and replacing the history aggregate panel (it remains for single-repo and global analysis).

### 10. Carbon and component reuse are mandatory

- Use vendored Carbon `cds-*` components and `--cds-*` tokens, the existing theme zones, and the persisted theme toggle. Carbon remains a hard dependency; there is no fallback skin.
- Reuse the existing page shell, `.panel`/`.panel-h`, filter rows, `cds-checkbox`, `cds-table`, status badges, notices, legends, metric cards, chart grid, and run-detail links. New custom CSS is limited to what those do not cover and must be registered in `frontend/viz-register.md`.
- Native date, search, and select inputs follow the existing history-filter precedent. Adding a Carbon component entry requires a deliberate, hash-reviewed `tools/vendor_carbon_wc.py` re-vendor; no ad hoc CDN import and no new CSS framework.
- Edit `src/fabriek/viz/assets/*`, regenerate `src/fabriek/viz/page.py` with `tools/build_viz_page.py`, and keep generated-file and vendor drift checks green.
- Keep `list_payload`, `detail_payload`, and `stats_payload` pure view models. Metrics come from `reporting.metrics`; no metric is recomputed in JavaScript.

### 11. Failure and compatibility rules

Manifest schema, duplicate normalized prefix, and path errors fail before any repo child starts. Loader-only run-key validation, document containment, pipeline tracking, and legacy-worktree conflicts are validated by each repo child before that repo creates any worktree or single-run child. Runtime failure or a usage error in one repo does not cancel other repos. Missing loader flags are reported by that repo's parser, with its output attributed to the repo.

Old checkpoints remain readable; new metadata keys are optional and informational. No schema constraint is tightened, so no stored-data deletion or recreation instruction is needed. Companion mounts, secrets handling, resume, sync-back, and the operator merge workflow are unchanged.

## Assumptions

- Verified: the parent can run from a non-repo directory because the new command dispatches before `_runs_in_place()` and never calls `resolve_repo_root` for itself (`src/fabriek/engine/cli.py:454-509`).
- Verified: preferred viz ports are not fixed; address-in-use rebinds to an OS-assigned free port (`src/fabriek/viz/server.py:592-620`).
- Verified: current-step display needs no new protocol because `RunRecord.pending` and `Attempt.terminal_step` already exist (`src/fabriek/reporting/sources.py:132-137`, `:193`, `:498-539`).
- Verified: run metadata can ride in checkpoint channel values; `RunRecord.final` already carries the initial state (`src/fabriek/reporting/sources.py:690-715`).
- Verified: no new Carbon entry is needed for the proposed controls (`tools/vendor_carbon_wc.py:43-58`; native inputs already used by `runs.html`).
- Verified: `unreadable` is an existing run status and existing aggregation gives every status a count and rate over all filtered records (`src/fabriek/reporting/sources.py:28`; `src/fabriek/reporting/metrics.py:450-508`).
- Verified: central history discovery sees direct children of one runs root only, so explicit external `state_dir` stores require the documented exclusion rather than a claim that they are merged (`src/fabriek/reporting/sources.py:73-81`; `src/fabriek/core/config.py:969-976`, `:1003-1004`).
- Verified: without the new parent-token override, a repo on a `loop/` branch would run in place (`src/fabriek/engine/cli.py:454-461`; `src/fabriek/engine/fanout.py:175-181`).
- Verified: `git worktree list --porcelain` reports each checkout path and its full branch ref, including the repo root, so the shared preflight can detect a branch held anywhere (local read-only probe, 2026-12-03).
- Unverified: none. The live two-repo dry-run and HTTP payload probes are in the Verification plan.

## Tests

- `tests/test_repo_fanout.py`: strict schema rejection cases; relative, absolute, `~`, and `${VAR}` paths; duplicate paths; duplicate normalized repo prefixes; non-repo paths; empty and multi-key run items; runs JSON passed without parent-side loader translation; default source when `runs` is absent; token scrubbing; per-repo prefixes; entry JSON and repo-outcome matching; crashed-repo synthetic row; exit codes 0/1/2; sequential dry-run; no worktree creation or history server during dry-run; parent history-server lifecycle with and without `--no-viz`.
- `tests/test_fanout.py`: default names remain `fanout-<slug>`; prefixed names become `fanout-<repo>@<slug>` at the same depth; repo `api`/source `unit-7` and repo `api-unit`/source `7` produce different paths; branches stay `loop/fanout/<slug>`; registry-owner translation rejects orchestration and unknown keys; a known option owned by the existing `_HalfLoader` is rejected by the existing non-fanout-capable path rather than selecting a default source; absolute or `..`-escaping plan sources are rejected before worktree creation; porcelain branch-checkout preflight covers the legacy unprefixed path, repo root, and an arbitrarily named worktree; metadata env reaches grandchildren while parent token and runs JSON are scrubbed; no parent token means no new machine lines; parent token selects orchestration on a nonmatching `loop/` branch and a matching entry branch produces the operator procedure.
- `tests/test_unit12_reporting.py`: old checkpoints return blank metadata; new checkpoints round-trip all five fields; per-repo counts, all five status rates, wall time, daily buckets, and `(unattributed)` totals match hand-built real checkpoint fixtures; grouping follows repo id across a display-alias rename and keeps equal aliases with different paths separate.
- `tests/test_unit13_runs_viz.py`: summary includes the new fields; id-valued repo/fanout/search filters compose with existing filters; repo checkboxes expose ids but display aliases; Stats view links carry the same id and window; rename and alias-reuse fixtures return exactly the aggregated records through both Stats and History filtering; `(unattributed)` selects blank metadata; invalid values return 400; unreadable records are included in filters and stats; step selection for running and terminal records; stats payload matches reporting aggregation; `/stats` serves the page and `/stats/data` applies repo and window filters.
- `tests/test_runs_js_filters.py`: OR within id-valued repo/state groups, AND across groups, aliases used only as labels, search over all four text fields, fanout chip clear, Reset, and deep-linked filters.
- `tests/test_runs_layout.py`: new headers and Stats link render; all seven existing column headers remain; empty new metadata columns are absent; row links target `/history/<run_id>`.
- `tests/test_build_viz_page.py`: stats HTML/JS are inlined and a hand edit to generated output fails `--check`.
- Existing fanout, viz, reporting, and ASCII suites remain green; no test mocks file I/O or pure functions.

## Verification plan

1. Run `pytest tests/test_repo_fanout.py tests/test_fanout.py tests/test_unit12_reporting.py tests/test_unit13_runs_viz.py tests/test_runs_js_filters.py tests/test_runs_layout.py tests/test_build_viz_page.py`, then the full suite.
2. Run `python tools/build_viz_page.py --check`, `python tools/vendor_carbon_wc.py --check`, and `node frontend/scripts/lint-figma-primitives.mjs --assets src/fabriek/viz/assets --register frontend/viz-register.md`.
3. Build two temporary sibling git repos from real test fixtures, each with its own tracked pipeline and plan docs, and a manifest one directory above them. Run `fabriek fanout <manifest> --dry-run` from outside any repo. Confirm each repo's own loader flags resolve, orchestration and known non-fanout-capable loader keys in `runs` are rejected, an external plan path is rejected, worktrees are `fanout-<repo>@<slug>` beside the correct repo, branches are `loop/fanout/<slug>`, and no worktree is created. Exercise the `api`/`unit-7` versus `api-unit`/`7` naming case. Repeat with one repo checked out on a nonmatching `loop/` branch and confirm it still orchestrates; check out an entry's exact branch at the repo root and at an arbitrary worktree and confirm dry-run names the actual checkout and operator procedure. Create a legacy `fanout-<slug>` worktree and confirm the move/remove instructions.
4. Execute the same manifest against a mechanical no-LLM test pipeline. Confirm independent repo outcomes, one flat table, correct aggregate exit code, and metadata present in each new run checkpoint. Interrupt a second execution and confirm repo children terminate and unfinished entries are `ABORTED`.
5. Serve the resulting run store and query `/history/data?repo=<urlencoded-repo-id>`, `/history/data?fanout=<id>`, `/history/data?q=<source>`, and `/stats/data?repo=<urlencoded-repo-id>&since=<start>`. Check the returned records and aggregates against the checkpoint fixtures, open `/history/<run_id>`, and verify the Runs-to-Stats-to-Runs id filter handoff. Repeat after changing only a repo display alias and after reusing that alias for a second path; drill-down record sets must still equal each id's aggregate.
6. Confirm a single-repo `fabriek --plan <doc>` run and a pre-change checkpoint render without repo columns or new machine lines.

## Out of scope

- Auto-discovering sibling repos or a default manifest location.
- Repeated `--repo` and document-flag pairing on the command line.
- Flat in-process multi-repo extension loading.
- `fabriek fanout status --repo ... --state ...` or any interactive terminal UI.
- Per-repo `.env` files, secrets, companions, concurrency caps, or dependency ordering between repos.
- Automatically mounting sibling repos as companions.
- Push, merge, rebase, landing automation, or cross-repo transactions.
- Cluster-mode submission and the unit-6 control-plane implementation.
- Backfilling repo metadata into old checkpoints.
- Merging explicit `state_dir` stores outside the default global runs root into central Runs or Stats discovery.
- Automatically switching, moving, or removing an existing checkout that holds an entry branch; the operator runs the reported git command.
- Re-vendoring additional Carbon components or replacing the history aggregate panel.

## Sequencing

Land in three reviewable slices from this one plan: (1) manifest, nested engine execution, status protocol, worktree prefix, and run metadata; (2) `/history` metadata fields, filters, columns, and links; (3) `/stats` aggregation, page, and drill-down. Slice 2 depends on slice 1's metadata; slice 3 depends on slice 2's filter model.

Run through the repo's normal plan-driven loop after user approval: `fabriek --plan planning-docs/077-cross-repo-fanout.md`. This planning task does not implement or commit the change.

## Decisions (recorded ready)

1. The feature is called `fanout`; the command is `fabriek fanout <manifest>`.
2. The unit of work is independent repo runs, not a repo-by-source matrix.
3. Repos and document sources are declared only in an explicitly named manifest; there is no discovery or repeated-flag pairing.
4. Execution is nested: one existing single-repo fanout orchestrator per repo, each in its own process and working directory.
5. Presentation is flat, not a repo-to-runs hierarchy.
6. The filterable list is the existing `/history` page extended with Repo and Fanout filters, not a dedicated fanout page.
7. Stats is a separate `/stats` peer view with per-repo aggregation and drill-down into the same Runs table.
8. Rows drill into the existing `/history/<run_id>` detail page; live per-run viz URLs stay in the CLI table and the child's live server.
9. The CLI keeps one non-interactive flat summary; a separate status-query command is excluded.
10. Cross-repo worktrees are flat siblings named `fanout-<repo>@<slug>`; `@` cannot occur in either normalized slug, so the boundary is unambiguous. Branches remain `loop/fanout/<slug>`.
11. The viz keeps existing run-status vocabulary; the CLI keeps fanout-outcome vocabulary.
12. Step progress is shown in the viz from existing checkpoint data, not through a new parent protocol.
13. Carbon and existing viz components or patterns are mandatory; new classes are registered and linted.
14. Filtering and aggregation reuse the existing pure reporting/view-model split; no metrics move into JavaScript.
15. Old runs need no migration; missing metadata renders blank and aggregates under `(unattributed)` in Stats.
16. Manifest run keys resolve through `registry.cli_option_owners`; orchestration and unknown keys are rejected, and the existing raw-argv refusal still rejects loaders that lack fanout support.
17. A repo child with the parent token orchestrates even on a `loop/` branch. An entry branch already checked out anywhere gets a loud operator procedure; single-run token behavior and the unmodified single-repo branch guard remain intact.
18. Repo display aliases are not statistical or filter identity: Runs and Stats select and group by the resolved repo-root path stored as `fanout_repo_id`, using aliases only as labels.
19. Existing Runs columns remain; new metadata columns are additive and hide only when empty. Unreadable records are included in filters and aggregation.
20. A branch already checked out at a legacy path, repo root, or arbitrary worktree requires an explicit operator switch, move, or remove command; the engine does not migrate checkouts.
21. Central Runs and Stats keep existing default-root discovery; explicit external `state_dir` stores are excluded and documented rather than silently claimed as merged.

## Review findings (recorded ready)

Round 1, structure and coverage:

1. Critical: a manifest repo on a `loop/` branch would run in place and emit no repo protocol. Fixed by the explicit parent-token orchestrator override in sections 2 and 5, with unit and live verification.
2. Important: distinct repo keys could normalize to one worktree prefix. Fixed by rejecting duplicate normalized prefixes before child startup and adding validation tests.

Round 1, assumptions and blind spots:

1. Critical: the plan omitted the existing `unreadable` status. Fixed in Evidence, Runs filters, Stats aggregation, wireframes, and tests; all five statuses use the existing all-records denominator.
2. Important: explicit external `state_dir` stores would not appear under single-root discovery. Fixed by making the exclusion explicit in sections 8, 9, Out of scope, and Decisions rather than claiming complete central discovery for those stores.
3. Important: the Runs wireframe omitted seven populated existing columns and Evidence omitted `run_dir`. Fixed by requiring every existing column to remain to the right of the additive columns and stating that the wireframe is only the new left-hand portion.
4. Important: existing unprefixed worktrees would make Git reject the same branch at a prefixed path. Fixed with a preflight conflict and explicit `git worktree move` or `git worktree remove` operator procedure; automatic migration is rejected.
5. Important: normalized repo-prefix collisions were also identified independently by this reviewer. Covered by the same validation and tests as structure finding 2.
6. Important: parent-side mechanical flag translation would accept orchestration options as manifest run keys and could silently select a default source. Fixed by passing runs JSON to the repo child and resolving keys through the loader-owned option registry before entry collection; round 2 tightened this further to preserve the existing non-fanout-loader refusal.
7. Important: grouping long-term Stats by display alias would split renamed repos and merge reused aliases. Fixed by storing resolved repo-root path as `fanout_repo_id`, grouping by it, and using the display key only as a label.
8. Important: an external plan path could be read and stamped outside every worktree by multiple repos. Fixed by requiring every absolute document path in manifest-mode entries to resolve inside its repo before worktree creation.

Round 2, structure and coverage:

1. Important: deriving accepted run keys from parser options would include a known loader that lacks fanout support, bypassing the existing raw-argv refusal and possibly selecting the default source. Fixed by resolving keys through `registry.cli_option_owners`, passing the resulting raw argv through `build_fanout_parser` and `_refuse_non_capable`, and adding the `_HalfLoader` case to tests and Verification.
2. Important: a hyphen-only repo/source boundary still allowed `api` plus `unit-7` and `api-unit` plus `7` to collide. Fixed by using `fanout-<repo>@<slug>`; `@` cannot occur in either normalized slug. Added the composed-path collision case to tests and Verification.

Round 2, assumptions and blind spots:

1. Important: the parent-token override did not handle an entry branch already checked out at the repo root or an arbitrary worktree. Fixed by generalizing the porcelain branch-checkout preflight beyond the legacy path, with explicit switch/move/remove operator instructions and repo-root/arbitrary-worktree tests.
2. Important: Stats grouped by repo id but filtered and drilled down by display alias, so rename and alias-reuse cases diverged. Fixed by making every repo checkbox, query value, Stats selection, and view link id-valued, with aliases used only as labels and rename/reuse coverage in tests and Verification.

Round 3, both reviewers:

- Structure and coverage: no remaining Critical or Important findings. The reviewer verified the registry-owned option/raw-argv refusal flow and unambiguous `@` naming against the code and their test/Verification coverage.
- Assumptions and blind spots: no remaining Critical or Important findings.
- Minor clarification applied after the clean review: branch-checkout conflicts are `SKIPPED` only for the affected entry during execution, while other ready entries proceed; dry-run reports a usage error.

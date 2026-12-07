# Fanout running-step display - Plan

> **Status: APPROVED**

**Goal:** When a fanout entry is `running`, its step cell shows the pipeline step that is running instead of the word `running`. Every other state (`starting`, `passed`, `failed`, `aborted`, `skipped`) keeps its current text and badge class, and the column is headed `Step`.

**Size:** Small to medium. About 80 production lines across six source files plus the regenerated page module, and about 180 test lines. Effort is roughly half a day including tests. The visible change is small; the work is carrying the step from the running pipeline child to the landing page. No new module, dependency, service, migration, secret, or probe.

**Tech stack:** Python 3.12 standard library, vanilla JavaScript asset, pytest, Node `vm` for the asset test, Carbon web components. No new CSS or utility classes.

## Evidence

- The only step table header is `src/fabriek/viz/assets/fanout.html:62`; `tests/test_fanout_layout.py:47` pins the seven labels, now including `Step`.
- `src/fabriek/viz/assets/fanout.js:146-152` renders the State cell from `row.state` alone: one `span`, class from `stateClass`, text from `asText(state)`. `updateRow` passes only `row.state` at `fanout.js:173-186`. `stateClass` maps `passed` to success, `failed` and `aborted` to failed, `skipped` to interrupted, and every other value (including `running`) to `badge status-running` (`fanout.js:72-80`).
- The live payload is exactly `engine.fanout_progress.FanoutProgress.snapshot()`: `src/fabriek/viz/server.py:525` calls `ViewReadModel.fanout_data()`, which is a passthrough at `src/fabriek/core/view/read_model.py:124-133`. The rows are built at `fanout_progress.py:234-241` with keys `repo`, `source`, `branch`, `state`, `age`, `live`; there is no step.
- The shared entry entity is `src/fabriek/core/fanout/model.py:49-57`; it has no step field. `start` sets `RUNNING`, `finish` (`:68-78`) and `abort` (`:80-84`) set terminal state, and `to_view_row` (`:86-96`) is the entity's row contract. This is a different class from the document-source `FanoutEntry` in `src/fabriek/engine/fanout.py`; do not confuse them. `to_view_row` also supplies the core `Fanout.snapshot` rows (`model.py:236-252`) that the test-only `ViewReadModel.fanout_page()` path reads; production wires the live route to the engine `FanoutProgress` dict snapshot. Adding `step` there changes that second, non-live row payload additively.
- The core aggregate's own `Fanout.entry_final` (`model.py:179-184`) assigns `target.state`, branch, viz URL, and finish time directly instead of calling `finish`, so it must clear the step explicitly once `to_view_row` carries it.
- The running pipeline child already sees every node start: `src/fabriek/engine/graph.py:554-568` translates `graph.stream(..., stream_mode=["tasks", "updates"])` events and calls `watch.start(event["node"])` on `node_started`. The graph also contains internal nodes `bump` (`graph.py:196`) and `success` (`graph.py:198`), so a raw node name is not enough; `tests/test_graph.py:440-441` shows `success` in the started list while configured steps are `dev`, `check`, `review`, `qa`, `commit`.
- Fanout children already carry a token and slug: `_child_env` sets `FANOUT_SLUG_ENV` and `TOKEN_ENV` (`src/fabriek/engine/fanout.py:553-588`). The module docstring (`fanout.py:13-21`) establishes the token-bound machine-line protocol, and the constants live at `fanout.py:55-69`.
- The single-repo parent consumes child lines in `consume_stream` (`fanout.py:612-637`) from `_pump` (`fanout.py:664-696`). `_pump` already receives the entry token and the optional local `FanoutProgress`, and already re-emits `ENTRY_STARTED` to a cross-repo parent through `_emit_entry_started` (`fanout.py:651-661`).
- The cross-repo parent parses repo-child lines in `_parse_entry_line`, `_parse_planned_line`, and `_parse_entry_started_line` (`src/fabriek/engine/repo_fanout.py:301-340`), then drives the same `FanoutProgress` in `_pump_repo` (`repo_fanout.py:343-392`). `build_child_env` swaps `TOKEN_ENV` for `PARENT_TOKEN_ENV` (`repo_fanout.py:275-299`), so a repo child must re-emit child facts under its parent token.
- The landing page exists only when viz is active and the process is not itself a repo child: `page_active = (not args.no_viz and not args.dry_run and PARENT_TOKEN_ENV not in os.environ)` (`fanout.py:1075-1076`). A repo child is therefore viz-enabled but page-less and receives no local `progress`; it must forward step lines to the top-level parent. A `--no-viz` child takes the `graph.invoke` path with no node events (`graph.py:593-594`), but there is no page to display a step on. The feature is therefore complete on the existing stream path.
- The progress store is stdlib-only by design; adding a reporting import would couple it to run discovery. `entry_final` assigns `entry.state` directly rather than calling `finish` (`fanout_progress.py:155-183`), so any step-clearing contract must account for that path.

## Files

**Create:**

- `planning-docs/090-fanout-running-step-display.md` - this plan.

**Modify:**

- `src/fabriek/core/fanout/model.py` - add `FanoutEntry.step`, `mark_step`, clear it in `finish`, `abort`, and the aggregate `Fanout.entry_final`, and include it in `to_view_row`.
- `src/fabriek/engine/fanout_progress.py` - add `entry_step`, clear the step in `entry_final`, and add `step` to the snapshot row only while the entry is `RUNNING`.
- `src/fabriek/engine/fanout.py` - add `STEP_PREFIX`, `emit_step`, `_emit_entry_step`, and `parse_step_line`; add an `on_step` callback to `consume_stream`; wire `_pump` to update progress and re-emit the step to a parent.
- `src/fabriek/engine/graph.py` - import `emit_step` and call it on `node_started` only for configured step names.
- `src/fabriek/engine/repo_fanout.py` - import `parse_step_line` only (not `STEP_PREFIX`); parse step lines in `_pump_repo` and call `progress.entry_step`.
- `src/fabriek/viz/assets/fanout.js` - pass `row.step` into `setStateCell` and use it as the cell text only when the state is `running`.
- `src/fabriek/viz/page.py` - regenerate from the assets with `python tools/build_viz_page.py`; never hand-edit.
- `tests/test_core_fanout.py` - step field, `mark_step`, clearing on terminal transitions and aggregate `entry_final`, `to_view_row`.
- `tests/test_fanout_progress.py` - `entry_step` for known and unknown entries, ignored before `entry_started`, and hidden after a terminal outcome.
- `tests/test_fanout.py` - `emit_step` env gate, `parse_step_line` binding and validation, `consume_stream` step callback, and `_pump` progress/re-emission, including `progress=None` with a parent token.
- `tests/test_repo_fanout.py` - a `_pump_repo` step line reaches `progress.entry_step`; unbound and wrong-token lines are ignored.
- `tests/test_graph.py` - a stream run emits step lines for configured steps only; a retry run exercises `bump` and still emits no `bump` or `success` step line.
- `tests/test_fanout_js.py` - running with a step shows the step, running without one shows `running`, and non-running states ignore a stale step.

**Delete:**

- None.

**Read (context only):**

- `src/fabriek/viz/assets/fanout.html` - the header text changed from `State` to `Step`; the badge stays unchanged.
- `tests/test_fanout_layout.py` - pins the seven headers, including `Step`.
- `tests/test_build_viz_page.py` - the generated-page check and ASCII gate.
- `tests/test_unit13_runs_viz.py` - `_FakeProgress.snapshot` (`:575-586`) models a subset of the live row shape and asserts nothing about exact keys; it needs no change.
- `frontend/viz-register.md` - no new class is introduced, so no registration change.
- `planning-docs/079-fanout-landing-page.md` - the existing protocol and landing-page contract; historical, not edited.

## Design

1. **Step belongs to the entry.** Add `step: str = ""` to the core `FanoutEntry` dataclass and a `mark_step(step: str) -> bool` method. `mark_step` records a non-empty step only while `state is RUNNING` and returns whether it recorded. `finish`, `abort`, and the aggregate `Fanout.entry_final` clear the step. This keeps the entity's row contract truthful: `to_view_row` includes `"step"`, which is empty unless the entry is running. The core `Fanout.snapshot` rows that the test-only `ViewReadModel.fanout_page()` path reads therefore gain the key additively; `tests/test_core_view.py` and `tests/test_unit7_pbt.py` read specific fields and do not assert an exact key set. Rejected: a parallel `dict[(repo, slug)]` in the progress store; the step describes the entry and the coding standards put behaviour on entities first. Rejected: allowing `STARTING` to hold a step; no UI shows it, and it would give the core and live row contracts two different step semantics.

2. **Emit one token-bound line at each configured step start.** Add `STEP_PREFIX = "FABRIEK_FANOUT_STEP:"` beside the existing protocol prefixes. Add `emit_step(step: str) -> None`, which reads `TOKEN_ENV` and `FANOUT_SLUG_ENV` and prints `STEP_PREFIX<token>:{"slug":"...","step":"..."}` with compact JSON, or does nothing when either value is missing. In `graph.py`, precompute `{s.name for s in cfg.steps}` once before the stream loop and, inside the existing `node_started` branch, call `emit_step(event["node"])` only when the node is in that set. This excludes `bump`, `success`, and any other internal node. Rejected: emitting from `stages.py` human log lines; they are free text, occur after the node starts, and are not a protocol. Rejected: a new endpoint on each child viz server; the parent would need to poll or subscribe, adding a race and a second data path.

3. **One prefix, two emitters.** `emit_step` is the env-driven child emitter imported by `graph.py`. `_emit_entry_step(slug: str, step: str, token: str)` is the explicit forwarder used by `_pump`, mirrors `_emit_entry_started`, and no-ops when the token is empty. Both print the same `STEP_PREFIX` shape, so there is exactly one line format. Rejected: a separate `ENTRY_STEP_PREFIX`; the payload is identical and a second prefix adds a parser and a test for no benefit.

4. **Parse and consume in the single-repo parent.** Add `parse_step_line(line: str, token: str) -> dict | None` beside `match_outcome_line`. It requires a non-empty token, the exact `STEP_PREFIX<token>:` prefix, a JSON object, and non-empty string `slug` and `step` fields; anything else returns `None`. Add an `on_step: Callable[[str], None] | None` argument to `consume_stream`; when a line parses and the callback is present, call it with the step. The callback receives only the step because `_pump` already knows the one slug it is reading; the line still carries the slug because `_pump_repo` addresses entries in a repo that may have several. The line is still printed in the `[slug]` log output before parsing, so the human log keeps the raw protocol line. `_pump` supplies a callback that (a) calls `progress.entry_step(progress_repo, {"slug": slug, "step": step})` when progress is present, and (b) calls `_emit_entry_step(slug, step, parent_token)` with the `parent_token` already captured at the top of `_pump` when it is non-empty. This makes the same code path serve a single-repo page and a repo child forwarding to the cross-repo page.

5. **Parse in the cross-repo parent with the same function.** `_pump_repo` imports `parse_step_line` from `.fanout` and, before the `ENTRY` parse, tries a step line with `run.token`; on a match, if `progress is not None`, it calls `progress.entry_step(run.repo.name, payload)` and then `continue`. This mirrors the existing `progress` guard on the sibling parse branches. Rejected: a local `_parse_step_line` duplicate; the single-repo and cross-repo parsers must accept exactly the same line, and duplication would let them drift. The sibling `_parse_*` functions stay local because they parse repo-child semantics that only that parent owns.

6. **The progress store records and exposes the step.** Add `entry_step(repo: str, payload: dict[str, str]) -> bool`, mirroring `entry_started`: lock, find by repo and slug, return `False` for an unknown entry or an entry that is not yet `RUNNING`, otherwise call `entry.mark_step(str(payload.get("step", "")))` and return whether it recorded. `entry_final` clears `entry.step` on the existing-entry path; the synthesized entry is created fresh with an empty step, so there is nothing to clear. `snapshot` adds `"step": entry.step if entry.state is FanoutEntryState.RUNNING else ""` to every row. The conditional is the view contract: a step is never shown for a non-running row even if a future writer forgets to clear it. Rejected: exposing the step unconditionally; the UI contract would then depend on every writer clearing it correctly. Rejected: enriching the snapshot from `runs_view._current_step` or the reporting `RunRecord`; that scans the runs root on every one-second poll, lags behind checkpoint writes, and breaks the store's stdlib-only boundary.

7. **The step cell substitutes the step only while running.** Change `setStateCell(cell, state, step)` to compute `var text = asText(state); if (text === "running" && asText(step)) { text = asText(step); }` and use `text` for `span.textContent`; keep `stateClass(state)` unchanged so the running badge styling is preserved. `updateRow` passes `row.step`. A missing, null, or empty step falls back to `running`, so older payloads and a step that has not arrived yet render exactly as today. Non-running rows ignore any stale step. Rejected: prefix `running: <step>`; the user confirmed the cell should show just the step name. The column header was renamed to `Step` after the first merge; the cell still reports entry state for every other row.

8. **No CSS, no new classes, header text renamed.** The cell keeps the existing badge element and `status-running` class, so the Carbon and vendored styles are untouched and the frontend register needs no entry. The `title` attribute is not added; configured step names are short in this repo, and a tooltip is separate scope. If a step name is long, the existing badge wraps or expands as it does for any long state text; changing that is out of scope.

9. **Generated page.** After editing `fanout.js`, run `python tools/build_viz_page.py` to regenerate `src/fabriek/viz/page.py`, then `python tools/build_viz_page.py --check`. The generated file is never edited by hand, matching `tests/test_build_viz_page.py`.

## Dead code to remove

None. This change adds a field, a method, a protocol line, and one branch; no existing behaviour is deleted. The implementation sweep should still confirm no unused import or helper is left behind in the touched modules.

## Assumptions

- Verified: configured step names are the graph node names, and `bump` and `success` are also emitted as node events (`graph.py:194-198`, `:554-568`; `tests/test_graph.py:440-441`).
- Verified: the running child has `TOKEN_ENV` and `FANOUT_SLUG_ENV` set by `_child_env` (`fanout.py:553-588`), and the repo child has `PARENT_TOKEN_ENV` instead of `TOKEN_ENV` (`repo_fanout.py:275-299`).
- Verified: the live fanout route returns the engine snapshot without a run-record join (`server.py:525`, `read_model.py:124-133`, `fanout_progress.py:221-261`).
- Verified: the landing page is only active for a top-level viz run (`fanout.py:1075-1076`); a repo child has `PARENT_TOKEN_ENV` set and is viz-enabled but page-less, which is why it forwards steps.
- Verified: the child prints its live viz URL (`graph.py:528`) before entering `graph.stream` (`:554`), so `entry_started` is processed before the first step line and the `RUNNING`-only `mark_step` cannot drop it.
- Verified: `entry_final` assigns state directly and does not call `finish` (`fanout_progress.py:155-183`), so the plan clears the step there as well as in the model methods. The core aggregate has the same direct assignment at `model.py:179-184` and gets the same clear.
- Unverified: how a very long step name looks in the existing badge. Accepted: step names are short identifiers in this repo, and truncation or tooltips are out of scope.

## Tests

- `tests/test_core_fanout.py`:
  - a new `FanoutEntry` has `step == ""` and `to_view_row()["step"] == ""`;
  - `mark_step("check")` on a `RUNNING` entry records it and returns `True`; `to_view_row()["step"] == "check"`;
  - `mark_step` on a `STARTING` entry returns `False` and leaves the step empty, matching the snapshot contract;
  - `mark_step` on a `PASSED` or `FAILED` entry returns `False` and leaves the step empty;
  - `finish(PASSED)` and `abort()` clear a recorded step;
  - the aggregate `Fanout.entry_final` clears a recorded step and the snapshot row reports `""`;
  - `to_view_row` reports the step while running and an empty string after a terminal transition.
- `tests/test_fanout_progress.py`:
  - planned entry, `entry_started`, then `entry_step("api", {"slug": "a", "step": "check"})` yields a running row with `step == "check"`;
  - `entry_step` before `entry_started` returns `False` and leaves the row's step empty, consistent with the `RUNNING`-only contract;
  - `entry_step` for an unknown slug returns `False` and does not create or change a row;
  - a later `entry_step` replaces the previous step;
  - `entry_final` for `passed`, `failed`, `aborted`, and `skipped` yields `step == ""` even after a step was recorded;
  - the existing row-key and summary assertions still pass unchanged.
- `tests/test_fanout.py`:
  - `emit_step` prints a compact JSON line with the monkeypatched token and slug; missing token or slug prints nothing; an empty step prints nothing if the helper rejects it;
  - `parse_step_line` accepts a valid object, rejects an unbound line, a wrong token, a non-object JSON value, a missing or non-string slug or step, and an empty slug or step;
  - `consume_stream` with an `on_step` callback fires once per valid step line in order, does not stop the stream, and ignores an unbound line;
  - `_pump` with a fake process and a local progress store records the step on the running row;
  - `_pump` with `progress=None` and `FABRIEK_FANOUT_PARENT_TOKEN` set still prints the forwarded step line under that parent token and with the entry slug; this is the exact repo-child configuration that keeps cross-repo steps alive;
  - `_pump` without a parent token prints no forwarded step line.
- `tests/test_repo_fanout.py`:
  - `_pump_repo` with `PLANNED`, `ENTRY_STARTED`, and a step line leaves a running row whose `step` is the parsed value;
  - an unbound step line and a step line under the wrong token are ignored, matching the existing protocol tests;
  - the shared `parse_step_line` is exercised through `_pump_repo`, not duplicated locally.
- `tests/test_graph.py`:
  - a stream-path run with both `FABRIEK_FANOUT_TOKEN` and `FABRIEK_FANOUT_SLUG` set prints `STEP_PREFIX` lines for the configured steps in order (`dev`, `check`, `review`, `qa`, `commit`) and never for `success`;
  - a retry run (`check` fails once, then passes) triggers the internal `bump` node and still prints no step line for `bump` or `success`; the test drains the viz bus to confirm `bump` really started, so the exclusion is not vacuous;
  - with no slug set, the same run prints no step line, so the existing stdout assertions are unaffected.
- `tests/test_fanout_js.py`:
  - a new `steps` scenario returns four rows: running with `step: "check"`, running with no step, starting with `step: "dev"`, and passed with `step: "dev"`;
  - the running row with a step has step cell text `check` and class `badge status-running`;
  - the running row without a step has step cell text `running`;
  - the starting and passed rows keep `starting` and `passed`, proving the step is ignored outside `running`;
  - the existing render, patch, badge, and error scenarios keep passing with the extra optional payload key.

## Verification plan

- Run `python -m pytest tests/test_core_fanout.py tests/test_fanout_progress.py tests/test_fanout.py tests/test_repo_fanout.py tests/test_graph.py tests/test_fanout_js.py tests/test_fanout_layout.py tests/test_build_viz_page.py -q`.
- Run `python -m pytest tests/ -m "not docker" -q`.
- Run `python -m pytest tests/test_repo_ascii.py -q`.
- Run `python tools/build_viz_page.py --check`.
- Run `node frontend/scripts/lint-figma-primitives.mjs --assets src/fabriek/viz/assets --register frontend/viz-register.md`.
- Manual check: start a fanout with the landing page, confirm a running row shows the current step name with the running badge, a row before its first step shows `starting`, and completed rows show `passed`, `failed`, `aborted`, or `skipped` as before. In a cross-repo manifest, confirm the top-level page shows steps from entries in a repo child.
- Confirm `git diff --name-only` contains no `pyproject.toml`, `CHANGELOG.md`, or hand-edited `src/fabriek/viz/page.py` outside the regenerated diff.

## Out of scope

- Step history, a progress bar, per-step elapsed time, or showing the next step.
- Agent or tool level detail inside a step.
- Changes to the Analytics or runs pages and their `runs_view` step display.
- Redesigning the badge or adding CSS or utility classes.
- Step updates for `--no-viz` runs; they have no landing page.
- Editing historical plans or adding protocol documentation outside this plan.

## Sequencing

- TDD order: write the failing model and progress-store tests; add the step field, `mark_step`, `entry_step`, and the snapshot conditional; write the protocol tests; add `emit_step`, `parse_step_line`, the `consume_stream` callback, and the `_pump` wiring; write the graph emission test; add the graph call and the configured-step filter; write the `_pump_repo` test; wire the cross-repo parse; write the JavaScript scenario test; change `setStateCell` and `updateRow`; regenerate `page.py`; run the targeted suites, the full non-docker suite, the ASCII gate, and the frontend lint.
- This is a normal Fabriek PR. Do not commit, push, or merge without explicit instruction.
- A failed fanout leaves `../fanout-<slug>` and `loop/fanout/<slug>`; remove both before rerunning, after confirming the worktree has no uncommitted work.

## Decisions (recorded ready)

1. Store the step on the core entry entity, not in a side map.
2. Emit a new token-bound `FABRIEK_FANOUT_STEP:` line at each configured `node_started`; filter out `bump` and `success`.
3. Use one prefix and two emitters: env-driven `emit_step` for the child, explicit `_emit_entry_step` for repo-to-parent forwarding.
4. Consume the line in `consume_stream` through an `on_step` callback; `_pump` updates local progress and forwards to a parent when `FABRIEK_FANOUT_PARENT_TOKEN` is set.
5. Reuse `parse_step_line` in `_pump_repo` rather than duplicating the parser.
6. Add `FanoutProgress.entry_step`; clear the step in `entry_final`; expose it in the snapshot only while the entry is `RUNNING`.
7. Render the step as the step cell text only when the state is exactly `running`; fall back to `running` when the step is empty; leave every other state unchanged.
8. Rename the header to `Step`; keep the badge element and all CSS unchanged.
9. Regenerate `src/fabriek/viz/page.py`; never hand-edit it.

## Review findings (recorded ready)

Round 1 used two fresh-context reviewers under `deepseek/deepseek-v4-pro`; one returned APPROVE, one returned REVISE. Both read the plan against the tree.

Applied:

- Evidence now quotes the full `page_active` condition, including `PARENT_TOKEN_ENV not in os.environ`, and explains that a repo child is viz-enabled but page-less.
- The cross-repo parser citation now spans `repo_fanout.py:301-340`, covering `_parse_entry_line` as well as its siblings.
- `repo_fanout.py` imports only `parse_step_line`; `STEP_PREFIX` stays private to `fanout.py`.
- The test plan now covers `_pump(progress=None, FABRIEK_FANOUT_PARENT_TOKEN set)`, the exact repo-child configuration that forwards cross-repo steps.
- The graph test sets both `FABRIEK_FANOUT_TOKEN` and `FABRIEK_FANOUT_SLUG`, and a retry fixture exercises `bump` so the internal-node exclusion is not vacuous.
- `to_view_row`'s second consumer (`Fanout.snapshot` to `fanout_page`) is recorded, and the core `Fanout.entry_final` now clears the step alongside the engine store.
- `mark_step` is `RUNNING`-only, so the core and live row contracts share one step semantic; a step line before `entry_started` is ignored, and the child's URL-before-stream ordering makes that safe.
- The synthesized-entry path is described as already empty, not as a clearing site.
- The configured-step filter is precomputed before the stream loop.
- `_FakeProgress` in `tests/test_unit13_runs_viz.py` is recorded as read-only context; its snapshot is a subset and no test asserts an exact key set.

Rejected: flipping the status line after review. `planning-docs/README.md` requires plans to be authored as `> **Status: APPROVED**` and to stay APPROVED while changes are applied.

Round 2 used the same two reviewers. Both returned APPROVE with no Critical or Important findings. Applied the remaining precision nits: the core `Fanout.snapshot` range is now `model.py:236-252`, `fanout_page()` is described as test-only rather than a production consumer, and the cross-repo step branch states its `progress is not None` guard.

Post-merge follow-up: the header was renamed from `State` to `Step` at the user's request after the first live run. The asset, the regenerated page, the layout pin, and this plan record the new contract.

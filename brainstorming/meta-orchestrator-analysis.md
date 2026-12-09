# Meta-orchestrator on top of fanout: effort analysis

Analysis, not a plan. It answers: can the developer-started fanout, QA, and
pull-request orchestrator become a cheap meta-orchestrator by reusing
fabriek, with a small programmatic seam and a live meta view? If yes, what is
the smallest change, and what must stay outside fabriek?

## Decision

Yes. The cheapest credible shape is:

1. **Keep the story/QA/PR orchestrator outside fabriek.** Its repo names,
   story rules, QA prompt, package pins, and pull-request policy are consumer
   policy. fabriek must not learn them; the consumer-name ban makes that
   non-negotiable.
2. **Add one generic programmatic handle to fabriek for a cross-repo manifest
   fanout**: start, wait, cancel, result, snapshot, and landing-page URL. The
   CLI keeps its current behaviour and becomes one caller of the same handle.
3. **Make the meta table the only homepage.** The meta orchestrator owns one
   auto-opened landing page with all story/phase jobs. Phase fanouts keep
   their pages on but are drill-downs, not homepages: only the meta page
   auto-opens, and each phase page links to its run DAGs. Label overrides
   make the existing fanout page read as a meta table. A graph was considered
   and dropped; the table is the view.
4. **Do not build the later parent-pipeline fanout step here.** That is the
   distinct meta-loop. The handle and page are reusable by it later.

The fabriek-side change is roughly one new public module plus a contained
refactor of the cross-repo CLI wrapper. It is not an engine change, and it
does not touch the fanout manifest schema.

## 1. What the orchestrator already does

The pasted script is mostly consumer policy wrapped around a small fabriek
seam. Separating the two is the whole exercise.

| Concern | Where it lives now | Should fabriek own it? |
| --- | --- | --- |
| Story DAG and library-first ordering | Orchestrator (`run_stories`, `render_plan`) | No |
| Cross-repo fanout, worktrees, child protocol | fabriek `engine/repo_fanout.py` | Yes, already does |
| Fanout progress page | fabriek `viz/` | Yes, already does |
| Fanout result mapping | Orchestrator (`fanout_results` plus HTTP poll) | Expose a typed result |
| QA prompt and evidence validation | Orchestrator | No |
| PR creation, reviewers, package pins | Orchestrator | No |
| Meta live view | Console prints only | Add a page |

The orchestrator's genuinely reusable parts are the phase scheduler (library
first, consumers in parallel, QA serialized, then publish) and the domain
actions. The duplicated parts are the fanout invocation, the result poll, and
the manifest model. The duplicated parts are what a fabriek API should absorb.

## 2. Current integration seam and its failure points

The orchestrator currently:

- writes a temporary cross-repo manifest;
- runs `fabriek fanout <manifest> --env <file>` as a subprocess;
- scrapes the first stdout line beginning `Fanout: ` to get the landing URL;
- polls `<landing-url>/data` every two seconds until `state == "finished"`;
- maps rows back to tasks by `repo` and `source`;
- parses human `fabriek run-status` text in `prepare_task`.

That works today, but every joint is soft:

- **The `Fanout: ` line is a human print, not a contract.** A cosmetic output
  change silently breaks the orchestrator. The URL is printed in
  `engine/repo_fanout.py` `_run_repo_fanout` after `start_history` binds.
- **The parent process must stay alive to serve the page.**
  `run_repo_fanout` calls `_wait_for_interrupt()` after a page-active run, so
  the subprocess does not exit until the operator presses ctrl+c. The
  orchestrator has to keep a reader thread and a live child for the whole
  story.
- **`execute_repos` installs a SIGTERM handler with `signal.signal`.** That
  works only on the main thread. Any in-process attempt to run it from a
  worker thread raises before a child is spawned.
- **`LocalFanoutLauncher.cancel` cannot see processes in flight.**
  `LocalFanoutLauncher.run` calls `execute_repos` synchronously and only then
  does `self.procs.extend(children)`. A caller holding the launcher during a
  run has an empty `procs` list, so `cancel()` is a no-op until the run has
  already finished.
- **There is no typed result.** The orchestrator polls the page's JSON and
  re-maps strings. A row that does not match exactly one task is not
  represented as a typed failure.
- **`run-status` has no `--json`.** `engine/run_status.py` emits a `===MERMAID===`
  and `===SUMMARY===` text format. The orchestrator parses the summary bullets.
- **Manifest validation is duplicated.** The script has its own story-scoped
  loader with the same shape as `engine/repo_fanout.py` `load_manifest`
  (`repos`, `path`, `pipeline`, `runs`).

None of these is a reason to rewrite the engine. They are reasons to put a
small, typed lifecycle around the existing cross-repo process farm.

## 3. Options

| Option | fabriek change | Meta fit | Main risk |
| --- | --- | --- | --- |
| 0. Keep subprocess plus stdout/HTTP scrape | None | Works today | Brittle, duplicated, no typed result |
| 1. NDJSON event mode on `fabriek fanout` | Small | Process boundary, language-neutral | Still not a direct Python handle |
| 2. In-process manifest fanout handle | Moderate, contained | Direct Python, typed result, reusable | Threading, signals, page lifetime |
| 3. Move the meta-orchestrator into fabriek | Large | Wrong layer | Consumer policy, overlaps later meta-loop |
| 4. Build on the `FanoutLauncher` port | Moderate to large | Future seam | No production implementation yet |

Recommendation: **Option 2** for the meta-orchestrator, with **Option 1** as an
optional CLI complement if a shell or non-Python caller appears. Option 3 is
the later meta-loop, not this step. Option 4 is a useful future seam but adds
work without buying anything the handle needs now.

Option 0 deserves a fair hearing: if the orchestrator is a one-off, do nothing
and pin the `Fanout: ` line and `/data` snapshot with tests. But the user is
asking for a maintainable meta-orchestrator, and the duplication is already
large. The handle pays for itself as soon as the script is run more than a
handful of times.

## 4. Proposed API (Option 2)

A small public module, for example `src/fabriek/api.py`, re-exporting types
implemented next to the existing cross-repo code. No consumer names, no
pipeline concepts, no story concepts.

```python
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TextIO


@dataclass(frozen=True)
class ManifestFanoutOptions:
    manifest: Path
    base_ref: str = "HEAD"
    worktree_root: Path | None = None
    backend: str | None = None
    env_file: Path | None = None
    max_attempts: int | None = None
    viz_port: int = 8321
    start_page: bool = True
    keep_alive: bool = False
    open_browser: bool = False


@dataclass(frozen=True)
class FanoutRow:
    repo: str
    source: str
    branch: str
    state: str
    viz_url: str | None
    started_at: str
    finished_at: str


@dataclass(frozen=True)
class FanoutResult:
    exit_code: int
    interrupted: bool
    rows: tuple[FanoutRow, ...]
    snapshot: dict[str, Any]
    fanout_id: str
    viz_url: str | None
    analytics_url: str | None


class ManifestFanoutRun:
    @classmethod
    def start(cls, options: ManifestFanoutOptions, *,
              out: TextIO | None = None) -> "ManifestFanoutRun": ...

    @property
    def fanout_id(self) -> str: ...

    @property
    def viz_url(self) -> str | None: ...

    @property
    def snapshot(self) -> dict[str, Any]: ...

    def wait(self, timeout: float | None = None) -> FanoutResult: ...

    def cancel(self, reason: str = "cancelled") -> None: ...

    def close(self) -> None: ...

    def __enter__(self) -> "ManifestFanoutRun": ...

    def __exit__(self, *exc_info) -> None: ...
```

The meta page uses a second public class, `ProgressBoard`, not the engine's
`FanoutProgress`:

```python
class ProgressBoard:
    def __init__(self, *, repos, fanout_id=None, title=None, labels=None,
                 show_analytics=True, port=0): ...
    @property
    def url(self) -> str: ...
    @property
    def snapshot(self) -> dict: ...
    def entry_planned(self, repo, source, *, label="", branch=""): ...
    def entry_started(self, repo, source, *, viz_url=""): ...
    def entry_step(self, repo, source, step): ...
    def entry_final(self, repo, source, *, state, ...): ...
    def repo_outcome(self, repo, outcome): ...
    def finish(self, exit_code=0, interrupted=False): ...
    def close(self): ...
```

`ProgressBoard` wraps `FanoutProgress` and `start_history`; those stay
private. The consumer imports only `fabriek.api`. It does not build HTML; it
feeds rows into the existing fanout page.

### Lifecycle

`start()` does the setup the CLI currently does before `launcher.run`:

1. `load_manifest` the path and validate it.
2. Load the env file once. Note that `cli._load_env_file` mutates
   `os.environ`; see the risks section.
3. Resolve the backend with `_resolve_repo_backend`.
4. Build the shared flags from the options.
5. Create the `Fanout` aggregate and `FanoutProgress` with one
   `ProgressRepo` per repo.
6. If `start_page`, call `start_history(viz_port, fanout=progress)` and
   compute the `/fanout/<id>` URL.
7. Start `execute_repos` on a daemon thread, with `out` and the progress
   object.
8. Return the handle. The child processes and page are already in motion.

`wait()` joins the thread, calls `progress.finish(exit_code, interrupted)`,
and returns a `FanoutResult`. A setup failure raises before `start()` returns;
a run failure is an exit code plus rows, matching the CLI's contract.

`cancel()` sets a cancel event and terminates every spawned child. It must be
safe to call during a run, after completion, and twice.

`close()` cancels if needed, waits with a bounded grace period, and shuts down
the history server. It is idempotent. A context manager should call it.

### What changes inside `engine/repo_fanout.py`

The existing functions are close. The refactor is a seam, not a rewrite.

1. **Extract the pre-run setup from `_run_repo_fanout`.** A helper takes
   `ManifestFanoutOptions` and returns the resolved repos, backend, worktree
   root, shared flags, `fanout_id`, aggregate, and progress. The CLI parser
   maps flags to the same options object, so the CLI and API cannot drift.
2. **`execute_repos` gains four parameters:**
   - `install_signal: bool = True`, and it only calls `signal.signal` when
     `install_signal` is true and the current thread is the main thread.
   - `procs_out: list[subprocess.Popen] | None`, appended as each child is
     spawned, so cancellation can see in-flight processes.
   - `cancel_event: threading.Event | None`, checked in the wait loop. On
     set, terminate the children and join the pump threads.
   - `out` already exists; pass it through `LocalFanoutLauncher.run` too.
3. **`LocalFanoutLauncher`** passes `procs_out=self.procs` and `out` through.
   `cancel()` becomes meaningful during a run, not only after it.
4. **The CLI wrapper becomes a caller of the handle.** It keeps the exact
   current output: `Fanout:`, `Analytics:`, the table, the summary, the
   `Fanout finished: press ctrl+c to exit` line, and the same exit codes. It
   sets `keep_alive=True` and installs the SIGTERM handler on the main thread.
   Existing tests in `tests/test_repo_fanout.py` should continue to pass
   unchanged; that is the parity check.

### Signal policy

The API defaults to `install_signal=False`. The caller owns Ctrl+C.

For the meta-orchestrator, the main thread installs one SIGINT/SIGTERM
handler that calls `cancel()` on every active `ManifestFanoutRun`. The worker
threads never touch process-global signal state. This avoids the current
`signal.signal` main-thread trap and gives the meta layer a single cancellation
path.

The CLI wrapper keeps its current behaviour: main thread, `install_signal=True`,
SIGTERM terminates the repo children, then the process exits.

### Output policy

`execute_repos` prints prefixed child lines through `out`. The CLI wants those
lines and the final table. The API should not print the table by default; the
caller can pass `out=io.StringIO()` to capture child lines, and the CLI wrapper
prints the human summary after `wait()`. This keeps library mode quiet without
losing diagnostics.

## 5. Meta-orchestrator shape

The script's `HostBackend` is a good domain backend. Keep it. Replace only its
fanout plumbing.

### 5.1 Keep the phase model

The story loop is already the meta layer:

- one thread per story;
- library phase first when the story touches the shared library;
- consumer phase in parallel after the library preview is available;
- a global QA lock serializes prepare, QA, and publish;
- publish only after the QA evidence passes.

That is a reasonable v1 meta-orchestrator. A generic DAG scheduler is not
needed to ship it, and rewriting the phase model would be the expensive part.

### 5.2 Replace the fanout method

The current `HostBackend.fanout` becomes roughly:

```python
def fanout(self, phase, tasks):
    options = ManifestFanoutOptions(
        manifest=self._phase_manifest(phase, tasks),
        base_ref=self.base_ref,
        env_file=self.env_file,
        start_page=True,     # phase page is a drill-down, not auto-opened
        open_browser=False,
        keep_alive=False,    # close the phase page at phase end
    )
    run = ManifestFanoutRun.start(options, out=self._fanout_log)
    self._active[phase.key] = run
    self.progress.entry_started(phase.key, run.viz_url or "")
    try:
        result = run.wait()
    finally:
        run.close()
    self.progress.entry_final(phase.key, result)
    return result
```

The temporary manifest generation stays. The existing loader accepts the
shape the script already writes: `repos` with `path`, `pipeline`, and `runs`.
No manifest schema change is required.

Delete from the script:

- `fanout_command`;
- the stdout-reader thread and the `Fanout: ` regex;
- the HTTP poll of `/data`;
- `fanout_results`;
- the `visualizers` map and the `Fanout:` scrape state;
- `stop_fanouts` process handling for fanout children, replaced by
  `run.cancel()` for each active handle. Keep the QA process handling.

Everything else (preflight, task input validation, worktree preparation,
library publish and preview wait, pin validation, QA prompt and evidence,
walkthrough, PR creation) stays as domain code.

### 5.3 Meta manifest

The script's `repos` shape is already the cross-repo manifest. The meta
manifest adds story grouping and phase selection, which are consumer
concepts. Keep the meta manifest in the consumer tool, not in fabriek.

`--plan` keeps the script's renderer. It is a story DAG, not the fanout
entry plan that `engine/fanout.py` `render_plan` produces, so there is nothing
to reuse.

## 6. Meta view

### 6.1 V1: reuse the fanout page

The public `ProgressBoard` already produces the snapshot shape the page
consumes and owns the server. A meta run creates one:

- one board row per story/phase job;
- a `fanout_id` allocated by the board;
- a page served at `/fanout/<meta-id>`.

The board wraps the engine's `FanoutProgress` and `start_history`; the
consumer does not import those internals.

Rows map naturally:

| Page column | Meta meaning |
| --- | --- |
| Repo | Story id |
| Source | Phase name (`library`, `consumers`, `qa`, `publish`) |
| Branch | Story branch |
| Step | Current task or repo within the phase |
| Age | Time in the phase |
| Live | Phase drill-down page while the phase runs; run DAG links live there |
| Analytics | Child history, subject to the limitation below |

Use one row per story/phase job. That is the "all jobs" view: every planned
phase is visible from the start with its state, rather than one row per story
that only shows the current phase.

The meta page is a projection of the meta plan, not a discovery surface. The
meta manifest declares the stories, phases, and tasks before the run starts;
the meta orchestrator creates every row as `pending` up front and updates it
as phases start and finish. If a phase is added dynamically, the orchestrator
calls `entry_planned` for it then. The page does not scan processes or child
history to find work.

The meta orchestrator calls `entry_planned` for each story/phase job at
start, `entry_started` when the job begins, `entry_step` as the job
progresses, `entry_final` at job end, `repo_outcome` per story, and `finish`
at the end. The page stops polling when the snapshot state is `finished`.

This gets a live meta view with **no new route and no new page template**.
The cost is semantic: the header cards say Repos/Runs, the page heading says
`Live <id>`, and the Analytics link filters by the meta fanout id while the
child runs recorded their own id. Those are fixable with small generic
overrides, not a second page.

### 6.2 V1.5: optional snapshot labels

Add optional fields to the snapshot dict produced by
`engine/fanout_progress.py`:

- `title`: page heading;
- `labels`: overrides for the metric cards, for example
  `{"repos": "Stories", "runs": "Jobs"}`;
- `show_analytics`: false for a meta page until child-run history is
  queryable by a parent id.

`fanout.js` reads each with a default, so the existing fanout page is
unchanged. `tools/build_viz_page.py` regenerates `viz/page.py`. This is a
small, backwards-compatible page change and gives the meta view honest labels.

Do not add a second page. A dedicated story-DAG page or graph was considered
and dropped; the table is the view.

### 6.3 One homepage, phase pages as drill-downs

The meta orchestrator owns the only homepage. It starts one
`ProgressBoard`; `/` redirects to
`/fanout/<meta-id>`, and that table stays up for the whole meta run and
afterward until the operator stops it. Only this page is auto-opened.

Phase fanouts keep their pages on (`start_page=True`), but they are
drill-downs, not homepages. The meta orchestrator starts them with
`open_browser=False`, so only the meta page opens. Each phase page lists the
phase's repo and task entries and links to each in-repo run DAG. That is
where the run DAG is reachable, and it is on by default.

The phase page and its run DAGs are closed when the phase handle closes
(`keep_alive=False`). The meta row keeps the final state; the run history
stays in Analytics. If post-phase drill-down is required, hold the phase
handle until the meta run ends, at the cost of one server per held phase.

For headless or CI runs, `start_page=False` (the `--no-viz` path) remains
available: no phase page and no child graph page. It is not the default for
the developer meta run.

If even a phase-level drill-down page is unacceptable, the alternative is a
new "graphs-only" mode that starts child run DAGs without the phase page.
That is a small but real `repo_fanout` change, and it means the meta table
must link directly to per-task run DAGs. It is not needed for the default
described here.

### 6.4 Graph: considered and dropped

A live graph of the meta DAG was evaluated and dropped. The existing live
graph page is a pipeline run page (`PipelineConfig`, `/topology`, `/events`,
run cards, stages, event log), and `layout_pipeline` is a linear pipeline
layout, not a story grid. Reusing it would need a fake pipeline config or a
new "meta mode". A fixed-layout panel on the fanout page would work, but it
is a second graph surface to build, test, and maintain for a view the table
already provides. The meta table is the view. Revisit only with a concrete
need the table cannot meet, not as a nice-to-have.

## 7. Minimal change list

| File | Change | Risk |
| --- | --- | --- |
| `src/fabriek/api.py` (new) | Public classes: `ManifestFanoutOptions`, `ManifestFanoutRun`, `FanoutResult`, `FanoutRow`, and `ProgressBoard`; optionally `run_status`. `FanoutProgress`/`start_history` stay private behind `ProgressBoard` | Low |
| `src/fabriek/engine/repo_fanout.py` | Add options/handle; extract setup; add `install_signal`, `procs_out`, `cancel_event`, `out`, and `keep_alive`/`open_browser` page lifecycle plumbing; CLI wrapper uses the handle | Medium |
| `src/fabriek/engine/fanout_progress.py` | Optional `title`, `labels`, `show_analytics` in the snapshot; constructor arguments with defaults | Low |
| `src/fabriek/viz/assets/fanout.js` and `fanout.html` | Read the optional fields with defaults; no change for existing fanout pages | Low |
| `tools/build_viz_page.py` | Regenerate `viz/page.py` | Mechanical |
| `src/fabriek/engine/run_status.py` and `cli.py` | Optional `--json` for `run-status`; optionally expose `collect` through `api.py` | Low |
| `tests/test_manifest_fanout_run.py` (new) | Lifecycle, signal guard, cancellation in flight, result shape, page snapshot, parallel runs | Medium |
| `tests/test_repo_fanout.py` | Keep unchanged as CLI parity; adjust only if internals move | Medium |
| `docs/cli.md` or `docs/api.md` | Document the API, lifecycle, signal ownership, and page reuse | Low |

The API lifecycle is the load-bearing change. `ManifestFanoutRun.start()` must
run off the caller's thread and must not install a process signal handler.
`wait()` waits only for the phase children; the CLI wrapper owns the ctrl+c
wait. `open_browser=False` keeps phase pages from opening tabs;
`keep_alive=False` closes the phase page and its run DAGs when the handle
closes.

Not in scope for v1:

- changes to `engine/fanout.py` (the in-repo fanout path stays as is; the
  meta API wraps the cross-repo path only);
- changes to `core/fanout/model.py` or `core/fanout/launcher.py`;
- a new manifest schema;
- a new meta page or route; the meta table is the existing fanout page;
- phase pages treated as homepages; they are drill-downs, on by default, and
  only the meta page auto-opens;
- a graphs-only mode that starts child run DAGs with no phase page; it is a
  separate change if the intermediate page is unacceptable;
- a meta DAG graph or a dedicated graph page; considered and dropped, the
  table is the view;
- a parent-pipeline `fanout:` step;
- any consumer name, story id, repo name, QA rubric, or PR policy in fabriek.

The in-repo fanout API can be added later with the same pattern if a caller
needs it. The meta-orchestrator does not: a one-repo library phase is still a
cross-repo manifest with one repo.

## 8. Tests and acceptance

Use TDD, red then green, per the repository rules.

### API lifecycle

- `start()` returns after the page is bound and child processes are spawned,
  before they finish.
- `wait()` returns the same rows and exit code as the CLI for the same
  manifest.
- `wait(timeout)` on a slow run raises a timeout without corrupting the
  handle; a later `wait()` still completes.
- `cancel()` during a run terminates children and makes `wait()` return
  `interrupted=True` (or the agreed cancellation shape).
- `cancel()` before start, after finish, and twice is safe.
- `close()` shuts down the history server and is idempotent.
- The context manager calls `close()` on exception.

### Signal safety

- `start()` from a worker thread does not call `signal.signal` and does not
  raise.
- The CLI wrapper still installs its handler on the main thread.
- A process-level SIGTERM during a CLI run terminates repo children, as today.

### Cancellation plumbing

- `execute_repos` appends to `procs_out` as each child spawns.
- `LocalFanoutLauncher.cancel` terminates a child that is still running, not
  only after `run()` returns.
- A cancel event set while the wait loop is sleeping is observed promptly.

### Page

- A page-active run serves `/fanout/<id>/data` with state `running` then
  `finished`.
- The snapshot has `title`, `labels`, and `show_analytics` only when
  overridden; defaults preserve current output.
- `fanout.js` still renders the existing CLI page unchanged.
- The meta page's rows show story, phase, and state, with one row per
  story/phase job.
- `ProgressBoard` serves the page, exposes the URL and snapshot, closes
  idempotently, and is the only public import the consumer needs.
- The meta rows exist as `pending` before the first phase starts; starting
  and finishing a phase updates only its row.
- The meta page is the only auto-opened page. Phase pages are created with
  `open_browser=False`.
- A phase page serves `/fanout/<phase-id>/data` and its rows link to the run
  DAG pages while the phase runs.
- With `keep_alive=False`, closing the phase handle shuts the phase page and
  its run DAG pages.
- With `start_page=False`, no phase page and no child graph page is created.

### Parallel runs

- Two `ManifestFanoutRun` handles in one process, with disjoint temp repos,
  complete without worktree, port, or environment interference.
- Each has its own page and fanout id.
- Cancelling one leaves the other running.

### Meta-orchestrator contract

- A fake backend test proves library phase before consumer phase, consumer
  repos in parallel, QA under the lock, publish only after QA.
- A failed library phase skips consumer, QA, and publish for that story.
- A failed story does not cancel an unrelated story.
- The existing plan renderer output is unchanged.

### Run status

- `run-status --json` returns the same fields as `RunStatus` and exits 0.
- `NO_RUN` behaviour is preserved in text mode; JSON mode should use a
  documented shape, not a bare string.

## 9. Risks and open questions

- **In-process lifetime.** Embedding the fanout in the meta process means a
  fabriek bug or crash takes the meta run with it. The current subprocess
  boundary isolates them. If that isolation matters more than the typed API,
  choose Option 1 (NDJSON events) instead.
- **Signal ownership.** The API must never install a process-global handler
  from a worker thread. The meta main thread must install one handler and
  cancel all active runs. This is the main behavioural difference from the
  script's current per-subprocess model.
- **Cancellation in flight.** The current `LocalFanoutLauncher.cancel` is a
  no-op during a run. Fixing it with `procs_out` and a cancel event is the
  main technical prerequisite. Without it, `cancel()` is not credible.
- **Env file mutation.** `cli._load_env_file` writes into `os.environ` and
  values already set win. Multiple handles with different env files in one
  process will not compose. Either document one env per process for the meta
  run, or add a `base_env` path to `build_child_env` later.
- **History server accumulation.** Phase pages and their run DAGs are on by
  default. Close each phase handle at phase end (`keep_alive=False`); if
  post-phase drill-down is needed, hold the handle and accept one server per
  held phase. The meta page is always one server.
- **Auto-open behavior.** Only the meta page should open a browser tab.
  Phase handles must pass `open_browser=False`; otherwise the meta run opens
  a tab per phase.
- **Analytics across child runs.** The existing history filter keys on the
  child fanout id. A meta page filtered by the meta id will not show child
  runs. `show_analytics=False` avoids a misleading link in v1; a parent id on
  run records is a later, larger change.
- **Page labels.** "Repos/Runs" and "Repo/Source" are close enough for a
  table, but they are not a story DAG. If the meta view must read as stories
  and phases, the V1.5 label overrides are the minimum. A dedicated page was
  considered and dropped; the table is the view.
- **Graph dropped.** A meta DAG graph was considered and dropped. Do not
  reintroduce it without a concrete need that the table cannot meet.
- **Worktree collisions.** The script rejects more than one task per repo in
  a story. Different stories running in parallel may still touch the same
  repo; the existing worktree names include the story-task slug, so they
  should not collide, but this needs a test.
- **Windows.** The existing code already uses `signal` handling and
  child-process termination. The API's main-thread guard and cancellation
  path need to be exercised on the same platforms the repository currently
  supports.
- **Scope creep.** The handle is a seam for the meta-orchestrator, not the
  later meta-loop. Do not add a parent pipeline step, a new scheduler, or a
  new manifest language while building it.

## 10. Recommendation and next step

Approve Option 2 plus the V1.5 page labels. The meta table is the only
auto-opened homepage; phase fanouts keep their pages on as drill-downs, and
their run DAGs are on by default. Write a separate implementation plan for
the fabriek-side API and tests, and keep the meta-orchestrator refactor in
the consumer tool as a separate change.

The implementation plan should be ordered so the risky parts land first:

1. `execute_repos` cancellation plumbing and main-thread signal guard.
2. `ManifestFanoutRun` lifecycle and typed result.
3. CLI wrapper parity, with the existing `tests/test_repo_fanout.py` as the
   contract.
4. Optional snapshot labels and page regeneration.
5. `run-status --json` if the meta layer keeps using it.
6. Consumer-side swap: replace `fanout_command` and `fanout_results` with the
   handle, delete the stdout scrape and HTTP poll, keep QA and publish.

If the meta-orchestrator is a throwaway and will not be maintained, the
cheapest correct answer is Option 0: change nothing and add a contract test
that pins the `Fanout: ` line and the `/data` snapshot. But that buys none of
the typed result, cancellation, or meta page the request is asking for.

Explicitly deferred:

- the parent-pipeline `fanout:` step (the later meta-loop);
- a meta DAG graph or a dedicated graph page; considered and dropped;
- phase pages treated as homepages; they are drill-downs, and only the meta
  page auto-opens;
- a graphs-only mode that starts child run DAGs with no phase page; a
  separate change if the intermediate page is unacceptable;
- a generic cross-repo scheduler in fabriek;
- any consumer-specific logic in fabriek.

## Appendix A: Mapping the existing orchestrator

| Current function | Disposition |
| --- | --- |
| `load_manifest` (script) | Replace with fabriek `load_manifest`, or keep the story-scoped wrapper that calls it |
| `render_plan` | Keep; it is a story DAG, not a fanout entry plan |
| `fanout_command` | Delete |
| `fanout_results` | Delete; use `ManifestFanoutRun.wait()` |
| `HostBackend._run_fanout` | Replace with `ManifestFanoutRun`; keep the temporary manifest writer |
| `HostBackend.stop_fanouts` | Replace the fanout part with `cancel()` on active handles; keep QA process handling |
| `HostBackend.visualizers` | Replace with the phase drill-down URL; the phase page holds the run DAG links |
| `preflight` | Keep |
| `validate_task_inputs` | Keep |
| `prepare`, `prepare_task` | Keep; the `run-status` call can use JSON or the API |
| `publish_library`, `wait_for_preview` | Keep |
| `pinned_docs`, `validate_pins` | Keep |
| `qa` and QA evidence validation | Keep |
| `publish` | Keep |
| `walkthrough` | Keep |
| `run_stories` | Keep as the meta phase loop; replace its fanout calls |
| `main` | Keep; add the meta page lifecycle and cancellation handler |

## Appendix B: Rough effort

These are estimates for sizing, not commitments.

| Work | Estimate |
| --- | --- |
| `ManifestFanoutRun` plus setup extraction | 1 to 2 days |
| Cancellation and signal guard | 0.5 to 1 day |
| CLI parity and tests | 0.5 to 1 day |
| Snapshot labels and page regeneration | 0.5 day |
| `run-status --json` | 0.5 day |
| Consumer-side swap and cleanup | 0.5 to 1 day |
| **Total fabriek-side** | **2.5 to 4.5 days** |
| Meta DAG graph or dedicated graph page | considered and dropped |
| Later parent-pipeline fanout step | separate design |

The single biggest saving is not writing a second fanout implementation. The
existing process farm, worktree planning, token protocol, and page already
work; the handle only exposes them.

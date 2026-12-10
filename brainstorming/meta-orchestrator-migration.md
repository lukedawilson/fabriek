# Migrating the meta-orchestrator to the fabriek API

This guide covers the fabriek integration seams only. Story planning, QA
policy, publishing, audit files, and PR policy stay in the orchestrator.

Use a fabriek build that exports `fabriek.api` (the 2.0.0rc4 release line or
later).

## What changes

| Current script | Replace with |
| --- | --- |
| `fanout_command()` plus `_run_fanout()` subprocess | `ManifestFanoutRun` |
| Parsing the `Fanout: ...` stdout line | `result.viz_url` |
| Polling `http://.../data` | `run.wait()` and `result.snapshot` |
| `fanout_results(tasks, payload)` JSON mapping | `result.rows` and `result.repo_outcomes` |
| `fabriek run-status` text parsing | `fabriek run-status --json` |
| Console progress prints plus a `visualizers` map | one `ProgressBoard` |
| Manual signal/proc teardown | `run.cancel()` and `run.close()` |

The QA agent, `gh` PR flow, git worktrees, and the preflight checks do not
move into fabriek.

## 1. Replace the fanout subprocess

The old path spawned `fabriek fanout ...`, watched stdout for a `Fanout:`
line, then polled the visualizer JSON.

```python
from fabriek.api import ManifestFanoutOptions, ManifestFanoutRun
import sys

options = ManifestFanoutOptions(
    manifest=manifest_path,
    env_file=env_file,
    worktree_root=worktree_root,
    backend=backend_name,          # None uses the pipeline default
    max_attempts=max_attempts,     # None uses the pipeline default
    start_page=True,               # keep the phase drill-down page
    open_browser=False,            # only the meta page opens a browser
    keep_alive=True,               # retain drill-down links until meta end
)
run = ManifestFanoutRun(options, out=sys.stdout)
run.start()
result = run.wait()
```

`start()` returns immediately. The phase fanout runs on a worker thread, and
`wait()` waits for its children only. It does not wait for ctrl+c.

`keep_alive=True` leaves the phase page and its child run DAGs available
after `wait()` returns. Hold every phase handle until the meta run ends, then
close them together. If you do not need post-phase drill-down, use
`keep_alive=False`; the phase page closes when `wait()` returns.

The phase page and the child run DAGs are still served. Only the meta page is
auto-opened.

## 2. Read the result, not the fanout payload

`FanoutResult` carries:

- `rows`: flat rows with `repo`, `source`, `branch`, `state`, `age`, `viz`;
- `repo_outcomes`: each repo mapped to `SUCCESS` or `FAILURE`;
- `exit_code`: 0 only when the phase passes;
- `interrupted`: true for a cancel or ctrl+c;
- `fanout_id`, `viz_url`, `analytics_url`;
- `summary` and `snapshot`.

Use `repo_outcomes` when a repo failed before producing entry rows. Do not
infer repo failure only from `rows`; a repo can fail while all its entries are
marked passed.

Delete the old `fanout_results()` matching and the `payload["state"]`
checks. Delete the `Fanout:` line parser and the `/data` polling loop.

## 3. Replace cancel handling

The handle owns cancellation:

```python
run.cancel("operator interrupt")
run.close()
```

`cancel()` sets the cancellation event and terminates in-flight children. It
is idempotent. `close()` is also idempotent, terminates children that were
left serving after a normal phase, and shuts the page server.

The meta orchestrator still owns the main-thread signal handler. On
`KeyboardInterrupt`, call `cancel()` on every active handle, then close them.
The handle never installs a signal handler itself, so it is safe to run
phases from worker threads.

## 4. Replace the run-status text parser

Old code parsed lines such as `- Status:` and `- Subject:`.

```python
import json
import subprocess

proc = subprocess.run(
    ["fabriek", "run-status", str(pipeline), "--json"],
    capture_output=True,
    text=True,
)
data = json.loads(proc.stdout)
if data["status"] == "NO_RUN":
    ...
elif data["status"] == "ERROR":
    ...  # data["error"]
else:
    status = data["status"]
    subject = data["subject"]
```

A missing run prints `{"status": "NO_RUN"}` and exits 0. An error prints
`{"status": "ERROR", "error": "<message>"}` on stdout and exits 1. Text output
is unchanged for humans.

## 5. Replace the console meta view with one board

Create one board for the whole meta run, before starting phases. Declare every
story/phase row up front so the page knows the plan without discovery.

```python
from fabriek.api import ProgressBoard

board = ProgressBoard(
    repos=[story.name for story in stories],
    title="Meta run",
    labels={
        "repos": "Stories",
        "runs": "Phases",
        "passed": "Passed",
        "failed": "Failed",
    },
    show_analytics=False,   # meta rows are not a fanout history
    live_label="phase",
)

for story in stories:
    for phase in story.phases:
        board.entry_planned(story.name, phase.name)
```

As each phase runs:

```python
board.entry_started(story.name, phase.name, viz_url=run.viz_url)
board.entry_step(story.name, phase.name, phase.name)
```

On completion:

```python
board.entry_final(
    story.name,
    phase.name,
    state="passed",              # passed, failed, aborted, skipped
    viz_url=run.viz_url,
    started_at=phase.started_at,
    finished_at=phase.finished_at,
)
```

Call `repo_outcome()` once per configured group, after every row in that group
has a final state:

```python
board.repo_outcome(story.name, "SUCCESS")  # or "FAILURE"
```

At the end:

```python
board.finish(result.exit_code, result.interrupted)
board.close()
```

`ProgressBoard` rejects duplicate or empty group names. It also rejects rows
for groups or sources it does not know. Declare the full plan first.

If you close a phase page before the meta run ends, clear its link:

```python
board.clear_link(story.name, phase.name)
run.close()
```

Calling `entry_planned()` again for an existing row resets it for a re-run.

## 6. Per-story documents and concurrency

Do not share one documents tree across concurrent stories. Create one docs
root per story and pass that root to every task in the story. A shared root
with per-story symlinks is fragile: a task can resolve through the common path
and read another story's pinned plans, and concurrent stories can race on the
same link names.

The original script's pinned-docs pass already did the safe shape: one
temporary docs root per story, common files symlinked, only that story's
backlog copied real, and that root passed to the story's fanout. Keep that
shape.

Pass each story's docs root through `ManifestFanoutOptions.env` rather than
the process environment, so every concurrent phase in one process carries its
own value. For example the consumer's docs-directory variable:

```python
ManifestFanoutOptions(
    manifest=manifest,
    env={"CONSUMER_DOCS_ROOT": str(story.docs_root)},
)
```

`env` values are passed verbatim to the phase's child processes only. They do
not change the orchestrator's own environment and are not consulted by
manifest `${VAR}` expansion. Use absolute paths, because each child runs with
its repo root as the working directory. `env_file` remains process-global and
is not a concurrency isolation path: concurrent phases that need different
document roots must use `env`, not `env_file`.

Validate containment: every task path must resolve inside its story's docs
root. Do not rely on symlink shadowing for isolation.

## 7. What stays consumer-side

These remain in the orchestrator:

- manifest loading and task validation;
- plan and design readiness checks;
- `prepare_task` worktrees, commits, and tree checks;
- QA agent prompts, clean sources, and verdict validation;
- `gh` PR creation, updates, reviewers, and audit appends;
- walkthrough prompts and developer interaction;
- QA locking across stories.

The fabriek API replaces the phase fanout lifecycle and the meta progress
page only. It does not publish PRs or run QA.

## 8. Migration order

1. Add the `fabriek.api` import and `ManifestFanoutOptions`.
2. Replace `_run_fanout()` with `ManifestFanoutRun.start()` and `wait()`.
3. Replace `fanout_results()` with `result.rows` and
   `result.repo_outcomes`.
4. Replace `run-status` text parsing with `--json`.
5. Add `ProgressBoard` and remove the console URL printing and `visualizers`
   map.
6. Run the existing orchestrator checks and compare one story against the old
   path before deleting the old code.

## Pitfalls

- `keep_alive=False` closes the phase page at `wait()`. Use `keep_alive=True`
  or clear the meta link.
- `open_browser=False` still serves the phase page and child DAGs.
- `cancel()` after a normal finish is a no-op; `close()` owns terminating
  keep-alive children.
- Explicit `fanout_id` values must be one URL-safe path segment.
- `ProgressBoard` rows must be declared before they are started or finished.
- `repo_outcome()` is per configured group, not per phase row.
- A `FanoutResult` snapshot reflects the interrupted state after a cancel or
  ctrl+c; do not read the snapshot before `wait()` returns.

# Programmatic API

`fabriek.api` exposes one cross-repo fanout phase and one progress board as
Python objects. It is a thin facade over the CLI fanout path: the phase page,
the child run graphs, the history server, and the in-repo run DAGs are the
same code paths `fabriek fanout` uses. Consumer code imports only
`fabriek.api`; the engine progress internals stay private.

```python
from fabriek.api import ManifestFanoutOptions, ManifestFanoutRun

run = ManifestFanoutRun(ManifestFanoutOptions(
    manifest="fabriek/.fanout.yaml",
    start_page=True,
    open_browser=False,
    keep_alive=True,
))
run.start()
result = run.wait()
print(result.summary)
for row in result.rows:
    print(row["repo"], row["source"], row["state"])
run.close()
```

## Import surface

| Name | Role |
| --- | --- |
| `ManifestFanoutOptions` | Frozen options for one phase. |
| `ManifestFanoutRun` | Single-use lifecycle handle for one phase. |
| `FanoutResult` | Terminal result: rows, per-repo outcomes, exit code, summary, snapshot. |
| `FanoutRow` | One flattened row (`repo`, `source`, `branch`, `state`, `age`, `viz`). |
| `ProgressBoard` | The public primitive for one external meta page. |
| `FanoutUsageError` | The usage error raised by setup, with an `exit_code`. |

`FanoutProgress`, `ProgressRepo`, `new_fanout_id`, `unique_fanout_id`, and
`start_history` are engine internals and are not exported.

## Options

`ManifestFanoutOptions` is a frozen dataclass:

| Field | Default | Meaning |
| --- | --- | --- |
| `manifest` | required | Path to the fanout manifest. |
| `base_ref` | `"HEAD"` | Git ref every repo branches from. |
| `worktree_root` | `None` | Parent directory for worktrees; expanded and resolved like the CLI. |
| `env_file` | `None` | Host env file loaded with each repo root as a workspace boundary. |
| `backend` | `None` | Explicit backend; otherwise the pipeline default is resolved. |
| `max_attempts` | `None` | Forwarded to every child run. |
| `viz_port` | `8321` | Preferred phase-page port; `0` picks any free port. |
| `start_page` | `True` | Serve the phase page and history server. |
| `open_browser` | `False` | Browser behaviour (see below). |
| `keep_alive` | `False` | Keep the phase page serving until `close()`. |
| `fanout_id` | `None` | Explicit id; `None` allocates a process-unique id. |
| `env` | `None` | Immutable per-run environment applied to this phase's child processes only. |
| `home_url` | `None` | Home link target for the phase page and its child graphs. |

`open_browser` has three behaviours:

- `False` (the default): no browser opens, but the phase page and child graph
  pages are still served.
- `True`: the phase page opens; child graph pages never auto-open.
- `None`: the CLI rule. A single manifest entry opens the child graph; multiple
  entries open the phase page and no child.

With `start_page=False` no page exists: there is no page URL, `on_ready` is
not called, and `open_browser` is ignored.

`home_url` points the Home link on the phase page and on every nested child
graph at an outer page, such as a `ProgressBoard`. Child runs receive it as
their landing URL, so a slice graph links back to the board rather than to the
phase page. `None` keeps the existing behaviour: the phase page links to `/`
on its own server, and a child graph links to its phase page when one exists
(or to `/` on its own server when the phase has no page).

## Lifecycle

`ManifestFanoutRun` is single-use. It never installs a signal handler.

- `start(*, on_ready=None)` performs setup under a lifecycle lock, creates the
  page when `start_page` is true, then calls `on_ready(viz_url,
  analytics_url)` outside the lock. The callback may call `close()`; it must
  not call `wait()` because the worker has not spawned yet. Then it starts one
  daemon worker and, when the browser decision says so, opens the phase page.
  A second `start()` raises `RuntimeError`.
- `wait(timeout=None)` joins the worker and returns a `FanoutResult`. A
  timeout raises `TimeoutError` without closing the page or returning a
  partial result. A `KeyboardInterrupt` cancels the run and returns an
  interrupted result with exit code `1`. `keep_alive=False` closes the page
  after `wait()`.
- `cancel(reason="cancelled")` sets the cancellation event and terminates
  in-flight children while the worker is live. After a normal finish it is a
  no-op, because `close()` owns termination of children that stay alive for
  drill-down.
- `close()` is idempotent. It stops the worker within the termination grace,
  terminates every remaining child, and shuts the page server. A worker that
  will not stop within the grace still has its children and page shut down,
  then `close()` raises `RuntimeError`.

Properties expose `fanout_id`, `viz_url`, `analytics_url`, `snapshot`,
`result`, `started`, and `closed`. `snapshot` and `result` are `None` before a
run completes.

`FanoutResult.repo_outcomes` maps each repo to `SUCCESS` or `FAILURE`, so a
repo that failed before producing entries stays visible even when every flat
row reads `PASSED`.

## Signals

API callers own signals. The handle always calls the process layer with
`install_signal=False`, so it is safe from any thread. The CLI wrapper
installs a SIGTERM handler that cancels the run and exits like a SIGTERM.

## Environment files

`_load_env_file` writes process-global `os.environ`. Concurrent phases with
different env files in one process are therefore unsupported: use one env
file per process. A later phase with a different file does not replace values
that are already set.

## Per-run environment

`env` gives one phase its own environment mapping for the child processes it
spawns. Keys and values must be strings, an empty mapping normalizes to
`None`, and the mapping is frozen at construction, so a later change to the
caller's dict does not affect the phase. It never writes `os.environ`, so
concurrent phases in one process can each carry different values.

- **Child-only.** Values reach each repo child process and, through it, the
  entry grandchildren that child spawns. They do not reach fabriek's own
  process environment. The mapping is not consulted by manifest `${VAR}`
  expansion, which reads `os.environ` before any child starts.
- **Precedence.** A child's environment starts from the parent environment,
  then applies `env`, then sets the fanout protocol variables. The protocol
  variables always win, and a mapping that names one (`FABRIEK_FANOUT_*`) is
  rejected at construction.
- **Absolute paths.** Each child runs with its repo root as the working
  directory, so a path value must be absolute to resolve to the same target
  in every repo.
- **Concurrency.** Two phases with different `env` mappings never see each
  other's values when neither phase uses `env_file`. `env_file` remains
  process-global, so concurrent phases with different env files still need
  separate processes.

## Progress boards

`ProgressBoard` publishes one external meta page through the existing
`/fanout/<id>` page and history server:

```python
from fabriek.api import ProgressBoard

board = ProgressBoard(
    repos=["alpha", "beta"],
    title="Delivery",
    labels={"repos": "Stories", "runs": "Phases"},
    show_analytics=False,
    hint="",
    live_label="phase",
)
board.entry_planned("alpha", "phase-1", label="first phase")
board.entry_started("alpha", "phase-1", viz_url=phase_url)
board.entry_final("alpha", "phase-1", state="passed")
board.repo_outcome("alpha", "success")
board.finish()
print(board.url)
board.close()
```

- `repos` are opaque row-group names. Every row method requires one of them
  and raises `ValueError` otherwise, so a typo never creates an invisible row.
- `add_repo(name)` adds a row group after the board is live. The name must be
  non-empty and unique.
- `show_placeholders=False` starts every group with no row. Plan rows as they
  become known instead of showing a `(resolving)` placeholder until the first
  one arrives. The default is `True`.
- `home_url` gives the board page and its history page an outer Home link, so
  a nested page can return to a top-level board.
- A planned row is `pending` until `entry_started` makes it `running`.
  `entry_started` and `entry_step` return `False` for an unplanned source;
  `entry_final` raises `ValueError` for one. Plan every row before a phase
  starts.
- `repo_outcome` records a group result after every row in the group is final.
  It raises `RuntimeError` while only the placeholder row exists. Call
  `entry_final` per row, then one `repo_outcome` per group.
- `entry_planned` on an existing row resets it to `PENDING` and clears its
  step, link, and terminal timestamps, so a re-plan cannot reuse a stale
  terminal state.
- `clear_link` empties a row's drill-down link, for closing a phase whose page
  is gone.
- State names (`passed`, `failed`, `aborted`, `skipped`) and repo outcomes
  (`success`, `failure`) are case-insensitive and normalized.
- `finish()` stops polling; the server keeps serving until `close()`.

`show_analytics=False` hides the Analytics column and the Analytics nav link.
`hint=""` hides the CLI-only ctrl+c note. `live_label` defaults to `phase`, so
live links read as phase drill-downs; phase pages keep the `graph` label.

## Page reuse and drill-down

A phase handle serves its page and its child run graphs. Children receive an
ephemeral port through the existing child flags, so each in-repo run DAG is
served and the phase page links to it. The meta page links to the phase page.
Set `home_url` on the board or the phase options when nested pages should link
back to an outer page.

Start each phase with `keep_alive=True` and keep the handle until the meta run
ends, then close every phase handle together. That keeps the phase page and
its run DAGs available for drill-down. If a caller closes a phase at phase
end, it must clear that phase's live link on the meta page with
`clear_link`.

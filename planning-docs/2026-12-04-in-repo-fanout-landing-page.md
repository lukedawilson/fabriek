# In-repo fanout landing page - intent

**Status:** Captured for a future unit. This is not an implementation plan.

**Date:** 2026-12-04

## Intent

Make the live fanout landing page available for ordinary in-repo fanout, not
only for cross-repo `fabriek fanout <manifest>`.

Today the page is served only when `repo_fanout.py` passes a `FanoutProgress`
to `serve_history(fanout=...)`. An in-repo run uses `fanout.py`, starts child
live graph servers, and never starts the landing page.

## Estimate

Moderate, not trivial: roughly 1-2 days, 5-7 files, and 200-400 lines
including tests. The page itself already exists, so the work is mostly shared
plumbing, lifecycle, and tests.

## Reusable pieces

- `FANOUT_PAGE`, the `/fanout/<id>` routes, and the polling client.
- `FanoutProgress`, which already holds rows, events, summary, and final state.
- In-repo `_execute`, which already knows every plan entry, child state, viz
  URL, and outcome.

## Checklist

1. Extract `FanoutProgress` and history-server startup from `repo_fanout.py`
   into a shared module, so `fanout.py` does not import `repo_fanout.py` and
   create a circular import.
2. Add parent history-server startup, the Fanout URL line, browser open,
   keep-alive, and shutdown in `finally` to in-repo `_run_fanout`.
3. Feed `entry_planned`, `entry_started`, `entry_final`, and `finish` events
   directly from `_execute`, instead of relying on cross-repo child protocol
   lines.
4. Pass `FABRIEK_FANOUT_ID` and `FABRIEK_FANOUT_LANDING_URL` to child graph
   servers so their pages link back and do not auto-open separate tabs.
5. Keep `--no-viz` and `--dry-run` free of any server, and cover the existing
   signal and keep-alive paths with tests.
6. Add single-repo tests and docs: one planned row, one entry, live URL,
   finish, no-viz, dry-run, and browser-open behavior.

## Out of scope

- Changing the cross-repo manifest or its nested execution model.
- Designing a new page or new visual treatment.
- A static landing page without live child links.

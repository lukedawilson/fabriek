"""Retention CronJob: delete expired runs in one idempotent pass (ID-9).

Deletes the run store rows for a run whose retention window has passed. The
namespace and PVC deletion is driven by the same run records (the control
plane owns those objects); retention never touches consumer git history.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone

from .run_store import RunStore, RunState, TERMINAL_STATES


def expired_run_ids(store: RunStore, *, days: int,
                    now: datetime | None = None) -> list[str]:
    current = now or datetime.now(timezone.utc)
    cutoff = current - timedelta(days=days)
    expired: list[str] = []
    for run in store.list_runs(states=TERMINAL_STATES):
        if not run.completed_at:
            continue
        try:
            completed = datetime.fromisoformat(run.completed_at)
        except ValueError:
            continue
        if completed < cutoff:
            expired.append(run.run_id)
    return expired


def apply_retention(store: RunStore, *, days: int,
                    now: datetime | None = None) -> list[str]:
    removed: list[str] = []
    for run_id in expired_run_ids(store, days=days, now=now):
        if store.delete_run(run_id):
            removed.append(run_id)
    return removed


def _main() -> int:
    import os
    parser = argparse.ArgumentParser(prog="fabriek cluster retention")
    parser.add_argument("--store", default=os.environ.get("FABRIEK_RUN_STORE"))
    parser.add_argument(
        "--days", type=int,
        default=int(os.environ.get("FABRIEK_RETENTION_DAYS", "30")))
    args = parser.parse_args()
    if not args.store:
        raise SystemExit("FABRIEK_RUN_STORE is not set")
    removed = apply_retention(RunStore(args.store), days=args.days)
    print(f"retention removed {len(removed)} run(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())

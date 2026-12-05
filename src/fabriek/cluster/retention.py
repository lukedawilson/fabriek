"""Retention CronJob: delete expired runs in one idempotent pass (ID-9).

The deployed CronJob talks to the submission API, not the SQLite file: the
API is the only writer in the deployed shape (TS-6.4, NFR-Q4). A direct-store
mode remains for local use and tests. Retention never touches consumer git
history.
"""

from __future__ import annotations

import argparse
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from .run_store import (RunStore, TERMINAL_STATES, is_current_run,
                        is_legacy_run, legacy_resources_retired)

logger = logging.getLogger("fabriek.cluster.retention")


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


def _legacy_retirement_blocked(run: dict[str, Any]) -> bool:
    """An unmarked legacy row must never be swept by the new retention pass.

    Its old namespace/PVC may hold the only copy of its artifacts, and the
    shared sandbox must not be guessed at. Only the operator direct-store
    marker (written after archive and absence checks) unlocks deletion.
    """
    overrides = run.get("overrides") or {}
    return is_legacy_run(overrides) and not legacy_resources_retired(overrides)


def apply_retention(store: RunStore, *, days: int,
                    now: datetime | None = None) -> list[str]:
    removed: list[str] = []
    for run_id in expired_run_ids(store, days=days, now=now):
        run = store.get_run(run_id)
        if run is None:
            continue
        if is_current_run(run.overrides):
            logger.error(
                "current version-2 run %s must be deleted through the API so "
                "its per-run NetworkPolicy is removed; direct-store retention "
                "refuses it", run_id)
            continue
        if _legacy_retirement_blocked({"overrides": run.overrides}):
            logger.error(
                "legacy run %s has no verified resource-retirement marker; "
                "preserving it for the operator direct-store command", run_id)
            continue
        if store.delete_run(run_id):
            removed.append(run_id)
    return removed


def _expired_among(runs: list[dict[str, Any]], *, days: int,
                   now: datetime | None = None) -> list[str]:
    current = now or datetime.now(timezone.utc)
    cutoff = current - timedelta(days=days)
    expired: list[str] = []
    for run in runs:
        completed_at = run.get("completed_at")
        if not completed_at:
            continue
        try:
            completed = datetime.fromisoformat(completed_at)
        except ValueError:
            continue
        if completed < cutoff:
            expired.append(str(run["run_id"]))
    return expired


def apply_retention_via_api(

        base_url: str, *, days: int, now: datetime | None = None,
        cleanup: Callable[[dict[str, Any]], None] | None = None,
        token: str | None = None) -> list[str]:

    """Delete expired runs through the submission API (the only writer).

    ``cleanup`` removes each run's cluster resources (namespace, PVC, workspace,
    audit, logs) before its store rows are deleted (ID-9). Cleanup runs first so
    a failure leaves the run discoverable for the next idempotent pass rather
    than leaking a namespace forever.
    """
    from .workers import ApiClient

    client = ApiClient(base_url, token=token)
    runs = client.list_runs(states=TERMINAL_STATES)
    by_id = {str(run["run_id"]): run for run in runs}
    removed: list[str] = []
    for run_id in _expired_among(runs, days=days, now=now):
        if is_current_run(by_id[run_id].get("overrides") or {}):
            # Current rows delete through the API route, which removes the
            # per-run policy before the store row.
            pass
        elif _legacy_retirement_blocked(by_id[run_id]):
            logger.error(
                "legacy run %s has no verified resource-retirement marker; "
                "preserving it for the operator direct-store command", run_id)
            continue
        if cleanup is not None:
            try:
                cleanup(by_id[run_id])
            except Exception as exc:  # noqa: BLE001 - retried next pass
                logger.error("retention cleanup failed for run %s: %s",
                             run_id, exc)
                continue
        if client.delete_run(run_id):
            removed.append(run_id)
    return removed


def _main() -> int:
    parser = argparse.ArgumentParser(prog="fabriek cluster retention")
    parser.add_argument("--store", default=os.environ.get("FABRIEK_RUN_STORE"))
    parser.add_argument("--api-url", default=os.environ.get("FABRIEK_API_URL"))
    parser.add_argument(
        "--api-token", default=os.environ.get("FABRIEK_API_TOKEN"))
    parser.add_argument(
        "--days", type=int,
        default=int(os.environ.get("FABRIEK_RETENTION_DAYS", "30")))
    parser.add_argument(
        "--mark-legacy-retired", action="append", metavar="RUN_ID",
        default=None,
        help="operator-only direct-store: mark explicitly named, verified "
             "legacy runs so retention may collect them")
    args = parser.parse_args()
    if args.mark_legacy_retired:
        if args.api_url or not args.store:
            raise SystemExit(
                "--mark-legacy-retired is a direct-store operator command; "
                "pass --store and no --api-url")
        store = RunStore(args.store)
        try:
            marked = store.mark_legacy_resources_retired(
                args.mark_legacy_retired)
        finally:
            store.close()
        print(f"marked {len(marked)} legacy run(s) retired")
        return 0
    if args.api_url:
        from .workers import cleanup_run_resources

        token = (args.api_token or "").strip()
        if not token:
            raise SystemExit(
                "FABRIEK_API_TOKEN is not set: retention talks to the "
                "submission API with its dedicated ServiceAccount token")
        removed = apply_retention_via_api(
            args.api_url, days=args.days, cleanup=cleanup_run_resources,
            token=token)

    elif args.store:
        removed = apply_retention(RunStore(args.store), days=args.days)
    else:
        raise SystemExit(
            "set FABRIEK_API_URL (deployed) or FABRIEK_RUN_STORE (local)")
    print(f"retention removed {len(removed)} run(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())

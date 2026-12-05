"""SQLite run store: the queue and the append-only run record (unit 6).

The submission API is the only writer in the deployed control plane; workers
reach the store through the API. The store itself owns its SQLite connection
and all row mapping, so there is no separate data-access layer.

Leasing follows NFR-6.4: a worker claims a run by writing its id and a
heartbeat timestamp, and the lease expires after 30 seconds without a
heartbeat (workers send one every 10 seconds). Re-adoption resumes from the
last completed step.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Iterable

HEARTBEAT_INTERVAL = 10.0
LEASE_EXPIRY = 30.0
# The exact current cluster submission contract. Absent, 1, and any future
# value are non-current: v1 is read-only history and unknown versions fail
# closed (084).
CURRENT_SUBMISSION_VERSION = 2


class StoreError(RuntimeError):
    """A run-store operation violated a business rule."""


class StaleLeaseError(StoreError):
    """A write presented a fencing token that no longer owns the run."""


class RunState(str, Enum):
    SUBMITTED = "SUBMITTED"
    CLONING = "CLONING"
    PROVISIONING = "PROVISIONING"
    READY = "READY"
    RUNNING = "RUNNING"
    SYNC_BACK = "SYNC_BACK"
    COMMIT = "COMMIT"
    PR_OPEN = "PR_OPEN"
    PR_COMMENT = "PR_COMMENT"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class StepState(str, Enum):
    PENDING = "PENDING"
    POD_PENDING = "POD_PENDING"
    POD_RUNNING = "POD_RUNNING"
    GATE_REVIEW = "GATE_REVIEW"
    PASSED = "PASSED"
    FAILED = "FAILED"
    RETRYING = "RETRYING"


TERMINAL_STATES = {RunState.COMPLETED, RunState.FAILED, RunState.CANCELLED}
# Re-adoption (NFR-6.4): a worker that died mid-run leaves the run in whatever
# state it reached (CLONING/PROVISIONING/SYNC_BACK/COMMIT included), so every
# non-terminal state must be claimable once its lease expires.
CLAIMABLE_STATES = frozenset(
    state for state in RunState if state not in TERMINAL_STATES)

# The lifecycle is a directed chain. CANCEL and FAIL are allowed from every
# non-terminal state (the API cancel route and a worker failure transition);
# same-state writes stay allowed because a re-adoption appends a resume event.
_ALLOWED_TRANSITIONS: dict[RunState, frozenset[RunState]] = {
    RunState.SUBMITTED: frozenset({RunState.CLONING}),
    RunState.CLONING: frozenset({RunState.PROVISIONING}),
    RunState.PROVISIONING: frozenset({RunState.READY}),
    RunState.READY: frozenset({RunState.RUNNING}),
    RunState.RUNNING: frozenset({RunState.SYNC_BACK}),
    RunState.SYNC_BACK: frozenset({RunState.COMMIT}),
    RunState.COMMIT: frozenset({RunState.PR_OPEN, RunState.COMPLETED}),
    RunState.PR_OPEN: frozenset({RunState.PR_COMMENT, RunState.COMPLETED}),
    RunState.PR_COMMENT: frozenset({RunState.COMPLETED}),
}

_RUN_ID_RE = __import__("re").compile(r"^(?=.{1,51}$)[a-z0-9]+(?:-[a-z0-9]+)*$")
RUN_ID_MAX_LENGTH = 51


def validate_run_id(run_id: str) -> str:
    """A run id is a DNS-1123 label after the ``fabriek-run-`` prefix.

    The namespace ``fabriek-run-{id}`` is capped at 63 characters, so the id
    itself is capped at 51; the dotted/traversal/absolute shapes are refused at
    the API boundary before they reach a path or a namespace.
    """
    text = str(run_id or "")
    if not _RUN_ID_RE.fullmatch(text):
        raise StoreError(
            f"invalid run id {text!r}: use 1-51 characters matching "
            "^[a-z0-9]+(-[a-z0-9]+)*$")
    return text


GIT_REF_MAX_LENGTH = 255
_GIT_REF_RE = __import__("re").compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
_GIT_SHA_RE = __import__("re").compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")


def validate_repo_url(repo_url: str) -> str:
    """A submission's repo must be an https remote (DDD: loud entry check).

    SSH and other schemes are refused here, matching ``authenticated_url``'s
    clone-time refusal, so a bad remote never reaches git.
    """
    text = str(repo_url or "")
    if not text:
        raise ValueError("a submission must carry a repo url")
    if text.startswith("-") or not text.startswith("https://"):
        raise ValueError(
            f"invalid repo url {text!r}: use an https:// remote")
    if len(text) <= len("https://") or any(ch.isspace() for ch in text):
        raise ValueError(
            f"invalid repo url {text!r}: use an https:// remote")
    return text


def validate_git_ref(git_ref: str) -> str:
    """A ref is a branch or tag name, never a git option or a traversal."""
    text = str(git_ref or "")
    if not text:
        raise ValueError("a submission must carry a git ref")
    if len(text) > GIT_REF_MAX_LENGTH:
        raise ValueError(
            f"invalid git ref {text!r}: longer than {GIT_REF_MAX_LENGTH} "
            "characters")
    if ".." in text or not _GIT_REF_RE.fullmatch(text):
        raise ValueError(
            f"invalid git ref {text!r}: use a branch or tag name")
    return text


def validate_git_sha(git_sha: str) -> str:
    """An explicit commit sha is 40 (sha1) or 64 (sha256) lowercase hex."""
    text = str(git_sha or "")
    if not _GIT_SHA_RE.fullmatch(text):
        raise ValueError(
            f"invalid git sha {text!r}: expected 40 or 64 lowercase hex "
            "characters")
    return text


def submission_version(overrides: dict[str, Any] | None) -> Any:
    return (overrides or {}).get("submission_version")


def is_current_run(overrides: dict[str, Any] | None) -> bool:
    """The exact current predicate: ``submission_version == 2``.

    There is no "below 2" shortcut and no acceptance of a future value; an
    absent, v1, or v3 row is not current.
    """
    return submission_version(overrides) == CURRENT_SUBMISSION_VERSION


def is_legacy_run(overrides: dict[str, Any] | None) -> bool:
    """Every non-current row is read-only history."""
    return not is_current_run(overrides)


def retirement_marker_eligible(overrides: dict[str, Any] | None) -> bool:
    """The operator retirement marker accepts absent/version-1 rows only.

    A version 2 row uses the normal API cleanup path; v3 or any unknown value
    fails closed because its resources are not understood.
    """
    version = submission_version(overrides)
    return version is None or version == 1


def legacy_resources_retired(overrides: dict[str, Any] | None) -> bool:
    return bool((overrides or {}).get("legacy_resources_retired"))


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def _check_transition(current: RunState, target: RunState) -> None:
    """Reject a move out of a terminal state or a backwards/skipped move.

    Cancel and failure are legal from every non-terminal state; a same-state
    write is legal because re-adoption appends a resume event.
    """
    if current == target:
        return
    if current in TERMINAL_STATES:
        raise StoreError(
            f"run is {current.value} and cannot move to {target.value}")
    if target in (RunState.CANCELLED, RunState.FAILED):
        return
    if target not in _ALLOWED_TRANSITIONS.get(current, frozenset()):
        raise StoreError(
            f"illegal transition {current.value} -> {target.value}")


def _parse_json(value: str | None, default: Any) -> Any:
    if not value:
        return default
    return json.loads(value)


@dataclass(frozen=True)
class Run:
    run_id: str
    tenant_id: str
    owner_id: str
    repo_url: str
    git_ref: str
    pipeline_path: str | None
    state: RunState
    branch: str | None
    worker_id: str | None
    lease_heartbeat: float | None
    created_at: str
    completed_at: str | None
    secret_refs: tuple[str, ...] = ()
    overrides: dict[str, Any] = field(default_factory=dict)
    fencing_token: str | None = None
    lease_epoch: int = 0
    commit_sha: str | None = None

    def lease_expired(self, now: float | None = None) -> bool:
        if self.lease_heartbeat is None:
            return True
        current = time.time() if now is None else now
        return (current - self.lease_heartbeat) > LEASE_EXPIRY

    def claimable(self, now: float | None = None) -> bool:
        return self.state in CLAIMABLE_STATES and self.lease_expired(now)


@dataclass(frozen=True)
class StepRecord:
    run_id: str
    step_name: str
    state: StepState
    pod_name: str | None
    pod_namespace: str | None
    image_digest: str | None
    attempt: int
    started_at: str | None
    finished_at: str | None
    exit_code: int | None
    log_ref: str | None
    gate_verdict: str | None


_RUN_COLUMNS = (
    "run_id, tenant_id, owner_id, repo_url, git_ref, pipeline_path, state, "
    "branch, worker_id, lease_heartbeat, created_at, completed_at, "
    "secret_refs, overrides, fencing_token, lease_epoch, commit_sha"
)


def _run_from_row(row: sqlite3.Row) -> Run:
    return Run(
        run_id=row["run_id"], tenant_id=row["tenant_id"],
        owner_id=row["owner_id"], repo_url=row["repo_url"],
        git_ref=row["git_ref"], pipeline_path=row["pipeline_path"],
        state=RunState(row["state"]), branch=row["branch"],
        worker_id=row["worker_id"], lease_heartbeat=row["lease_heartbeat"],
        created_at=row["created_at"], completed_at=row["completed_at"],
        secret_refs=tuple(_parse_json(row["secret_refs"], [])),
        overrides=_parse_json(row["overrides"], {}),
        fencing_token=row["fencing_token"],
        lease_epoch=int(row["lease_epoch"] or 0),
        commit_sha=row["commit_sha"])


def _step_from_row(row: sqlite3.Row) -> StepRecord:
    return StepRecord(
        run_id=row["run_id"], step_name=row["step_name"],
        state=StepState(row["state"]), pod_name=row["pod_name"],
        pod_namespace=row["pod_namespace"],
        image_digest=row["image_digest"], attempt=row["attempt"],
        started_at=row["started_at"], finished_at=row["finished_at"],
        exit_code=row["exit_code"], log_ref=row["log_ref"],
        gate_verdict=row["gate_verdict"])


class RunStore:
    """The run store: runs, append-only step results, and state events."""

    def __init__(self, path: str | Path, *, read_only: bool = False):
        self._path = str(path)
        self._lock = threading.RLock()
        self.read_only = read_only
        if read_only:
            # Viz is a reader: open the file read-only so the submission API
            # stays the only writer (TS-6.4, NFR-Q4). No WAL pragma and no
            # schema creation, both of which write.
            uri = f"file:{Path(self._path).resolve()}?mode=ro"
            self._conn = sqlite3.connect(uri, uri=True,
                                         check_same_thread=False)
        else:
            self._conn = sqlite3.connect(self._path, check_same_thread=False)
            self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.row_factory = sqlite3.Row
        if not read_only:
            self._init_schema()

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    owner_id TEXT NOT NULL,
                    repo_url TEXT NOT NULL,
                    git_ref TEXT NOT NULL,
                    pipeline_path TEXT,
                    state TEXT NOT NULL,
                    branch TEXT,
                    worker_id TEXT,
                    lease_heartbeat REAL,
                    created_at TEXT NOT NULL,
                    completed_at TEXT,
                    secret_refs TEXT NOT NULL DEFAULT '[]',
                    overrides TEXT NOT NULL DEFAULT '{}',
                    fencing_token TEXT,
                    lease_epoch INTEGER NOT NULL DEFAULT 0,
                    commit_sha TEXT
                );
                CREATE TABLE IF NOT EXISTS steps (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    step_name TEXT NOT NULL,
                    attempt INTEGER NOT NULL,
                    state TEXT NOT NULL,
                    pod_name TEXT,
                    pod_namespace TEXT,
                    image_digest TEXT,
                    started_at TEXT,
                    finished_at TEXT,
                    exit_code INTEGER,
                    log_ref TEXT,
                    gate_verdict TEXT
                );
                CREATE INDEX IF NOT EXISTS steps_lookup
                    ON steps (run_id, step_name, attempt);
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    state TEXT NOT NULL,
                    at TEXT NOT NULL,
                    detail TEXT
                );
                """
            )
            self._migrate_steps_append_only()
            self._migrate_run_columns()

    def _migrate_steps_append_only(self) -> None:
        """Upgrade a pre-append-only steps table in place.

        Older stores keyed steps on (run_id, step_name, attempt) and rewrote a
        row on every transition. Rebuild as an append-only log, preserving the
        latest row per key.
        """
        columns = {row["name"] for row in self._conn.execute(
            "PRAGMA table_info(steps)").fetchall()}
        if "id" in columns:
            return
        self._conn.executescript(
            """
            ALTER TABLE steps RENAME TO steps_legacy;
            CREATE TABLE steps (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                step_name TEXT NOT NULL,
                attempt INTEGER NOT NULL,
                state TEXT NOT NULL,
                pod_name TEXT,
                pod_namespace TEXT,
                image_digest TEXT,
                started_at TEXT,
                finished_at TEXT,
                exit_code INTEGER,
                log_ref TEXT,
                gate_verdict TEXT
            );
            INSERT INTO steps (run_id, step_name, attempt, state, pod_name,
                               pod_namespace, image_digest, started_at,
                               finished_at, exit_code, log_ref, gate_verdict)
                SELECT run_id, step_name, attempt, state, pod_name,
                       pod_namespace, image_digest, started_at, finished_at,
                       exit_code, log_ref, gate_verdict FROM steps_legacy;
            DROP TABLE steps_legacy;
            CREATE INDEX IF NOT EXISTS steps_lookup
                ON steps (run_id, step_name, attempt);
            """
        )

    def _migrate_run_columns(self) -> None:
        """Add the fencing/commit columns to an existing v1 database in place.

        SQLite has no ``ADD COLUMN IF NOT EXISTS``, so read the table shape and
        add only what is missing. This keeps an existing ``runs.sqlite`` from
        failing with ``no such column`` after the upgrade.
        """
        columns = {row["name"] for row in self._conn.execute(
            "PRAGMA table_info(runs)").fetchall()}
        additions = {
            "fencing_token": "TEXT",
            "lease_epoch": "INTEGER NOT NULL DEFAULT 0",
            "commit_sha": "TEXT",
        }
        for name, ddl in additions.items():
            if name not in columns:
                self._conn.execute(f"ALTER TABLE runs ADD COLUMN {name} {ddl}")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # -- submission -----------------------------------------------------

    def submit_run(self, *, tenant_id: str, owner_id: str, repo_url: str,
                   git_ref: str, pipeline_path: str | None = None,
                   secret_refs: Iterable[str] = (),
                   overrides: dict[str, Any] | None = None,
                   run_id: str | None = None) -> Run:
        if not tenant_id:
            raise StoreError("a run request must carry a tenant id")
        if not owner_id:
            raise StoreError("a run request must carry an owner id")
        if not repo_url:
            raise StoreError("a run request must carry a repo url")
        run_id = run_id or uuid.uuid4().hex
        created = _utcnow()
        with self._lock, self._conn:
            if self.get_run(run_id) is not None:
                raise StoreError(f"a run with id {run_id!r} already exists")
            self._conn.execute(
                f"INSERT INTO runs ({_RUN_COLUMNS}) VALUES "
                "(?, ?, ?, ?, ?, ?, ?, NULL, NULL, NULL, ?, NULL, ?, ?, "
                "NULL, 0, NULL)",
                (run_id, tenant_id, owner_id, repo_url, git_ref,
                 pipeline_path, RunState.SUBMITTED.value, created,
                 json.dumps(list(secret_refs)),
                 json.dumps(overrides or {})))
            self._append_event(run_id, RunState.SUBMITTED, "submitted")
        return self.get_run(run_id)

    # -- reads ----------------------------------------------------------

    def get_run(self, run_id: str) -> Run | None:
        with self._lock:
            row = self._conn.execute(
                f"SELECT {_RUN_COLUMNS} FROM runs WHERE run_id = ?",
                (run_id,)).fetchone()
        return _run_from_row(row) if row else None

    def all_run_ids(self) -> list[str]:
        with self._lock:
            rows = self._conn.execute("SELECT run_id FROM runs").fetchall()
        return [row["run_id"] for row in rows]

    def list_runs(self, *, tenant_id: str | None = None,
                  owner_id: str | None = None,
                  states: Iterable[RunState] | None = None) -> list[Run]:
        clauses: list[str] = []
        params: list[Any] = []
        if tenant_id is not None:
            clauses.append("tenant_id = ?")
            params.append(tenant_id)
        if owner_id is not None:
            clauses.append("owner_id = ?")
            params.append(owner_id)
        if states:
            values = [state.value for state in states]
            clauses.append("state IN (" + ",".join("?" * len(values)) + ")")
            params.extend(values)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock:
            rows = self._conn.execute(
                f"SELECT {_RUN_COLUMNS} FROM runs{where} "
                "ORDER BY created_at DESC", params).fetchall()
        return [_run_from_row(row) for row in rows]

    def steps_for_run(self, run_id: str) -> list[StepRecord]:
        """The current result per (step, attempt): the latest appended row.

        The table is append-only, so intra-attempt transitions
        (POD_PENDING -> POD_RUNNING -> PASSED) are separate rows; this
        projection collapses them to the most recent state per attempt.
        """
        with self._lock:
            rows = self._conn.execute(
                "SELECT s.* FROM steps s JOIN ("
                "  SELECT run_id, step_name, attempt, MAX(id) AS latest_id"
                "  FROM steps WHERE run_id = ?"
                "  GROUP BY run_id, step_name, attempt) m"
                " ON s.id = m.latest_id ORDER BY s.attempt, s.id",
                (run_id,)).fetchall()
        return [_step_from_row(row) for row in rows]

    def step_history(self, run_id: str,
                     step_name: str | None = None) -> list[StepRecord]:
        """Every appended step row in order (append-only audit view)."""
        with self._lock:
            if step_name is None:
                rows = self._conn.execute(
                    "SELECT * FROM steps WHERE run_id = ? ORDER BY id",
                    (run_id,)).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM steps WHERE run_id = ? AND step_name = ? "
                    "ORDER BY id", (run_id, step_name)).fetchall()
        return [_step_from_row(row) for row in rows]

    def events_for_run(self, run_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT state, at, detail FROM events WHERE run_id = ? "
                "ORDER BY id", (run_id,)).fetchall()
        return [dict(row) for row in rows]

    def pending_depth(self) -> int:
        placeholders = ",".join("?" * len(CLAIMABLE_STATES))
        values = [state.value for state in CLAIMABLE_STATES]
        with self._lock:
            row = self._conn.execute(
                f"SELECT COUNT(*) AS n FROM runs WHERE state IN ({placeholders})",
                values).fetchone()
        return int(row["n"])

    # -- leasing --------------------------------------------------------

    def claim_run(self, worker_id: str, *, now: float | None = None,
                  tenant_id: str | None = None) -> Run | None:
        if not worker_id:
            raise StoreError("a claim requires a worker id")
        current = time.time() if now is None else now
        clauses = ["state IN (" + ",".join("?" * len(CLAIMABLE_STATES)) + ")"]
        params: list[Any] = [state.value for state in CLAIMABLE_STATES]
        if tenant_id is not None:
            clauses.append("tenant_id = ?")
            params.append(tenant_id)
        where = " AND ".join(clauses)
        with self._lock, self._conn:
            rows = self._conn.execute(
                f"SELECT {_RUN_COLUMNS} FROM runs "
                f"WHERE {where} ORDER BY created_at", params).fetchall()
            for row in rows:
                run = _run_from_row(row)
                if not is_current_run(run.overrides):
                    continue
                if not run.claimable(current):
                    continue
                token = uuid.uuid4().hex
                self._conn.execute(
                    "UPDATE runs SET worker_id = ?, lease_heartbeat = ?, "
                    "fencing_token = ?, lease_epoch = lease_epoch + 1 "
                    "WHERE run_id = ?",
                    (worker_id, current, token, run.run_id))
                self._append_event(run.run_id, run.state,
                                   f"claimed by {worker_id}")
                return self.get_run(run.run_id)
        return None

    def heartbeat(self, run_id: str, worker_id: str, *,
                  fencing_token: str | None = None,
                  now: float | None = None) -> bool:
        current = time.time() if now is None else now
        with self._lock, self._conn:
            self._check_fencing(run_id, fencing_token)
            cursor = self._conn.execute(
                "UPDATE runs SET lease_heartbeat = ? "
                "WHERE run_id = ? AND worker_id = ? AND state NOT IN (?, ?, ?)",
                (current, run_id, worker_id,
                 *(state.value for state in TERMINAL_STATES)))
            return cursor.rowcount == 1

    def _check_fencing(self, run_id: str,
                       fencing_token: str | None) -> None:
        """A presented token must still own the run."""
        if fencing_token is None:
            return
        row = self._conn.execute(
            "SELECT fencing_token FROM runs WHERE run_id = ?",
            (run_id,)).fetchone()
        if row is None:
            raise StoreError(f"unknown run: {run_id}")
        if row["fencing_token"] != fencing_token:
            raise StaleLeaseError(
                f"run {run_id} is owned by a newer lease; this worker's "
                "fencing token is stale")

    def release(self, run_id: str, worker_id: str) -> bool:
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "UPDATE runs SET worker_id = NULL, lease_heartbeat = NULL "
                "WHERE run_id = ? AND worker_id = ?", (run_id, worker_id))
            return cursor.rowcount == 1

    # -- transitions ----------------------------------------------------

    def transition(self, run_id: str, state: RunState,
                   detail: str | None = None,
                   fencing_token: str | None = None) -> Run:
        with self._lock, self._conn:
            run = self.get_run(run_id)
            if run is None:
                raise StoreError(f"unknown run: {run_id}")
            self._check_fencing(run_id, fencing_token)
            _check_transition(run.state, state)
            completed = _utcnow() if state in TERMINAL_STATES else None
            self._conn.execute(
                "UPDATE runs SET state = ?, completed_at = ? WHERE run_id = ?",
                (state.value, completed, run_id))
            self._append_event(run_id, state, detail)
        return self.get_run(run_id)

    def set_branch(self, run_id: str, branch: str) -> Run:
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE runs SET branch = ? WHERE run_id = ?",
                (branch, run_id))
        return self.get_run(run_id)

    def set_commit_sha(self, run_id: str, commit_sha: str) -> Run:
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE runs SET commit_sha = ? WHERE run_id = ?",
                (commit_sha, run_id))
        return self.get_run(run_id)

    def mark_legacy_resources_retired(self, run_ids: Iterable[str],
                                      ) -> list[str]:
        """Operator-only: record verified retirement of named legacy runs.

        The caller has already proved the legacy namespace absent, the PV
        disposition recorded, and the PVC/log and external-state archives
        present. This method trusts only the explicit run ids and a fresh read
        of each row; it never accepts a caller-supplied marker or override
        block, so a submitter cannot forge retirement.
        """
        marked: list[str] = []
        for run_id in run_ids:
            run = self.get_run(run_id)
            if run is None:
                raise StoreError(f"run {run_id!r} does not exist")
            if not retirement_marker_eligible(run.overrides):
                raise StoreError(
                    f"run {run_id!r} is not an absent/version-1 legacy row; "
                    "only legacy rows can be marked retired")
            overrides = dict(run.overrides)
            overrides["legacy_resources_retired"] = True
            with self._lock, self._conn:
                self._conn.execute(
                    "UPDATE runs SET overrides = ? WHERE run_id = ?",
                    (json.dumps(overrides), run_id))
            marked.append(run_id)
        return marked

    def cancel_run(self, run_id: str, detail: str = "cancelled") -> Run:
        return self.transition(run_id, RunState.CANCELLED, detail)

    def delete_run(self, run_id: str) -> bool:
        """Retention: remove the run, its steps, and its events in one pass."""
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "DELETE FROM runs WHERE run_id = ?", (run_id,))
            self._conn.execute("DELETE FROM steps WHERE run_id = ?", (run_id,))
            self._conn.execute("DELETE FROM events WHERE run_id = ?", (run_id,))
            return cursor.rowcount == 1

    def _append_event(self, run_id: str, state: RunState,
                      detail: str | None) -> None:
        self._conn.execute(
            "INSERT INTO events (run_id, state, at, detail) VALUES (?, ?, ?, ?)",
            (run_id, state.value, _utcnow(), detail))

    # -- step results ---------------------------------------------------

    def record_step(self, *, run_id: str, step_name: str, state: StepState,
                    attempt: int = 0, pod_name: str | None = None,
                    pod_namespace: str | None = None,
                    image_digest: str | None = None,
                    started_at: str | None = None,
                    finished_at: str | None = None,
                    exit_code: int | None = None,
                    log_ref: str | None = None,
                    gate_verdict: str | None = None,
                    fencing_token: str | None = None) -> StepRecord:
        with self._lock, self._conn:
            self._check_fencing(run_id, fencing_token)
            self._conn.execute(
                "INSERT INTO steps (run_id, step_name, attempt, "
                "state, pod_name, pod_namespace, image_digest, started_at, "
                "finished_at, exit_code, log_ref, gate_verdict) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (run_id, step_name, attempt, state.value, pod_name,
                 pod_namespace, image_digest, started_at, finished_at,
                 exit_code, log_ref, gate_verdict))
        return self.step(run_id, step_name, attempt)

    def step(self, run_id: str, step_name: str, attempt: int = 0
             ) -> StepRecord | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM steps WHERE run_id = ? AND step_name = ? "
                "AND attempt = ? ORDER BY id DESC LIMIT 1",
                (run_id, step_name, attempt)).fetchone()
        return _step_from_row(row) if row else None

    def clear_steps(self, run_id: str, step_names: Iterable[str]) -> int:
        """Retry reset: drop the named steps' recorded rows.

        The API route calls this before a worker re-runs a retry target and
        every later step, so the PASSED projection no longer reports them.
        """
        names = sorted(set(str(name) for name in step_names))
        if not names:
            return 0
        placeholders = ",".join("?" * len(names))
        with self._lock, self._conn:
            cursor = self._conn.execute(
                f"DELETE FROM steps WHERE run_id = ? AND state = ? AND "
                f"step_name IN ({placeholders})",
                (run_id, StepState.PASSED.value, *names))
            return cursor.rowcount

    def last_completed_step(self, run_id: str) -> str | None:
        """Resume point: the last PASSED step in step order, or None."""
        completed = [step for step in self.steps_for_run(run_id)
                     if step.state is StepState.PASSED]
        return completed[-1].step_name if completed else None

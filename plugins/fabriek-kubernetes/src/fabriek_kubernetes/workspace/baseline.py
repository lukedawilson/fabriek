"""Durable seed baselines that authorize local deletion after an export.

A baseline records the exact seed archive digest and size plus one entry per
seeded file or symlink. It is written under the plugin state directory in
hashed run and session paths, atomically with ``fsync`` and mode 0600. The
baseline is the only record of which local paths were seeded, so a local edit
made after seeding is never mistaken for seeded content.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from fabriek.plugin import BackendConfigurationError

from .archive import SeedArchive, canonical_member

_BASELINE_DIR = "fabriek-kubernetes/baselines"
_SCHEMA = 1
_ORIGINS = ("seed", "adopted")


class BaselineStatus(str, Enum):
    """The lifecycle state of one stored baseline record."""

    MISSING = "missing"
    PENDING = "pending"
    COMPLETE = "complete"
    FAILED = "failed"
    CORRUPT = "corrupt"


@dataclass(frozen=True)
class BaselineClaim:
    """The identity of the claim a baseline belongs to."""

    run: str
    session: str
    entry: str
    namespace: str
    cluster_id: str
    settings_hash: str
    workspace: str
    pvc_name: str
    pvc_uid: str


@dataclass(frozen=True)
class BaselineEntry:
    """One seeded path: a regular file digest or an exact symlink target."""

    path: str
    kind: str
    mode: int
    size: int
    sha256: str
    link_target: str


@dataclass(frozen=True)
class BaselineHeader:
    """The validated claim and archive facts of a stored baseline."""

    schema_version: int
    status: str
    origin: str
    archive_sha256: str
    archive_size: int
    created_at: str
    updated_at: str
    error: str
    claim: BaselineClaim


@dataclass(frozen=True)
class Baseline:
    """A complete baseline: its header and seeded entries."""

    header: BaselineHeader
    entries: tuple[BaselineEntry, ...]

    @property
    def status(self) -> str:
        return self.header.status


def _now() -> str:
    return f"{time.time():.6f}"


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class SeedBaselineStore:
    """Persist and load per-claim seed baselines under one state directory."""

    def __init__(self, state_dir: str) -> None:
        self._root = Path(state_dir) / _BASELINE_DIR

    def _run_dir(self, run: str) -> Path:
        return self._root / _hash(run)

    def _session_path(self, run: str, session: str) -> Path:
        return self._run_dir(run) / f"{_hash(session)}.json"

    def begin(self, seed: SeedArchive, claim: BaselineClaim) -> None:
        self._require_uid(claim)
        if self.status(claim.run, claim.session) is BaselineStatus.COMPLETE:
            raise self._already_complete(claim.run)
        self._write(claim, BaselineStatus.PENDING, "seed", seed, error="")

    def complete(self, seed: SeedArchive, claim: BaselineClaim) -> None:
        self._require_uid(claim)
        self._write(claim, BaselineStatus.COMPLETE, "seed", seed, error="")

    def fail(self, seed: SeedArchive, claim: BaselineClaim,
             error: str) -> None:
        self._require_uid(claim)
        if self.status(claim.run, claim.session) is BaselineStatus.COMPLETE:
            raise self._already_complete(claim.run)
        self._write(claim, BaselineStatus.FAILED, "seed", seed,
                    error=error or "seed failed")

    def adopt_empty(self, claim: BaselineClaim) -> None:
        self._require_uid(claim)
        self._write(claim, BaselineStatus.COMPLETE, "adopted", None, error="")

    def load(self, run: str, session: str,
             claim: BaselineClaim) -> Baseline | BaselineStatus:
        path = self._session_path(run, session)
        try:
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            return BaselineStatus.MISSING
        except OSError as exc:
            raise self._corrupt(run, str(exc)) from exc
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode):
                raise self._corrupt(run, "not a regular file")
            with os.fdopen(descriptor, "r", encoding="utf-8",
                           closefd=False) as handle:
                text = handle.read()
        except OSError as exc:
            raise self._corrupt(run, str(exc)) from exc
        finally:
            os.close(descriptor)
        baseline = self._parse(run, text)
        self._verify_identity(run, baseline.header, claim)
        self._validate_entries(run, baseline)
        self._validate_origin(run, baseline)
        if baseline.header.status == BaselineStatus.PENDING.value:
            return BaselineStatus.PENDING
        if baseline.header.status == BaselineStatus.FAILED.value:
            return BaselineStatus.FAILED
        return baseline

    def status(self, run: str, session: str) -> BaselineStatus:
        path = self._session_path(run, session)
        try:
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            return BaselineStatus.MISSING
        except OSError:
            return BaselineStatus.CORRUPT
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode):
                return BaselineStatus.CORRUPT
            with os.fdopen(descriptor, "r", encoding="utf-8",
                           closefd=False) as handle:
                document = json.load(handle)
        except (OSError, ValueError):
            return BaselineStatus.CORRUPT
        finally:
            os.close(descriptor)
        value = document.get("status") if isinstance(document, dict) else None
        try:
            return BaselineStatus(value)
        except ValueError:
            return BaselineStatus.CORRUPT

    def has_run(self, run: str) -> bool:
        run_dir = self._run_dir(run)
        try:
            return any(run_dir.iterdir())
        except (FileNotFoundError, NotADirectoryError):
            return False

    def clear(self, run: str) -> None:
        run_dir = self._run_dir(run)
        try:
            info = os.lstat(run_dir)
        except FileNotFoundError:
            return
        if not stat.S_ISDIR(info.st_mode):
            raise BackendConfigurationError(
                f"seed baseline for run {run!r} is corrupt: run path is not "
                "a directory")
        for child in run_dir.iterdir():
            if child.is_symlink() or child.is_file():
                child.unlink()
        run_dir.rmdir()

    def prune_orphans(self, ledger_dir: str) -> tuple[str, ...]:
        if not self._root.is_dir():
            return ()
        pruned: list[str] = []
        ledger_root = Path(ledger_dir)
        for child in sorted(self._root.iterdir()):
            if child.is_symlink() or not child.is_dir():
                continue
            if (ledger_root / f"{child.name}.json").is_file():
                continue
            for inner in child.iterdir():
                if inner.is_symlink() or inner.is_file():
                    inner.unlink()
            child.rmdir()
            pruned.append(child.name)
        return tuple(pruned)

    def _write(self, claim: BaselineClaim, status: BaselineStatus,
               origin: str, seed: SeedArchive | None, *, error: str) -> None:
        now = _now()
        created = now
        path = self._session_path(claim.run, claim.session)
        if path.is_file():
            try:
                created = json.loads(path.read_text()).get("created_at", now)
            except (OSError, ValueError):
                created = now
        entries = []
        if seed is not None:
            entries = [
                {"path": entry.path, "kind": entry.kind, "mode": entry.mode,
                 "size": entry.size, "sha256": entry.sha256,
                 "link_target": entry.link_target}
                for entry in seed.entries
            ]
        document = {
            "schema_version": _SCHEMA,
            "status": status.value,
            "origin": origin,
            "archive_sha256": seed.sha256 if seed is not None else "",
            "archive_size": seed.size_bytes if seed is not None else 0,
            "created_at": created,
            "updated_at": now,
            "error": error,
            "run": claim.run,
            "session": claim.session,
            "entry": claim.entry,
            "namespace": claim.namespace,
            "cluster_id": claim.cluster_id,
            "settings_hash": claim.settings_hash,
            "workspace": os.path.realpath(claim.workspace),
            "pvc_name": claim.pvc_name,
            "pvc_uid": claim.pvc_uid,
            "entries": entries,
        }
        self._atomic_write(path, document)

    def _atomic_write(self, path: Path, document: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(
            dir=str(path.parent), prefix=".baseline-")
        try:
            os.fchmod(descriptor, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(document, handle, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        except OSError as exc:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise BackendConfigurationError(
                f"could not write the seed baseline: {exc}") from exc

    def _parse(self, run: str, text: str) -> Baseline:
        try:
            document = json.loads(text)
        except ValueError as exc:
            raise self._corrupt(run, f"invalid JSON: {exc}") from exc
        if not isinstance(document, dict):
            raise self._corrupt(run, "not a JSON object")
        required = ("schema_version", "status", "origin", "archive_sha256",
                    "archive_size", "created_at", "updated_at", "error",
                    "run", "session", "entry", "namespace", "cluster_id",
                    "settings_hash", "workspace", "pvc_name", "pvc_uid",
                    "entries")
        for key in required:
            if key not in document:
                raise self._corrupt(run, f"missing field {key!r}")
        if document["schema_version"] != _SCHEMA:
            raise self._corrupt(run, "unknown schema version")
        if document["status"] not in {item.value for item in BaselineStatus}:
            raise self._corrupt(run, "unknown status")
        if document["origin"] not in _ORIGINS:
            raise self._corrupt(run, "unknown origin")
        if not isinstance(document["entries"], list):
            raise self._corrupt(run, "entries is not a list")
        claim = BaselineClaim(
            run=document["run"], session=document["session"],
            entry=document["entry"], namespace=document["namespace"],
            cluster_id=document["cluster_id"],
            settings_hash=document["settings_hash"],
            workspace=document["workspace"], pvc_name=document["pvc_name"],
            pvc_uid=document["pvc_uid"])
        header = BaselineHeader(
            schema_version=document["schema_version"],
            status=document["status"], origin=document["origin"],
            archive_sha256=document["archive_sha256"],
            archive_size=document["archive_size"],
            created_at=document["created_at"],
            updated_at=document["updated_at"], error=document["error"],
            claim=claim)
        entries = []
        for raw in document["entries"]:
            if not isinstance(raw, dict):
                raise self._corrupt(run, "entry is not an object")
            try:
                entries.append(BaselineEntry(
                    path=raw["path"], kind=raw["kind"], mode=raw["mode"],
                    size=raw["size"], sha256=raw["sha256"],
                    link_target=raw["link_target"]))
            except (KeyError, TypeError) as exc:
                raise self._corrupt(run, f"entry is malformed: {exc}") from exc
        return Baseline(header=header, entries=tuple(entries))

    def _verify_identity(self, run: str, header: BaselineHeader,
                         claim: BaselineClaim) -> None:
        stored = header.claim
        expected = (
            ("run", stored.run, claim.run),
            ("session", stored.session, claim.session),
            ("entry", stored.entry, claim.entry),
            ("namespace", stored.namespace, claim.namespace),
            ("cluster_id", stored.cluster_id, claim.cluster_id),
            ("settings_hash", stored.settings_hash, claim.settings_hash),
            ("workspace", os.path.realpath(stored.workspace),
             os.path.realpath(claim.workspace)),
            ("pvc_name", stored.pvc_name, claim.pvc_name),
            ("pvc_uid", stored.pvc_uid, claim.pvc_uid),
        )
        for field, actual, wanted in expected:
            if actual != wanted:
                raise BackendConfigurationError(
                    f"seed baseline for run {run!r} is foreign: {field} "
                    "differs")

    def _validate_entries(self, run: str, baseline: Baseline) -> None:
        seen: set[str] = set()
        for entry in baseline.entries:
            try:
                canonical = canonical_member(entry.path)
            except BackendConfigurationError as exc:
                raise self._corrupt(run, f"invalid path {entry.path!r}") from exc
            if not entry.path or canonical != entry.path:
                raise self._corrupt(run, f"invalid path {entry.path!r}")
            if entry.kind not in ("file", "symlink"):
                raise self._corrupt(run, f"invalid path {entry.path!r}")
            if entry.path in seen:
                raise self._corrupt(run, f"invalid path {entry.path!r}")
            seen.add(entry.path)

    def _validate_origin(self, run: str, baseline: Baseline) -> None:
        header = baseline.header
        if header.origin == "seed":
            if not header.archive_sha256 or header.archive_size <= 0:
                raise self._corrupt(run, "seed archive digest is missing")
        else:
            if (header.archive_sha256 or header.archive_size != 0
                    or baseline.entries):
                raise self._corrupt(run, "adopted baseline is not empty")

    @staticmethod
    def _require_uid(claim: BaselineClaim) -> None:
        if not claim.pvc_uid:
            raise BackendConfigurationError(
                f"the claim {claim.pvc_name!r} has no UID; refusing to record "
                "a seed baseline")

    @staticmethod
    def _already_complete(run: str) -> BackendConfigurationError:
        return BackendConfigurationError(
            f"seed baseline for run {run!r} is already complete")

    @staticmethod
    def _corrupt(run: str, reason: str) -> BackendConfigurationError:
        return BackendConfigurationError(
            f"seed baseline for run {run!r} is corrupt: {reason}")

"""Recovery ledger, atomic scope lock, and bounded orphan reaping.

The ledger is a small JSON record under the state directory; it is not a run
store. It records resource names, the execution Secret, the settings needed to
export a preserved run, and a baseline inventory. It never records credentials.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from fabriek.plugin import BackendExecutionError

from .cluster.gateway import ClusterGateway
from .identity import ResourceIdentity
from .settings import KubernetesSettings

_CLOCK = lambda: f"{time.time():.6f}"  # noqa: E731
_PROCESS_LOCKS: set[str] = set()
_LOCK_GUARD = threading.Lock()


@dataclass
class LedgerEntry:
    scope: str
    run: str
    session: str
    entry: str
    namespace: str
    pvc_name: str
    workspace: str
    policy: dict = field(default_factory=dict)
    resources: dict = field(default_factory=dict)
    export_completed: bool = False
    abandoned: bool = False
    created_at: str = ""
    updated_at: str = ""
    owner_pid: int = 0
    execution_secret: str | None = None
    workspace_mount_path: str = ""
    transfer_image: str = ""
    egress_profile: str = ""
    baseline: list = field(default_factory=list)
    settings: dict = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict) -> "LedgerEntry":
        allowed = set(cls.__dataclass_fields__)
        return cls(**{key: value for key, value in data.items() if key in allowed})

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class OrphanReport:
    adopted: tuple[str, ...] = ()
    reaped: tuple[str, ...] = ()
    preserved: tuple[str, ...] = ()
    failed: tuple[str, ...] = ()


def validate_recorded_settings(entry: LedgerEntry,
                               settings: KubernetesSettings,
                               workspace: str | None = None) -> None:
    """Refuse a resumed/adopted scope whose recorded settings do not match."""
    mismatches: list[str] = []
    if entry.namespace != settings.namespace:
        mismatches.append(
            f"namespace {entry.namespace!r} != {settings.namespace!r}")
    if workspace is not None and entry.workspace != workspace:
        mismatches.append(f"workspace {entry.workspace!r} != {workspace!r}")
    if entry.workspace_mount_path and \
            entry.workspace_mount_path != settings.workspace_mount_path:
        mismatches.append(
            f"mount path {entry.workspace_mount_path!r} != "
            f"{settings.workspace_mount_path!r}")
    if entry.transfer_image and entry.transfer_image != settings.transfer_image:
        mismatches.append("transfer image differs")
    if entry.egress_profile and entry.egress_profile != settings.egress_profile:
        mismatches.append("egress profile differs")
    if mismatches:
        raise BackendExecutionError(
            f"the recorded scope {entry.scope!r} does not match the current "
            "settings: " + "; ".join(mismatches))


def _age_seconds(entry: LedgerEntry) -> float:
    try:
        return max(0.0, time.time() - float(entry.updated_at or 0.0))
    except (TypeError, ValueError):
        return 0.0


class RecoveryLedger:
    def __init__(self, state_dir: str) -> None:
        self._root = Path(state_dir) / "fabriek-kubernetes" / "ledger"

    def _path(self, scope: str) -> Path:
        return self._root / f"{scope}.json"

    def _lock_path(self, scope: str) -> Path:
        return self._root / f"{scope}.lock"

    def load(self, scope: str) -> LedgerEntry | None:
        path = self._path(scope)
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError) as exc:
            raise BackendExecutionError(
                f"the recovery ledger entry for scope {scope!r} is unreadable "
                "or corrupt; preserving the recorded resources rather than "
                "guessing") from exc
        if not isinstance(data, dict):
            raise BackendExecutionError(
                f"the recovery ledger entry for scope {scope!r} is not a JSON "
                "object; preserving the recorded resources rather than "
                "guessing")
        return LedgerEntry.from_dict(data)

    def save(self, entry: LedgerEntry) -> None:
        self._root.mkdir(parents=True, exist_ok=True)
        entry.updated_at = _CLOCK()
        if not entry.created_at:
            entry.created_at = entry.updated_at
        if not entry.owner_pid:
            entry.owner_pid = os.getpid()
        temp = self._path(entry.scope).with_suffix(".json.tmp")
        temp.write_text(json.dumps(entry.to_dict(), sort_keys=True), "utf-8")
        os.replace(temp, self._path(entry.scope))

    def clear(self, scope: str) -> None:
        try:
            self._path(scope).unlink()
        except FileNotFoundError:
            pass

    def acquire_scope(self, scope: str) -> None:
        """Atomic create-exclusive lock plus an in-process guard."""
        self._root.mkdir(parents=True, exist_ok=True)
        with _LOCK_GUARD:
            if scope in _PROCESS_LOCKS:
                raise BackendExecutionError(
                    f"scope {scope!r} is already held by this process")
            lock = self._lock_path(scope)
            while True:
                handle, temp_name = tempfile.mkstemp(
                    dir=str(self._root), prefix=".scope-", suffix=".tmp")
                try:
                    with os.fdopen(handle, "w", encoding="utf-8") as temp:
                        temp.write(str(os.getpid()))
                        temp.flush()
                        os.fsync(temp.fileno())
                    try:
                        os.link(temp_name, lock)
                    except FileExistsError:
                        owner = self._read_pid(lock)
                        if owner is None:
                            raise BackendExecutionError(
                                f"scope {scope!r} lock owner is unreadable; "
                                "refusing to steal it")
                        if owner != os.getpid() and _pid_alive(owner):
                            raise BackendExecutionError(
                                f"scope {scope!r} is held by a live process "
                                f"{owner}; refusing to share it")
                        if owner == os.getpid():
                            raise BackendExecutionError(
                                f"scope {scope!r} is already held by this "
                                "process")
                        try:
                            lock.unlink()
                        except FileNotFoundError:
                            pass
                        continue
                finally:
                    try:
                        os.unlink(temp_name)
                    except FileNotFoundError:
                        pass
                _PROCESS_LOCKS.add(scope)
                return

    def release_scope(self, scope: str) -> None:
        with _LOCK_GUARD:
            _PROCESS_LOCKS.discard(scope)
            lock = self._lock_path(scope)
            if not lock.is_file():
                return
            owner = self._read_pid(lock)
            if owner == os.getpid():
                lock.unlink(missing_ok=True)

    @staticmethod
    def _read_pid(lock: Path) -> int | None:
        try:
            return int(lock.read_text("utf-8").strip())
        except (OSError, ValueError):
            return None


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class OrphanReaper:
    def __init__(self, gateway: ClusterGateway, identity: ResourceIdentity,
                 ledger: RecoveryLedger, settings: KubernetesSettings) -> None:
        self._gateway = gateway
        self._identity = identity
        self._ledger = ledger
        self._settings = settings

    def _wait_pods_absent(self, namespace: str, identity: ResourceIdentity,
                          deadline: float) -> None:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise BackendExecutionError(
                    "orphan workload pods did not terminate before the "
                    "cleanup deadline; preserving the NetworkPolicy and PVC")
            remaining_pods: list[str] = []
            for role in ("step", "provision", "transfer"):
                remaining_pods.extend(
                    pod.name for pod in self._gateway.list_pods(
                        namespace, identity.selector(role=role)))
            if not remaining_pods:
                return
            time.sleep(min(0.2, remaining))

    def reap(self, *, abandon: bool = False) -> OrphanReport:
        entry = self._ledger.load(self._identity.scope)
        if entry is None:
            return OrphanReport()
        if entry.session == self._identity.session:
            return OrphanReport()
        orphan_seconds = self._settings.timeouts.orphan_seconds
        if (not abandon and entry.owner_pid
                and not _pid_alive(entry.owner_pid)
                and _age_seconds(entry) < orphan_seconds):
            return OrphanReport(preserved=(entry.pvc_name,))
        can_delete = entry.export_completed or entry.abandoned or abandon
        if not can_delete:
            return OrphanReport(preserved=(entry.pvc_name,))
        validate_recorded_settings(entry, self._settings, entry.workspace)
        identity = ResourceIdentity.from_ledger(entry, entry.namespace)
        namespace = entry.namespace
        reaped: list[str] = []
        failed: list[str] = []
        deadline = time.monotonic() + self._settings.timeouts.cleanup_seconds

        def _delete(name: str, action, *args) -> None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                failed.append(f"{name}: cleanup deadline exceeded")
                return
            per_call = min(remaining, self._settings.timeouts.api_seconds)
            try:
                action(*args, timeout=per_call)
            except Exception:
                failed.append(name)
            else:
                reaped.append(name)

        for role in ("step", "provision"):
            for job in self._gateway.list_jobs(
                    namespace, identity.selector(role=role)):
                _delete(job.name, self._gateway.delete_job, job.name, namespace)
        for role in ("step", "provision", "transfer"):
            for pod in self._gateway.list_pods(
                    namespace, identity.selector(role=role)):
                _delete(pod.name, self._gateway.delete_pod, pod.name, namespace)
        try:
            self._wait_pods_absent(namespace, identity, deadline)
        except BackendExecutionError as exc:
            failed.append(str(exc))
        for secret in self._gateway.list_by_role(
                namespace, identity.selector(), "secret"):
            _delete(secret.name, self._gateway.delete_secret, secret.name,
                    namespace)
        if failed:
            raise BackendExecutionError(
                f"could not reap the workload resource set for scope "
                f"{entry.scope!r}: " + ", ".join(sorted(failed)))
        netpol = identity.name("netpol")
        _delete(netpol, self._gateway.delete_network_policy, netpol, namespace)
        if entry.pvc_name:
            _delete(entry.pvc_name, self._gateway.delete_pvc, entry.pvc_name,
                    namespace)
        if failed:
            raise BackendExecutionError(
                f"could not reap the preserved resource set for scope "
                f"{entry.scope!r}: " + ", ".join(sorted(failed)))
        self._ledger.clear(entry.scope)
        return OrphanReport(reaped=tuple(reaped))

"""Recovery ledger, scope lock, and bounded orphan reaping.

The ledger is a small JSON record under the state directory; it is not a run
store. It records resource names and export state only, never credentials,
command text, or step environment values.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from fabriek.plugin import BackendExecutionError

from .cluster.gateway import ClusterGateway
from .identity import ResourceIdentity
from .settings import KubernetesSettings

_CLOCK = lambda: f"{time.time():.6f}"  # noqa: E731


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
        self._root.mkdir(parents=True, exist_ok=True)
        lock = self._lock_path(scope)
        if lock.is_file():
            owner = self._read_pid(lock)
            if owner is not None and _pid_alive(owner) and owner != os.getpid():
                raise BackendExecutionError(
                    f"scope {scope!r} is held by a live process {owner}; "
                    "refusing to share it")
            lock.unlink(missing_ok=True)
        lock.write_text(str(os.getpid()), "utf-8")

    def release_scope(self, scope: str) -> None:
        lock = self._lock_path(scope)
        if not lock.is_file():
            return
        owner = self._read_pid(lock)
        if owner == os.getpid() or owner is None:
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

    def reap(self, *, abandon: bool = False) -> OrphanReport:
        entry = self._ledger.load(self._identity.scope)
        if entry is None:
            return OrphanReport()
        if entry.session == self._identity.session:
            return OrphanReport()
        can_delete = entry.export_completed or entry.abandoned or abandon
        if not can_delete:
            return OrphanReport(preserved=(entry.pvc_name,))
        identity = ResourceIdentity.from_ledger(entry, entry.namespace)
        namespace = entry.namespace
        reaped: list[str] = []
        failed: list[str] = []

        def _delete(name: str, action, *args) -> None:
            try:
                action(*args)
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
        for secret in self._gateway.list_by_role(
                namespace, identity.selector(), "secret"):
            _delete(secret.name, self._gateway.delete_secret, secret.name,
                    namespace)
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

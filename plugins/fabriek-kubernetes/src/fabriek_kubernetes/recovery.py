"""Plugin-local recovery ledger and bounded orphan adoption.

The ledger records resource names, the workspace policy, export state, and the
active Job so a later attempt can adopt or reap an interrupted run. It is
recovery state, not a lock and not a run store: it holds no attempts,
verdicts, or command text. A ledger from another cluster or a different
settings hash is refused.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from fabriek.plugin import (
    BackendConfigurationError,
    BackendExecutionError,
    BackendTimeoutError,
)

from .cluster.gateway import ClusterGateway
from .concurrency.maintenance import Fence
from .errors import LeaseLostError
from .identity import ResourceIdentity, normalize
from .settings import KubernetesSettings
from .workspace.baseline import SeedBaselineStore

_LEDGER_DIR = "fabriek-kubernetes/ledger"
_GRACE_SECONDS = 60


def _ledger_name(run_id: str) -> str:
    digest = hashlib.sha256(run_id.encode("utf-8")).hexdigest()
    return f"{digest}.json"


@dataclass
class LedgerEntry:
    schema_version: int = 1
    cluster_id: str = ""
    settings_hash: str = ""
    run: str = ""
    session: str = ""
    entry: str = ""
    namespace: str = ""
    pvc_name: str = ""
    pvc_uid: str = ""
    workspace: str = ""
    policy: dict = field(default_factory=dict)
    resources: dict = field(default_factory=dict)
    active_job: dict = field(default_factory=dict)
    export_completed: bool = False
    abandoned: bool = False
    adopted: bool = False
    prepared: bool | None = None
    prepared_generation: int = 0
    quarantine: bool = False
    created_at: str = ""
    updated_at: str = ""

    def to_json(self) -> str:
        return json.dumps(asdict(self), sort_keys=True)

    @classmethod
    def from_json(cls, text: str) -> "LedgerEntry":
        data = json.loads(text)
        return cls(**{key: data.get(key, getattr(cls, key, None))
                      for key in cls.__dataclass_fields__})


@dataclass(frozen=True)
class OrphanReport:
    adopted: tuple[str, ...] = ()
    reaped: tuple[str, ...] = ()
    preserved: tuple[str, ...] = ()
    failed: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


class RecoveryLedger:
    def __init__(self, state_dir: str) -> None:
        self._root = Path(state_dir) / _LEDGER_DIR

    def path(self, run_id: str) -> Path:
        return self._root / _ledger_name(run_id)

    def load(self, run_id: str) -> LedgerEntry | None:
        path = self.path(run_id)
        if not path.is_file():
            return None
        try:
            return LedgerEntry.from_json(path.read_text())
        except (OSError, ValueError) as exc:
            raise BackendConfigurationError(
                f"recovery ledger for run {run_id!r} is unreadable") from exc

    def load_verified(self, run_id: str, cluster_id: str,
                      settings_hash: str) -> LedgerEntry | None:
        entry = self.load(run_id)
        if entry is None:
            return None
        if entry.cluster_id and entry.cluster_id != cluster_id:
            raise BackendConfigurationError(
                f"recovery ledger for run {run_id!r} belongs to a different "
                "cluster; refusing to act on it")
        if entry.settings_hash and entry.settings_hash != settings_hash:
            raise BackendConfigurationError(
                f"recovery ledger for run {run_id!r} was written with a "
                "different settings hash; refusing to act on it")
        return entry

    def save(self, entry: LedgerEntry) -> None:
        self._root.mkdir(parents=True, exist_ok=True)
        path = self.path(entry.run)
        fd, tmp = tempfile.mkstemp(dir=self._root, prefix=".ledger-")
        try:
            with os.fdopen(fd, "w") as handle:
                handle.write(entry.to_json())
            os.replace(tmp, path)
        except OSError as exc:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise BackendConfigurationError(
                f"could not write the recovery ledger: {exc}") from exc

    def clear(self, run_id: str) -> None:
        try:
            self.path(run_id).unlink()
        except FileNotFoundError:
            pass

    @property
    def directory(self) -> Path:
        return self._root

    def entries(self) -> tuple[LedgerEntry, ...]:
        if not self._root.is_dir():
            return ()
        out = []
        for path in sorted(self._root.glob("*.json")):
            try:
                out.append(LedgerEntry.from_json(path.read_text()))
            except (OSError, ValueError):
                continue
        return tuple(out)


class OrphanReaper:
    def __init__(self, gateway: ClusterGateway, identity: ResourceIdentity,
                 ledger: RecoveryLedger,
                 settings: KubernetesSettings,
                 baselines: SeedBaselineStore,
                 fence: Fence | None = None) -> None:
        self._gateway = gateway
        self._identity = identity
        self._ledger = ledger
        self._settings = settings
        self._baselines = baselines
        self._fence = fence

    def _check_fence(self) -> None:
        if self._fence is not None:
            self._fence()

    def recover(self, *, entry: LedgerEntry | None = None,
                own_claim: bool = False) -> OrphanReport:
        if entry is None:
            entry = self._ledger.load(self._identity.run)
        if entry is None:
            return self._recover_unledgered()
        if entry.run and entry.run != self._identity.run and not own_claim:
            raise BackendConfigurationError(
                f"recovery ledger for run {entry.run!r} does not match the "
                f"requested run {self._identity.run!r}")
        if entry.quarantine:
            return OrphanReport(preserved=tuple(
                entry.resources.get("all", ()) or (entry.pvc_name,)))
        active = dict(entry.active_job or {})
        name = active.get("name")
        if name:
            job = self._gateway.get_job(name, entry.namespace)
            if job is not None and (job.active
                                    or (not job.succeeded and not job.failed)):
                return OrphanReport(adopted=(name,))
        if entry.export_completed or entry.abandoned:
            return self.reap(abandon=entry.abandoned, entry=entry)
        resources = tuple(entry.resources.get("all", ()))
        return OrphanReport(preserved=resources)

    def _recover_unledgered(self) -> OrphanReport:
        """Record an unledgered PVC as a quarantined prior claim.

        The PVC labels say which run and session own it, so a prior-session
        claim is recorded rather than silently ignored; ``reset --run`` can
        then find it. Other PVCs for the same run are preserved, never deleted.
        """
        selector = self._identity.run_selector()
        try:
            pvcs = self._gateway.list_pvcs(self._identity.namespace, selector)
        except Exception as exc:
            return OrphanReport(failed=(str(exc),))
        found: list[str] = []
        try:
            for lister in (self._gateway.list_jobs, self._gateway.list_pods,
                           self._gateway.list_secrets):
                for state in lister(self._identity.namespace, selector):
                    found.append(state.name)
        except Exception as exc:
            return OrphanReport(failed=(str(exc),))
        if not pvcs:
            return OrphanReport(preserved=tuple(sorted(set(found))))

        def session_of(pvc) -> str:
            return (pvc.labels or {}).get("fabriek.io/session", "")

        wanted = normalize(self._identity.session)
        matching = [pvc for pvc in pvcs if session_of(pvc) == wanted]
        chosen = matching[0] if matching else sorted(
            pvcs, key=lambda pvc: pvc.name)[0]
        labels = chosen.labels or {}
        entry = LedgerEntry(
            cluster_id=self._gateway.cluster_identity(),
            settings_hash=self._settings.settings_hash(),
            run=labels.get("fabriek.io/run") or self._identity.run,
            session=labels.get("fabriek.io/session", ""),
            entry=labels.get("fabriek.io/entry", ""),
            namespace=chosen.namespace,
            pvc_name=chosen.name,
            pvc_uid=chosen.uid,
            prepared=False,
            prepared_generation=0,
            quarantine=True,
            resources={"all": [chosen.name]},
        )
        self._ledger.save(entry)
        found.extend(pvc.name for pvc in pvcs)
        return OrphanReport(preserved=tuple(sorted(set(found))))

    def reap(self, *, abandon: bool,
             entry: LedgerEntry | None = None) -> OrphanReport:
        if self._fence is None:
            raise BackendConfigurationError(
                "refusing to reap without a live Lease fence")
        if entry is None:
            entry = self._ledger.load(self._identity.run)
        if entry is None:
            return OrphanReport()
        if not (abandon or entry.export_completed or entry.abandoned
                or entry.quarantine):
            return OrphanReport(preserved=tuple(
                entry.resources.get("all", ())))
        deadline = time.monotonic() + float(
            self._settings.timeouts.orphan_seconds)
        run_identity = ResourceIdentity(
            run=entry.run, session=entry.session, entry=entry.entry,
            namespace=entry.namespace)
        selector = run_identity.selector()
        reaped: list[str] = []
        try:
            for job in self._gateway.list_jobs(entry.namespace, selector):
                self._guard(deadline)
                self._check_fence()
                self._gateway.delete_job(job.name, entry.namespace)
                reaped.append(job.name)
            for pod in self._gateway.list_pods(entry.namespace, selector):
                self._guard(deadline)
                self._check_fence()
                self._gateway.delete_pod(pod.name, entry.namespace)
                reaped.append(pod.name)
            for secret in self._gateway.list_secrets(
                    entry.namespace, selector):
                self._guard(deadline)
                self._check_fence()
                self._gateway.delete_secret(secret.name, entry.namespace)
                reaped.append(secret.name)
            self._guard(deadline)
            self._check_fence()
            self._gateway.delete_network_policy(
                run_identity.name("netpol"), entry.namespace)
            if entry.pvc_name:
                self._guard(deadline)
                self._check_fence()
                self._delete_pvc(entry)
                reaped.append(entry.pvc_name)
        except (LeaseLostError, BackendTimeoutError):
            raise
        except Exception as exc:
            return OrphanReport(failed=tuple(entry.resources.get("all", ()))
                                + (str(exc),))
        warnings: list[str] = []
        self._ledger.clear(entry.run)
        try:
            self._baselines.clear(entry.run)
        except Exception as exc:
            warnings.append(
                f"could not clear the seed baseline for run {entry.run!r}: "
                f"{exc}")
        return OrphanReport(reaped=tuple(reaped), warnings=tuple(warnings))

    def _delete_pvc(self, entry: LedgerEntry) -> None:
        live = self._gateway.get_pvc(entry.pvc_name, entry.namespace)
        if live is None:
            return
        if entry.pvc_uid and live.uid != entry.pvc_uid:
            raise BackendConfigurationError(
                f"the PVC {entry.pvc_name!r} was recreated with UID "
                f"{live.uid}; refusing to delete it for run {entry.run!r}")
        self._gateway.delete_pvc(entry.pvc_name, entry.namespace)

    @staticmethod
    def _guard(deadline: float) -> None:
        if time.monotonic() > deadline:
            raise BackendTimeoutError(
                "orphan recovery exceeded its configured bound")

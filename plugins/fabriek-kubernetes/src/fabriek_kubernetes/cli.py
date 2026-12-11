"""Plugin-owned operator CLI.

Local terminal commands only: ``doctor``, ``orphans list``,
``workspace export``, ``workspace abandon``, ``egress prune``, and ``reset``.
The CLI is not registered with Fabriek and prints no credential values. Every
maintenance command that touches a run takes the same run Lease the session
uses, renews it on a heartbeat, and fences before each destructive call.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import sys
import threading
import time
from collections.abc import Sequence

from fabriek.plugin import BackendConfigurationError, BackendError, PluginConfig

from .cluster.gateway import RealClientFactory
from .concurrency.keys import ProfileKey, RunKey
from .concurrency.lease import LeaseGuard, new_holder
from .concurrency.maintenance import (
    Fence,
    LeaseHeartbeat,
    ReferenceHeartbeat,
)
from .concurrency.supervisor import ProfileSupervisor
from .credentials import CredentialResolver
from .egress.profiles import EgressProfileCatalog
from .egress.proxy import EgressProxyInstaller
from .errors import LeaseLostError
from .identity import ResourceIdentity, normalize
from .recovery import LedgerEntry, OrphanReaper, RecoveryLedger
from .settings import SettingsResolver
from .workspace.export import ExportMirror
from .workspace.policy import WorkspacePolicyDecoder
from .workspace.transfer import WorkspaceTransfer

_RESET_LOCK_TIMEOUT = 30.0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="fabriek-kubernetes")
    parser.add_argument("--config", help="path to a JSON backend_config file")
    parser.add_argument("--state-dir", help="plugin state directory")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("doctor", help="check cluster prerequisites")
    orphans = sub.add_parser("orphans", help="list labelled orphans")
    orphans.add_argument("action", choices=["list"])
    workspace = sub.add_parser("workspace", help="export or abandon")
    workspace.add_argument("action", choices=["export", "abandon"])
    workspace.add_argument("--run", required=True)
    egress = sub.add_parser("egress", help="prune unreferenced profiles")
    egress.add_argument("action", choices=["prune"])
    reset = sub.add_parser(
        "reset", help="delete exported or abandoned run resources")
    reset.add_argument("--run", help="limit reset to one run id")
    return parser


def _load_config(path: str | None) -> PluginConfig:
    if not path:
        raise BackendConfigurationError("--config <path> is required")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except OSError as exc:
        raise BackendConfigurationError(
            f"could not read --config {path!r}: {exc}") from exc
    except ValueError as exc:
        raise BackendConfigurationError(
            f"--config {path!r} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise BackendConfigurationError(
            f"--config {path!r} must contain a JSON object")
    return PluginConfig(data)


class OperatorCli:
    def __init__(self, gateway_factory=None) -> None:
        self._gateway_factory = gateway_factory

    def _open(self, config: PluginConfig):
        settings = SettingsResolver().resolve(config)
        factory = self._gateway_factory or RealClientFactory()
        gateway_factory = CredentialResolver(factory).gateway_factory(settings)
        return settings, gateway_factory.create(), gateway_factory

    def _state_dir(self, args) -> str:
        value = getattr(args, "state_dir", None)
        if value:
            return os.path.expanduser(value)
        return os.path.expanduser("~/.fabriek/state")

    def main(self, argv: Sequence[str] | None = None) -> int:
        parser = build_parser()
        args = parser.parse_args(list(argv) if argv is not None else None)
        if not args.command:
            parser.print_help()
            return 0
        try:
            if args.command == "doctor":
                return self.doctor(args)
            if args.command == "orphans":
                return self.list_orphans(args)
            if args.command == "workspace":
                return (self.export_workspace(args)
                        if args.action == "export"
                        else self.abandon_workspace(args))
            if args.command == "egress":
                return self.prune_egress(args)
            if args.command == "reset":
                return self.reset(args)
        except BackendError as exc:
            print(f"FAIL: {exc}")
            return 1
        return 0

    @contextlib.contextmanager
    def _run_lease(self, settings, gateway, run_id, gateway_factory):
        key = RunKey(cluster_id=gateway.cluster_identity(),
                     namespace=settings.namespace, run_id=run_id)
        labels = {
            "fabriek.io/run": normalize(run_id),
            "fabriek.io/profile": settings.egress_profile,
        }
        guard = LeaseGuard(
            gateway, settings.namespace, key.lease_name(),
            new_holder("operator"), settings.leases, labels=labels)
        guard.acquire()
        lost = threading.Event()
        heartbeat = LeaseHeartbeat(
            guard, settings.leases.renew_seconds, lost)
        heartbeat.start()
        fence = Fence(lost, guard.check)
        try:
            yield guard, fence
        finally:
            heartbeat.stop()
            try:
                guard.release()
            except LeaseLostError:
                pass

    def doctor(self, args) -> int:
        config = _load_config(args.config)
        settings, gateway, _factory = self._open(config)
        failures = 0

        def report(name: str, ok: bool, detail: str) -> None:
            nonlocal failures
            if not ok:
                failures += 1
            print(f"{'PASS' if ok else 'FAIL'} {name}: {detail}")

        try:
            report("server-version", True, gateway.server_version() or "unknown")
        except BackendError as exc:
            report("server-version", False, str(exc))
        try:
            facts = gateway.namespace_facts(settings.namespace)
            report("namespace", True, settings.namespace)
            report("psa", facts.psa_enforced == "restricted",
                   f"pod-security enforce={facts.psa_enforced or 'unlabelled'}")
        except BackendError as exc:
            report("namespace", False, str(exc))
        try:
            expandable = gateway.storage_class_allows_expansion(
                settings.storage_class)
            report("storage-class", expandable is not None,
                   f"{settings.storage_class} "
                   f"(allowVolumeExpansion={expandable})")
        except BackendError as exc:
            report("storage-class", False, str(exc))
        try:
            from .cluster.gateway import PermissionCheck
            checks = [
                PermissionCheck("create", "batch", "jobs"),
                PermissionCheck("create", "", "pods"),
                PermissionCheck("create", "", "persistentvolumeclaims"),
                PermissionCheck("create", "networking.k8s.io",
                               "networkpolicies"),
                PermissionCheck("update", "networking.k8s.io",
                               "networkpolicies"),
                PermissionCheck("create", "", "secrets"),
                PermissionCheck("create", "coordination.k8s.io", "leases"),
                PermissionCheck("create", "", "configmaps"),
                PermissionCheck("update", "", "configmaps"),
                PermissionCheck("create", "", "services"),
                PermissionCheck("update", "", "services"),
                PermissionCheck("create", "apps", "deployments"),
                PermissionCheck("update", "apps", "deployments"),
                PermissionCheck("delete", "apps", "deployments"),
                PermissionCheck("get", "", "pods/log"),
                PermissionCheck("create", "", "pods/exec"),
            ]
            results = gateway.check_permissions(checks)
            denied = [f"{result.check.group or 'core'}/"
                      f"{result.check.resource}:{result.check.verb}"
                      for result in results if not result.allowed]
            for result in results:
                check = result.check
                report(f"permission {check.group or 'core'}/"
                       f"{check.resource}:{check.verb}", result.allowed,
                       result.reason or "allowed")
            report("permissions", not denied,
                   "all namespace-scoped verbs allowed" if not denied
                   else "denied: " + ", ".join(denied))
        except BackendError as exc:
            report("permissions", False, str(exc))
        try:
            EgressProfileCatalog.from_settings(settings)
            report("proxy-image", True,
                   "target egress profiles have a digest-pinned proxy image")
        except BackendError as exc:
            report("proxy-image", False, str(exc))
        try:
            import importlib.metadata
            installed = importlib.metadata.version("fabriek")
            major = installed.split(".", 1)[0]
            report("version-matrix", major.isdigit() and int(major) == 2,
                   f"fabriek {installed}; supported Fabriek 2.x, "
                   "public plugin API major 1")
        except Exception:
            report("version-matrix", True, "fabriek version not installed "
                   "via metadata; supported Fabriek 2.x")
        return 0 if failures == 0 else 1

    def list_orphans(self, args) -> int:
        config = _load_config(args.config)
        settings, gateway, _factory = self._open(config)
        ledger = RecoveryLedger(self._state_dir(args))
        entries = ledger.entries()
        if not entries:
            print(f"orphans in namespace {settings.namespace}: none")
            return 0
        for entry in entries:
            identity = ResourceIdentity(
                run=entry.run, session=entry.session, entry=entry.entry,
                namespace=entry.namespace)
            print(f"run {entry.run} pvc {entry.pvc_name} "
                  f"export_completed={entry.export_completed} "
                  f"abandoned={entry.abandoned} "
                  f"quarantine={entry.quarantine}")
            if entry.active_job:
                print(f"  active-job {entry.active_job.get('name')}")
            try:
                for state in gateway.list_by_role(
                        entry.namespace, identity.selector(), "transfer"):
                    print(f"  {state.kind} {state.name}")
            except BackendError as exc:
                print(f"  listing failed: {exc}")
        return 0

    def _load_entry(self, ledger, gateway, settings, run_id):
        entry = ledger.load_verified(run_id, gateway.cluster_identity(),
                                     settings.settings_hash())
        if entry is None:
            raise BackendConfigurationError(
                f"no recovery ledger for run {run_id!r}")
        if entry.run != run_id:
            raise BackendConfigurationError(
                f"the recovery ledger for {run_id!r} records run "
                f"{entry.run!r}; refusing to act on a different claim")
        return entry

    def _print_failures(self, report) -> int:
        failures = 0
        for reason in report.failed:
            print(f"FAIL: {reason}")
            failures += 1
        return failures

    def export_workspace(self, args) -> int:
        config = _load_config(args.config)
        settings, gateway, factory = self._open(config)
        ledger = RecoveryLedger(self._state_dir(args))
        with self._run_lease(settings, gateway, args.run, factory) as (
                _guard, fence):
            entry = self._load_entry(ledger, gateway, settings, args.run)
            if entry.quarantine:
                print(f"FAIL: the workspace PVC for run {args.run!r} is "
                      f"quarantined after a failed seed; run 'workspace "
                      f"reset --run {args.run}' to delete it")
                return 1
            identity = ResourceIdentity(
                run=entry.run, session=entry.session, entry=entry.entry,
                namespace=entry.namespace)
            policy = WorkspacePolicyDecoder().from_document(
                entry.policy or {}, entry.workspace)
            fence()
            archive = WorkspaceTransfer(gateway, settings, identity).export(
                entry.workspace, policy)
            mirror = ExportMirror()
            apply_report = mirror.apply(
                archive, mirror.plan(entry.workspace, policy), policy,
                seed=None, fence=fence)
            fence()
            entry.export_completed = True
            ledger.save(entry)
            report = OrphanReaper(gateway, identity, ledger, settings,
                                 fence=fence).reap(abandon=False, entry=entry)
            if self._print_failures(report):
                return 1
        print(f"exported run {args.run}: wrote={apply_report.written} "
              "absent=unknown")
        print("note: no seed inventory is available from the CLI; "
              "local-only files were left unchanged")
        return 0

    def abandon_workspace(self, args) -> int:
        config = _load_config(args.config)
        settings, gateway, factory = self._open(config)
        ledger = RecoveryLedger(self._state_dir(args))
        with self._run_lease(settings, gateway, args.run, factory) as (
                _guard, fence):
            entry = self._load_entry(ledger, gateway, settings, args.run)
            if entry.quarantine:
                print(f"FAIL: the workspace PVC for run {args.run!r} is "
                      f"quarantined after a failed seed; run 'workspace "
                      f"reset --run {args.run}' to delete it")
                return 1
            identity = ResourceIdentity(
                run=entry.run, session=entry.session, entry=entry.entry,
                namespace=entry.namespace)
            entry.abandoned = True
            ledger.save(entry)
            fence()
            report = OrphanReaper(gateway, identity, ledger, settings,
                                 fence=fence).reap(abandon=True, entry=entry)
            if self._print_failures(report):
                return 1
        print(f"abandoned run {args.run}")
        return 0

    @staticmethod
    def _reset_eligible(entry: LedgerEntry) -> bool:
        return bool(entry.quarantine or entry.export_completed
                    or entry.abandoned)

    def _reset_one(self, settings, gateway, factory, ledger, *,
                   entry=None, run_id=None) -> int:
        lease_run = entry.run if entry is not None else run_id
        with self._run_lease(settings, gateway, lease_run, factory) as (
                _guard, fence):
            if entry is None:
                entry = self._load_entry(ledger, gateway, settings, run_id)
            if (entry.cluster_id
                    and entry.cluster_id != gateway.cluster_identity()):
                print(f"FAIL: run {entry.run!r} belongs to a different "
                      "cluster; refusing to delete")
                return 1
            if (entry.settings_hash
                    and entry.settings_hash != settings.settings_hash()):
                print(f"FAIL: run {entry.run!r} was written with a different "
                      "settings hash; refusing to delete")
                return 1
            if not self._reset_eligible(entry):
                print(f"FAIL: run {entry.run!r} has no successful export, "
                      "recorded abandonment, or quarantine; refusing to "
                      "delete")
                return 1
            identity = ResourceIdentity(
                run=entry.run, session=entry.session, entry=entry.entry,
                namespace=entry.namespace)
            report = OrphanReaper(gateway, identity, ledger, settings,
                                 fence=fence).reap(
                abandon=entry.abandoned, entry=entry)
            if self._print_failures(report):
                return 1
        print(f"reset run {entry.run}")
        return 0

    def _reset_lock(self, state_dir: str):
        from pathlib import Path
        path = Path(state_dir) / "fabriek-kubernetes" / "locks" / "reset.lock"
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
        handle = os.fdopen(descriptor, "r+")
        deadline = time.monotonic() + _RESET_LOCK_TIMEOUT
        while True:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                return handle
            except OSError:
                if time.monotonic() >= deadline:
                    handle.close()
                    raise BackendConfigurationError(
                        "timed out waiting for the reset lock")
                time.sleep(0.05)

    def reset(self, args) -> int:
        config = _load_config(args.config)
        settings, gateway, factory = self._open(config)
        ledger = RecoveryLedger(self._state_dir(args))
        run_id = getattr(args, "run", None)
        failures = 0
        if run_id:
            return self._reset_one(settings, gateway, factory, ledger,
                                   run_id=run_id)
        lock = self._reset_lock(self._state_dir(args))
        try:
            for entry in ledger.entries():
                failures += self._reset_one(
                    settings, gateway, factory, ledger, entry=entry)
        finally:
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
            finally:
                lock.close()
        return 0 if failures == 0 else 1

    def prune_egress(self, args) -> int:
        config = _load_config(args.config)
        settings, gateway, factory = self._open(config)
        identity = ResourceIdentity(
            run="operator", session="operator", entry="operator",
            namespace=settings.namespace)
        installer = EgressProxyInstaller(gateway, settings, identity)
        supervisor = ProfileSupervisor(installer, settings, factory,
                                       run_fence=None)
        pruned = installer.prune(supervisor.hold)
        if pruned:
            print("pruned profiles: " + ", ".join(pruned))
        else:
            print(f"nothing to prune for namespace {settings.namespace}")
        return 0


def main(argv: Sequence[str] | None = None) -> int:
    return OperatorCli().main(argv)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

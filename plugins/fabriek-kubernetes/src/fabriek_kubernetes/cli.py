"""Plugin-owned operator CLI.

Local terminal commands only: ``doctor``, ``orphans list``,
``workspace export``, ``workspace abandon``, ``egress prune``, and ``reset``. The CLI is
not registered with Fabriek and prints no credential values. Every maintenance
command that touches a run takes the same run Lease the session uses.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence

from fabriek.plugin import BackendConfigurationError, BackendError, PluginConfig

from .cluster.gateway import KubernetesClientFactory
from .concurrency.keys import RunKey
from .concurrency.lease import LeaseGuard
from .credentials import CredentialResolver
from .egress.profiles import EgressProfileCatalog
from .egress.proxy import EgressProxyInstaller
from .identity import ResourceIdentity
from .recovery import OrphanReaper, RecoveryLedger
from .settings import SettingsResolver
from .workspace.export import ExportMirror
from .workspace.policy import WorkspacePolicyDecoder
from .workspace.transfer import WorkspaceTransfer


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
        factory = self._gateway_factory or KubernetesClientFactory()
        gateway = CredentialResolver(factory).resolve(settings)
        return settings, gateway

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

    def doctor(self, args) -> int:
        config = _load_config(args.config)
        settings, gateway = self._open(config)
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
                PermissionCheck("create", "", "secrets"),
                PermissionCheck("create", "coordination.k8s.io", "leases"),
                PermissionCheck("create", "", "configmaps"),
                PermissionCheck("get", "", "pods/log"),
                PermissionCheck("create", "", "pods/exec"),
            ]
            results = gateway.check_permissions(checks)
            denied = [result.check.resource for result in results
                      if not result.allowed]
            report("permissions", not denied,
                   "all namespace-scoped verbs allowed" if not denied
                   else "denied: " + ", ".join(denied))
        except BackendError as exc:
            report("permissions", False, str(exc))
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
        settings, gateway = self._open(config)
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
                  f"abandoned={entry.abandoned}")
            if entry.active_job:
                print(f"  active-job {entry.active_job.get('name')}")
            try:
                for state in gateway.list_by_role(
                        entry.namespace, identity.selector(), "transfer"):
                    print(f"  {state.kind} {state.name}")
            except BackendError as exc:
                print(f"  listing failed: {exc}")
        return 0

    def _preserved(self, args):
        config = _load_config(args.config)
        settings, gateway = self._open(config)
        ledger = RecoveryLedger(self._state_dir(args))
        entry = ledger.load_verified(args.run, gateway.cluster_identity(),
                                     settings.settings_hash())
        if entry is None:
            raise BackendConfigurationError(
                f"no recovery ledger for run {args.run!r}")
        return settings, gateway, ledger, entry

    def _lease(self, settings, gateway, entry) -> LeaseGuard:
        key = RunKey(cluster_id=gateway.cluster_identity(),
                     namespace=settings.namespace, run_id=entry.run)
        guard = LeaseGuard(gateway, settings.namespace, key.lease_name(),
                           f"operator:{os.getpid()}", settings.leases)
        guard.acquire()
        return guard

    def export_workspace(self, args) -> int:
        settings, gateway, ledger, entry = self._preserved(args)
        lease = self._lease(settings, gateway, entry)
        try:
            identity = ResourceIdentity(
                run=entry.run, session=entry.session, entry=entry.entry,
                namespace=entry.namespace)
            policy = WorkspacePolicyDecoder().from_document(
                entry.policy or {}, entry.workspace)
            archive = WorkspaceTransfer(
                gateway, settings, identity).export(policy)
            if archive.size_bytes == 0:
                report_exported = False
            else:
                report_exported = ExportMirror().apply(
                    archive, ExportMirror().plan(entry.workspace, policy),
                    policy).exported
            entry.export_completed = True
            ledger.save(entry)
            OrphanReaper(gateway, identity, ledger, settings).reap(
                abandon=False, entry=entry)
        finally:
            lease.release()
        print(f"exported run {args.run}: exported={report_exported}")
        return 0

    def abandon_workspace(self, args) -> int:
        settings, gateway, ledger, entry = self._preserved(args)
        lease = self._lease(settings, gateway, entry)
        try:
            identity = ResourceIdentity(
                run=entry.run, session=entry.session, entry=entry.entry,
                namespace=entry.namespace)
            entry.abandoned = True
            ledger.save(entry)
            OrphanReaper(gateway, identity, ledger, settings).reap(
                abandon=True, entry=entry)
        finally:
            lease.release()
        print(f"abandoned run {args.run}")
        return 0

    def reset(self, args) -> int:
        config = _load_config(args.config)
        settings, gateway = self._open(config)
        ledger = RecoveryLedger(self._state_dir(args))
        run_id = getattr(args, "run", None)
        if run_id:
            entry = ledger.load(run_id)
            if entry is None:
                raise BackendConfigurationError(
                    f"no recovery ledger for run {run_id!r}")
            entries = (entry,)
        else:
            entries = ledger.entries()
        failures = 0
        for entry in entries:
            if (entry.cluster_id
                    and entry.cluster_id != gateway.cluster_identity()):
                print(f"FAIL: run {entry.run!r} belongs to a different "
                      "cluster; refusing to delete")
                failures += 1
                continue
            if (entry.settings_hash
                    and entry.settings_hash != settings.settings_hash()):
                print(f"FAIL: run {entry.run!r} was written with a different "
                      "settings hash; refusing to delete")
                failures += 1
                continue
            if not (entry.export_completed or entry.abandoned):
                print(f"FAIL: run {entry.run!r} has no successful export or "
                      "recorded abandonment; refusing to delete")
                failures += 1
                continue
            identity = ResourceIdentity(
                run=entry.run, session=entry.session, entry=entry.entry,
                namespace=entry.namespace)
            lease = self._lease(settings, gateway, entry)
            try:
                OrphanReaper(gateway, identity, ledger, settings).reap(
                    abandon=entry.abandoned, entry=entry)
            finally:
                lease.release()
            print(f"reset run {entry.run}")
        return 0 if failures == 0 else 1

    def prune_egress(self, args) -> int:
        config = _load_config(args.config)
        settings, gateway = self._open(config)
        identity = ResourceIdentity(
            run="operator", session="operator", entry="operator",
            namespace=settings.namespace)
        catalog = EgressProfileCatalog.from_settings(settings)
        installer = EgressProxyInstaller(gateway, settings, identity)
        pruned = installer.prune()
        if pruned:
            print("pruned profiles: " + ", ".join(pruned))
        else:
            print(f"nothing to prune for namespace {settings.namespace}")
        return 0


def main(argv: Sequence[str] | None = None) -> int:
    return OperatorCli().main(argv)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

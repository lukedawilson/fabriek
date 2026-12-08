"""Plugin-owned operator CLI.

Local, terminal-only maintenance commands. It is not registered with Fabriek
and never imports a Fabriek internal package.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from fabriek.plugin import BackendError, PluginConfig

from .cleanup import CleanupCoordinator
from .cluster.gateway import KubernetesClientFactory
from .credentials import ClientFactory, CredentialResolver
from .egress.profiles import EgressProfileCatalog
from .egress.proxy import EgressProxyInstaller
from .identity import ResourceIdentity
from .recovery import LedgerEntry, RecoveryLedger, validate_recorded_settings
from .security import permission_matrix
from .settings import KubernetesSettings, SettingsResolver
from .workspace.export import ExportMirror
from .workspace.policy import WorkspacePolicyDecoder
from .workspace.transfer import WorkspaceTransfer
from .workspace.volume import RunVolume


class OperatorCli:
    def __init__(self, gateway=None, settings: KubernetesSettings | None = None,
                 client_factory: ClientFactory | None = None,
                 ledger: RecoveryLedger | None = None,
                 state_dir: str | None = None) -> None:
        self._gateway = gateway
        self._settings = settings
        self._client_factory = client_factory
        self._ledger = ledger
        self._state_dir = state_dir

    def _resolve(self, config: dict | None) -> tuple[object, KubernetesSettings]:
        if self._gateway is not None and self._settings is not None:
            return self._gateway, self._settings
        if config is None:
            raise BackendError(
                "operator CLI needs backend_config or an injected gateway")
        settings = SettingsResolver().resolve(PluginConfig(config))
        gateway = CredentialResolver(self._client_factory).resolve(settings)
        return gateway, settings

    def _ledger_for(self, state_dir: str | None) -> RecoveryLedger:
        if self._ledger is not None:
            return self._ledger
        resolved = state_dir or self._state_dir
        if not resolved:
            raise BackendError(
                "workspace commands require --state-dir to find the ledger")
        return RecoveryLedger(resolved)

    def main(self, argv: Sequence[str] | None = None,
             config: dict | None = None) -> int:
        parser = _build_parser()
        args = parser.parse_args(list(argv) if argv is not None else None)
        try:
            if args.command == "doctor":
                return self.doctor(config)
            if args.command == "orphans":
                return self.list_orphans(config)
            if args.command == "workspace":
                state_dir = getattr(args, "state_dir", None)
                if args.workspace_command == "export":
                    return self.export_workspace(config, args.scope, state_dir)
                return self.abandon_workspace(config, args.scope, state_dir)
            if args.command == "egress":
                return self.prune_egress(config)
        except BackendError as exc:
            print(f"FAIL {exc}", file=sys.stderr)
            return 1
        return 2

    def doctor(self, config: dict | None) -> int:
        try:
            gateway, settings = self._resolve(config)
        except BackendError as exc:
            print(f"FAIL configuration: {exc}")
            return 1
        failures = 0
        try:
            version = gateway.server_version()
        except Exception as exc:
            print(f"FAIL server: {type(exc).__name__}")
            failures += 1
        else:
            print(f"PASS server: {version}")
        try:
            facts = gateway.namespace_facts(settings.namespace)
        except Exception as exc:
            print(f"FAIL namespace {settings.namespace}: {type(exc).__name__}")
            failures += 1
        else:
            psa = facts.psa_enforced
            if psa == "restricted":
                print("PASS namespace psa: restricted")
            else:
                print(f"FAIL namespace psa: {psa or 'unset'}")
                failures += 1
        try:
            results = gateway.check_permissions(permission_matrix())
        except Exception as exc:
            print(f"FAIL permissions: {type(exc).__name__}")
            failures += 1
        else:
            for result in results:
                check = result.check
                label = f"{check.verb} {check.group}/{check.resource}"
                if result.allowed:
                    print(f"PASS permissions: {label}")
                else:
                    print(f"FAIL permissions: {label} {result.reason}")
                    failures += 1
        return 0 if failures == 0 else 1

    def list_orphans(self, config: dict | None) -> int:
        gateway, settings = self._resolve(config)
        jobs = gateway.list_jobs(
            settings.namespace,
            "app.kubernetes.io/managed-by=fabriek-kubernetes")
        if not jobs:
            print("no labelled resources")
            return 0
        for job in jobs:
            print(f"{job.namespace}/{job.name}")
        return 0

    def _scope_guard(self, gateway, ledger: RecoveryLedger, scope: str,
                     entry: LedgerEntry) -> None:
        identity = ResourceIdentity.from_ledger(entry, entry.namespace)
        for role in ("step", "provision"):
            active = [state for state in gateway.list_jobs(
                entry.namespace, identity.selector(role=role))
                if not state.terminal]
            if active:
                raise BackendError(
                    f"scope {scope!r} has an active Job {active[0].name!r}; "
                    "cancel it before maintenance")

    def export_workspace(self, config: dict | None, scope: str,
                         state_dir: str | None = None) -> int:
        gateway, settings = self._resolve(config)
        if not scope:
            print("FAIL scope is required")
            return 1
        ledger = self._ledger_for(state_dir)
        ledger.acquire_scope(scope)
        try:
            entry = ledger.load(scope)
            if entry is None:
                print(f"FAIL no preserved workspace recorded for scope {scope}")
                return 1
            validate_recorded_settings(entry, settings)
            self._scope_guard(gateway, ledger, scope, entry)
            identity = ResourceIdentity.from_ledger(entry, entry.namespace)
            entry_settings = replace(
                settings, namespace=entry.namespace,
                workspace_mount_path=(
                    entry.workspace_mount_path
                    or settings.workspace_mount_path),
                transfer_image=entry.transfer_image or settings.transfer_image,
                egress_profile=(
                    entry.egress_profile or settings.egress_profile))
            policy = WorkspacePolicyDecoder().from_snapshot(entry.policy)
            archive = WorkspaceTransfer(
                gateway, entry_settings, identity).export(policy)
            if not archive.complete:
                archive.close()
                print("FAIL the exported archive is incomplete; preserving "
                      "the recorded workspace")
                return 1
            mirror = ExportMirror()
            baseline = tuple(
                _baseline_entry(item) for item in (entry.baseline or ()))
            report = mirror.apply(archive, mirror.plan(
                entry.workspace, policy, baseline=baseline))
            print(f"exported={report.exported} {report.detail}")
            entry.export_completed = True
            ledger.save(entry)
            return self._delete_preserved(
                gateway, entry_settings, ledger, entry, identity)
        finally:
            ledger.release_scope(scope)

    def abandon_workspace(self, config: dict | None, scope: str,
                          state_dir: str | None = None) -> int:
        gateway, settings = self._resolve(config)
        if not scope:
            print("FAIL scope is required")
            return 1
        ledger = self._ledger_for(state_dir)
        ledger.acquire_scope(scope)
        try:
            entry = ledger.load(scope)
            if entry is None:
                print(f"FAIL no preserved workspace recorded for scope {scope}")
                return 1
            validate_recorded_settings(entry, settings)
            self._scope_guard(gateway, ledger, scope, entry)
            identity = ResourceIdentity.from_ledger(entry, entry.namespace)
            entry_settings = replace(
                settings, namespace=entry.namespace,
                workspace_mount_path=(
                    entry.workspace_mount_path
                    or settings.workspace_mount_path),
                transfer_image=entry.transfer_image or settings.transfer_image,
                egress_profile=(
                    entry.egress_profile or settings.egress_profile))
            volume = RunVolume(gateway, entry_settings, identity)
            volume.pvc_name = entry.pvc_name
            volume.job_started = True
            volume.export_completed = entry.export_completed
            volume.abandoned = True
            coordinator = CleanupCoordinator(
                gateway, identity, volume, entry_settings)
            plan = coordinator.plan(
                job_started=True, export_completed=entry.export_completed,
                abandoned=True)
            try:
                report = coordinator.execute(plan)
            except BackendError as exc:
                print(f"FAIL cleanup: {exc}; the PVC and ledger are preserved")
                return 1
            ledger.clear(entry.scope)
            print(f"deleted {len(report.deleted)} resources")
            return 0
        finally:
            ledger.release_scope(scope)

    def _delete_preserved(self, gateway, settings: KubernetesSettings,
                          ledger: RecoveryLedger, entry: LedgerEntry,
                          identity: ResourceIdentity) -> int:
        volume = RunVolume(gateway, settings, identity)
        volume.pvc_name = entry.pvc_name
        volume.job_started = True
        volume.export_completed = entry.export_completed
        volume.abandoned = entry.abandoned
        coordinator = CleanupCoordinator(gateway, identity, volume, settings)
        plan = coordinator.plan(
            job_started=True,
            export_completed=entry.export_completed,
            abandoned=entry.abandoned)
        try:
            report = coordinator.execute(plan)
        except BackendError as exc:
            print(f"FAIL cleanup: {exc}; the PVC and ledger are preserved")
            return 1
        ledger.clear(entry.scope)
        print(f"deleted {len(report.deleted)} resources")
        return 0

    def prune_egress(self, config: dict | None) -> int:
        gateway, settings = self._resolve(config)
        catalog = EgressProfileCatalog.from_settings(settings)
        active = {catalog.get(name).label_value for name in catalog.names()}
        live = gateway.network_policy_profile_values(settings.namespace)
        active |= live
        removed = EgressProxyInstaller(gateway, settings).prune(active)
        if not removed:
            print("egress prune: no unreferenced profiles")
        else:
            print(f"egress prune: removed {', '.join(removed)}")
        return 0


def _baseline_entry(item):
    from .workspace.archive import BaselineEntry
    if isinstance(item, BaselineEntry):
        return item
    return BaselineEntry(**item)


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    config: dict | None = None
    if args.config:
        try:
            loaded = json.loads(Path(args.config).read_text("utf-8"))
        except (OSError, ValueError) as exc:
            print(f"FAIL config {args.config}: {exc}", file=sys.stderr)
            return 1
        if not isinstance(loaded, dict):
            print("FAIL config: backend_config must be a JSON object",
                  file=sys.stderr)
            return 1
        config = loaded
    return OperatorCli(
        client_factory=KubernetesClientFactory(),
        state_dir=getattr(args, "state_dir", None)).main(argv, config)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="fabriek-kubernetes")
    parser.add_argument("--config", default=None,
                        help="path to a JSON backend_config file")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor")
    orphans = sub.add_parser("orphans")
    orphans_sub = orphans.add_subparsers(dest="orphans_command")
    orphans_sub.add_parser("list")
    workspace = sub.add_parser("workspace")
    workspace_sub = workspace.add_subparsers(dest="workspace_command", required=True)
    export = workspace_sub.add_parser("export")
    export.add_argument("--scope", default="")
    export.add_argument("--state-dir", default=None)
    abandon = workspace_sub.add_parser("abandon")
    abandon.add_argument("--scope", default="")
    abandon.add_argument("--state-dir", default=None)
    egress = sub.add_parser("egress")
    egress_sub = egress.add_subparsers(dest="egress_command", required=True)
    egress_sub.add_parser("prune")
    return parser


if __name__ == "__main__":
    raise SystemExit(main())

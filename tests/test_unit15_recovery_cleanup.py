"""Unit-15: recovery ledger, scope lock, reaping, and cleanup planning."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "support"))

from fabriek.plugin import BackendExecutionError, BackendOpenRequest  # noqa: E402
from fabriek_kubernetes.cleanup import CleanupCoordinator  # noqa: E402
from fabriek_kubernetes.identity import ResourceIdentity  # noqa: E402
from fabriek_kubernetes.recovery import (  # noqa: E402
    LedgerEntry,
    OrphanReaper,
    RecoveryLedger,
)
from fabriek_kubernetes.settings import KubernetesSettings  # noqa: E402
from fabriek_kubernetes.workspace.volume import RunVolume  # noqa: E402
from unit15_fake_gateway import FakeClusterGateway  # noqa: E402


def _settings():
    return KubernetesSettings(
        namespace="fabriek", service_account="runner",
        image="step@sha256:" + "a" * 64,
        transfer_image="t@sha256:" + "b" * 64, storage_class="standard")


def _identity(tmp_path):
    request = BackendOpenRequest(run_id="run-1", workspace=str(tmp_path),
                                 state_dir=str(tmp_path))
    return ResourceIdentity.create(request, _settings())


def test_ledger_round_trips_and_clears(tmp_path):
    ledger = RecoveryLedger(str(tmp_path))
    entry = LedgerEntry(scope="abc", run="run", session="sess", entry="e",
                        namespace="fabriek", pvc_name="pvc",
                        workspace=str(tmp_path))
    ledger.save(entry)
    loaded = ledger.load("abc")
    assert loaded is not None and loaded.pvc_name == "pvc"
    ledger.clear("abc")
    assert ledger.load("abc") is None


def test_scope_lock_refuses_a_live_owner(tmp_path):
    ledger = RecoveryLedger(str(tmp_path))
    root = tmp_path / "fabriek-kubernetes" / "ledger"
    root.mkdir(parents=True)
    (root / "scope.lock").write_text("1")
    with pytest.raises(BackendExecutionError):
        ledger.acquire_scope("scope")


def test_scope_lock_acquires_and_releases(tmp_path):
    ledger = RecoveryLedger(str(tmp_path))
    ledger.acquire_scope("scope")
    ledger.release_scope("scope")
    ledger.acquire_scope("scope")


def test_reaper_preserves_without_an_export(tmp_path):
    gateway = FakeClusterGateway()
    identity = _identity(tmp_path)
    ledger = RecoveryLedger(str(tmp_path))
    ledger.save(LedgerEntry(
        scope=identity.scope, run=identity.run, session="old-session",
        entry=identity.entry, namespace="fabriek", pvc_name=identity.name("pvc"),
        workspace=str(tmp_path), export_completed=False))
    report = OrphanReaper(gateway, identity, ledger, _settings()).reap()
    assert report.preserved
    assert report.reaped == ()


def test_reaper_reaps_after_an_export(tmp_path):
    gateway = FakeClusterGateway()
    identity = _identity(tmp_path)
    ledger = RecoveryLedger(str(tmp_path))
    ledger.save(LedgerEntry(
        scope=identity.scope, run=identity.run, session="old-session",
        entry=identity.entry, namespace="fabriek", pvc_name=identity.name("pvc"),
        workspace=str(tmp_path), export_completed=True))
    report = OrphanReaper(gateway, identity, ledger, _settings()).reap()
    assert identity.name("pvc") in report.reaped


def test_cleanup_plan_preserves_a_maybe_unique_workspace(tmp_path):
    gateway = FakeClusterGateway()
    settings = _settings()
    identity = _identity(tmp_path)
    volume = RunVolume(gateway, settings, identity)
    coordinator = CleanupCoordinator(gateway, identity, volume, settings)
    plan = coordinator.plan(job_started=True, export_completed=False,
                            abandoned=False)
    assert plan.preserve and not plan.delete


def test_cleanup_plan_deletes_after_an_export(tmp_path):
    gateway = FakeClusterGateway()
    settings = _settings()
    identity = _identity(tmp_path)
    volume = RunVolume(gateway, settings, identity)
    coordinator = CleanupCoordinator(gateway, identity, volume, settings)
    plan = coordinator.plan(job_started=True, export_completed=True,
                            abandoned=False)
    assert plan.delete and not plan.preserve
    assert volume.pvc_name in plan.delete


def test_reaper_reaps_the_full_run_resource_set(tmp_path):
    from fabriek_kubernetes.cluster.gateway import PodState, PvcState
    from unit15_fake_gateway import FakeJob

    gateway = FakeClusterGateway()
    current = _identity(tmp_path)
    prior = ResourceIdentity(scope=current.scope, run=current.run,
                             session="old-session", entry=current.entry,
                             namespace="fabriek")
    namespace = prior.namespace
    pvc = prior.name("pvc")
    gateway.pvcs[(namespace, pvc)] = PvcState(
        name=pvc, namespace=namespace, requested_size="1Gi",
        bound_size="1Gi", phase="Bound", storage_class="standard")
    job = FakeJob(name=prior.name("step", step="dev", execution=1),
                  namespace=namespace, command="true", role="step",
                  labels=prior.labels("step", step="dev", execution=1),
                  pod_name="pod-1", outcome="succeeded")
    gateway.jobs[(namespace, job.name)] = job
    gateway.pods[(namespace, "pod-1")] = PodState(
        name="pod-1", namespace=namespace, phase="Succeeded")
    secret = prior.name("secret", execution=1)
    gateway.create_secret({"metadata": {
        "name": secret, "namespace": namespace,
        "labels": prior.labels("secret", execution=1)}})
    netpol = prior.name("netpol")
    gateway.apply_network_policy({"metadata": {
        "name": netpol, "namespace": namespace,
        "labels": prior.labels("network-policy")}})
    ledger = RecoveryLedger(str(tmp_path))
    ledger.save(LedgerEntry(
        scope=current.scope, run=current.run, session="old-session",
        entry=current.entry, namespace=namespace, pvc_name=pvc,
        workspace=str(tmp_path), export_completed=True))

    report = OrphanReaper(gateway, current, ledger, _settings()).reap()

    assert job.name in report.reaped
    assert secret in report.reaped
    assert netpol in report.reaped
    assert pvc in report.reaped
    assert gateway.jobs[(namespace, job.name)].deleted is True
    assert (namespace, pvc) not in gateway.pvcs
    assert (namespace, secret) not in gateway.secrets
    assert (namespace, netpol) not in gateway.network_policies
    assert ledger.load(current.scope) is None


def test_reaper_raises_and_preserves_the_ledger_on_a_failed_delete(tmp_path):
    class _FailSecretGateway(FakeClusterGateway):
        def delete_secret(self, name, namespace):
            raise RuntimeError("secret delete denied")

    gateway = _FailSecretGateway()
    current = _identity(tmp_path)
    prior = ResourceIdentity(scope=current.scope, run=current.run,
                             session="old-session", entry=current.entry,
                             namespace="fabriek")
    secret = prior.name("secret", execution=1)
    gateway.create_secret({"metadata": {
        "name": secret, "namespace": prior.namespace,
        "labels": prior.labels("secret", execution=1)}})
    ledger = RecoveryLedger(str(tmp_path))
    ledger.save(LedgerEntry(
        scope=current.scope, run=current.run, session="old-session",
        entry=current.entry, namespace=prior.namespace,
        pvc_name=prior.name("pvc"), workspace=str(tmp_path),
        export_completed=True))

    with pytest.raises(BackendExecutionError):
        OrphanReaper(gateway, current, ledger, _settings()).reap()
    assert ledger.load(current.scope) is not None


def test_a_corrupt_ledger_fails_loudly(tmp_path):
    ledger = RecoveryLedger(str(tmp_path))
    root = tmp_path / "fabriek-kubernetes" / "ledger"
    root.mkdir(parents=True)
    (root / "scope.json").write_text("{not valid json", "utf-8")
    with pytest.raises(BackendExecutionError):
        ledger.load("scope")

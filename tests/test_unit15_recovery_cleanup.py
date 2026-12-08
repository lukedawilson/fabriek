"""Unit-15: recovery ledger, scope lock, reaping, and cleanup planning."""

from __future__ import annotations

import os
import subprocess
import sys
import time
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


def _hold_scope_in_child(state_dir: Path, scope: str):
    marker = state_dir / "child-acquired"
    script = (
        "import sys, time\n"
        "from fabriek_kubernetes.recovery import RecoveryLedger\n"
        "ledger = RecoveryLedger(sys.argv[1])\n"
        "ledger.acquire_scope(sys.argv[2])\n"
        "open(sys.argv[3], 'w').write('ok')\n"
        "time.sleep(30)\n"
    )
    env = dict(os.environ)
    plugin_src = str(Path(__file__).resolve().parents[1] / "plugins" /
                     "fabriek-kubernetes" / "src")
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = (plugin_src if not existing
                         else plugin_src + os.pathsep + existing)
    process = subprocess.Popen(
        [sys.executable, "-c", script, str(state_dir), scope, str(marker)],
        env=env)
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        if marker.is_file():
            return process
        if process.poll() is not None:
            raise AssertionError(
                f"child exited before acquiring: {process.returncode}")
        time.sleep(0.02)
    process.kill()
    raise AssertionError("child did not acquire the scope within 10s")


def test_scope_lock_refuses_a_live_child_holder(tmp_path):
    ledger = RecoveryLedger(str(tmp_path))
    process = _hold_scope_in_child(tmp_path, "scope")
    try:
        with pytest.raises(BackendExecutionError):
            ledger.acquire_scope("scope")
    finally:
        process.terminate()
        process.wait(timeout=10)
    ledger.acquire_scope("scope")
    ledger.release_scope("scope")


def test_scope_lock_acquires_and_releases(tmp_path):
    ledger = RecoveryLedger(str(tmp_path))
    ledger.acquire_scope("scope")
    ledger.release_scope("scope")
    ledger.acquire_scope("scope")
    ledger.release_scope("scope")


def test_release_keeps_the_lock_file(tmp_path):
    ledger = RecoveryLedger(str(tmp_path))
    ledger.acquire_scope("scope")
    lock = (tmp_path / "fabriek-kubernetes" / "ledger" / "scope.lock")
    assert lock.is_file()
    ledger.release_scope("scope")
    assert lock.is_file()
    ledger.acquire_scope("scope")
    ledger.release_scope("scope")


def test_a_leftover_lock_file_does_not_grant_ownership(tmp_path):
    root = tmp_path / "fabriek-kubernetes" / "ledger"
    root.mkdir(parents=True)
    (root / "scope.lock").write_text("999999")
    ledger = RecoveryLedger(str(tmp_path))
    ledger.acquire_scope("scope")
    ledger.release_scope("scope")


def test_a_flock_failure_is_a_typed_configuration_error(tmp_path, monkeypatch):
    import errno

    import fabriek_kubernetes.recovery as recovery_module
    from fabriek.plugin import BackendConfigurationError

    ledger = RecoveryLedger(str(tmp_path))

    def deny(*args, **kwargs):
        raise OSError(errno.EACCES, "lock denied")

    monkeypatch.setattr(recovery_module.fcntl, "flock", deny)
    with pytest.raises(BackendConfigurationError):
        ledger.acquire_scope("scope")
    ledger.release_scope("scope")


def test_release_after_a_failed_acquire_is_a_no_op(tmp_path, monkeypatch):
    import errno

    import fabriek_kubernetes.recovery as recovery_module
    from fabriek.plugin import BackendConfigurationError

    ledger = RecoveryLedger(str(tmp_path))

    def deny(*args, **kwargs):
        raise OSError(errno.EACCES, "lock denied")

    monkeypatch.setattr(recovery_module.fcntl, "flock", deny)
    with pytest.raises(BackendConfigurationError):
        ledger.acquire_scope("scope")
    ledger.release_scope("scope")


def test_two_ledgers_release_only_their_own_scope(tmp_path):
    first = RecoveryLedger(str(tmp_path))
    second = RecoveryLedger(str(tmp_path))
    third = RecoveryLedger(str(tmp_path))
    first.acquire_scope("first")
    second.acquire_scope("second")
    try:
        first.release_scope("second")
        with pytest.raises(BackendExecutionError):
            third.acquire_scope("second")
    finally:
        first.release_scope("first")
        second.release_scope("second")


def test_in_process_holder_refuses_before_open(tmp_path, monkeypatch):
    import fabriek_kubernetes.recovery as recovery_module

    ledger = RecoveryLedger(str(tmp_path))
    ledger.acquire_scope("scope")
    calls = []

    def fail_open(*args, **kwargs):
        calls.append(args)
        raise AssertionError("os.open must not be reached")

    monkeypatch.setattr(recovery_module.os, "open", fail_open)
    try:
        with pytest.raises(BackendExecutionError):
            ledger.acquire_scope("scope")
        assert calls == []
    finally:
        ledger.release_scope("scope")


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
        def delete_secret(self, name, namespace, *, timeout=None):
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


def test_scope_lock_is_atomic_and_guards_in_process(tmp_path):
    ledger = RecoveryLedger(str(tmp_path))
    ledger.acquire_scope("atomic-scope")
    try:
        with pytest.raises(BackendExecutionError):
            ledger.acquire_scope("atomic-scope")
    finally:
        ledger.release_scope("atomic-scope")


def test_orphan_seconds_defers_reaping_a_recently_dead_owner(tmp_path):
    current = _identity(tmp_path)
    ledger = RecoveryLedger(str(tmp_path))
    ledger.save(LedgerEntry(
        scope=current.scope, run=current.run, session="old-session",
        entry=current.entry, namespace="fabriek",
        pvc_name=current.name("pvc"), workspace=str(tmp_path),
        export_completed=True, owner_pid=999999))
    report = OrphanReaper(FakeClusterGateway(), current, ledger,
                          _settings()).reap()
    assert report.preserved


def test_a_workload_delete_failure_stops_before_netpol_and_pvc(tmp_path):
    from fabriek_kubernetes.cluster.gateway import PvcState

    class _FailJob(FakeClusterGateway):
        def delete_job(self, name, namespace, *, propagation="Foreground",
                       timeout=None):
            raise RuntimeError("job delete denied")

    gateway = _FailJob()
    current = _identity(tmp_path)
    prior = ResourceIdentity(scope=current.scope, run=current.run,
                             session="old-session", entry=current.entry,
                             namespace="fabriek")
    from unit15_fake_gateway import FakeJob
    job = FakeJob(name=prior.name("step", step="dev", execution=1),
                  namespace="fabriek", command="true", role="step",
                  labels=prior.labels("step", step="dev", execution=1),
                  pod_name="pod-1", outcome="succeeded")
    gateway.jobs[("fabriek", job.name)] = job
    pvc = prior.name("pvc")
    gateway.pvcs[("fabriek", pvc)] = PvcState(
        name=pvc, namespace="fabriek", requested_size="1Gi",
        bound_size="1Gi", phase="Bound", storage_class="standard")
    netpol = prior.name("netpol")
    gateway.apply_network_policy({"metadata": {
        "name": netpol, "namespace": "fabriek",
        "labels": prior.labels("network-policy")}})
    ledger = RecoveryLedger(str(tmp_path))
    ledger.save(LedgerEntry(
        scope=current.scope, run=current.run, session="old-session",
        entry=current.entry, namespace="fabriek", pvc_name=pvc,
        workspace=str(tmp_path), export_completed=True))
    with pytest.raises(BackendExecutionError):
        OrphanReaper(gateway, current, ledger, _settings()).reap()
    assert ("fabriek", netpol) in gateway.network_policies
    assert ("fabriek", pvc) in gateway.pvcs
    assert ledger.load(current.scope) is not None


def test_cleanup_workload_failure_stops_before_netpol_and_pvc(tmp_path):
    from fabriek.plugin import BackendCleanupError
    from fabriek_kubernetes.cluster.gateway import PvcState
    from unit15_fake_gateway import FakeJob

    class _FailJob(FakeClusterGateway):
        def delete_job(self, name, namespace, *, propagation="Foreground",
                       timeout=None):
            raise RuntimeError("job delete denied")

    gateway = _FailJob()
    settings = _settings()
    identity = _identity(tmp_path)
    volume = RunVolume(gateway, settings, identity)
    gateway.pvcs[(identity.namespace, volume.pvc_name)] = PvcState(
        name=volume.pvc_name, namespace=identity.namespace,
        requested_size="1Gi", bound_size="1Gi", phase="Bound",
        storage_class="standard")
    job = FakeJob(name=identity.name("step", step="dev", execution=1),
                  namespace=identity.namespace, command="true", role="step",
                  labels=identity.labels("step", step="dev", execution=1),
                  pod_name="pod-1", outcome="succeeded")
    gateway.jobs[(identity.namespace, job.name)] = job
    gateway.apply_network_policy({"metadata": {
        "name": identity.name("netpol"), "namespace": identity.namespace,
        "labels": identity.labels("network-policy")}})
    coordinator = CleanupCoordinator(gateway, identity, volume, settings)
    plan = coordinator.plan(job_started=True, export_completed=True,
                            abandoned=False)
    with pytest.raises(BackendCleanupError):
        coordinator.execute(plan)
    assert (identity.namespace, identity.name("netpol")) in gateway.network_policies
    assert (identity.namespace, volume.pvc_name) in gateway.pvcs


def test_cleanup_deadline_stops_remaining_steps(tmp_path):
    import time
    from fabriek.plugin import BackendCleanupError
    from fabriek_kubernetes.cluster.gateway import PvcState
    from fabriek_kubernetes.settings import Timeouts
    from unit15_fake_gateway import FakeJob

    class _SlowJob(FakeClusterGateway):
        def delete_job(self, name, namespace, *, propagation="Foreground",
                       timeout=None):
            time.sleep(0.2)
            super().delete_job(name, namespace, propagation=propagation)

    gateway = _SlowJob()
    settings = KubernetesSettings(
        namespace="fabriek", service_account="runner",
        image="step@sha256:" + "a" * 64,
        transfer_image="t@sha256:" + "b" * 64, storage_class="standard",
        timeouts=Timeouts(cleanup_seconds=0.05))
    identity = _identity(tmp_path)
    volume = RunVolume(gateway, settings, identity)
    gateway.pvcs[(identity.namespace, volume.pvc_name)] = PvcState(
        name=volume.pvc_name, namespace=identity.namespace,
        requested_size="1Gi", bound_size="1Gi", phase="Bound",
        storage_class="standard")
    job = FakeJob(name=identity.name("step", step="dev", execution=1),
                  namespace=identity.namespace, command="true", role="step",
                  labels=identity.labels("step", step="dev", execution=1),
                  pod_name="pod-1", outcome="succeeded")
    gateway.jobs[(identity.namespace, job.name)] = job
    coordinator = CleanupCoordinator(gateway, identity, volume, settings)
    plan = coordinator.plan(job_started=True, export_completed=True,
                            abandoned=False)
    with pytest.raises(BackendCleanupError):
        coordinator.execute(plan)
    assert (identity.namespace, volume.pvc_name) in gateway.pvcs


def test_recorded_settings_mismatch_is_refused(tmp_path):
    from fabriek_kubernetes.recovery import validate_recorded_settings

    entry = LedgerEntry(scope="s", run="r", session="x", entry="e",
                        namespace="other", pvc_name="pvc",
                        workspace=str(tmp_path), workspace_mount_path="/w",
                        transfer_image="t@sha256:" + "b" * 64,
                        egress_profile="internet")
    with pytest.raises(BackendExecutionError):
        validate_recorded_settings(entry, _settings())


def test_cleanup_bounds_each_delete_by_the_api_cap(tmp_path):
    from fabriek_kubernetes.settings import Timeouts
    from unit15_fake_gateway import FakeJob

    gateway = FakeClusterGateway()
    settings = KubernetesSettings(
        namespace="fabriek", service_account="runner",
        image="step@sha256:" + "a" * 64,
        transfer_image="t@sha256:" + "b" * 64, storage_class="standard",
        timeouts=Timeouts(cleanup_seconds=120, api_seconds=7))
    identity = _identity(tmp_path)
    volume = RunVolume(gateway, settings, identity)
    job = FakeJob(name=identity.name("step", step="dev", execution=1),
                  namespace=identity.namespace, command="true", role="step",
                  labels=identity.labels("step", step="dev", execution=1),
                  pod_name="pod-1", outcome="succeeded")
    gateway.jobs[(identity.namespace, job.name)] = job
    coordinator = CleanupCoordinator(gateway, identity, volume, settings)
    coordinator.execute(coordinator.plan(
        job_started=True, export_completed=True, abandoned=False))
    assert gateway.delete_timeouts[f"job:{job.name}"] == 7


def test_reaper_bounds_each_delete_by_the_api_cap(tmp_path):
    from fabriek_kubernetes.settings import Timeouts
    from unit15_fake_gateway import FakeJob

    gateway = FakeClusterGateway()
    current = _identity(tmp_path)
    prior = ResourceIdentity(scope=current.scope, run=current.run,
                             session="old-session", entry=current.entry,
                             namespace="fabriek")
    job = FakeJob(name=prior.name("step", step="dev", execution=1),
                  namespace="fabriek", command="true", role="step",
                  labels=prior.labels("step", step="dev", execution=1),
                  pod_name="pod-1", outcome="succeeded")
    gateway.jobs[("fabriek", job.name)] = job
    ledger = RecoveryLedger(str(tmp_path))
    ledger.save(LedgerEntry(
        scope=current.scope, run=current.run, session="old-session",
        entry=current.entry, namespace="fabriek",
        pvc_name=prior.name("pvc"), workspace=str(tmp_path),
        export_completed=True))
    settings = KubernetesSettings(
        namespace="fabriek", service_account="runner",
        image="step@sha256:" + "a" * 64,
        transfer_image="t@sha256:" + "b" * 64, storage_class="standard",
        timeouts=Timeouts(cleanup_seconds=120, api_seconds=9))
    OrphanReaper(gateway, current, ledger, settings).reap()
    assert gateway.delete_timeouts[f"job:{job.name}"] == 9


def test_cleanup_waits_for_pods_before_deleting_isolation_and_storage(tmp_path):
    from dataclasses import replace
    from fabriek.plugin import BackendCleanupError
    from fabriek_kubernetes.cluster.gateway import PvcState
    from fabriek_kubernetes.settings import Timeouts

    class _NoopPodDelete(FakeClusterGateway):
        def delete_pod(self, name, namespace, *, timeout=None):
            self.delete_timeouts[f"pod:{name}"] = timeout

    gateway = _NoopPodDelete()
    settings = replace(_settings(), timeouts=Timeouts(
        cleanup_seconds=0.1, api_seconds=0.05))
    identity = _identity(tmp_path)
    volume = RunVolume(gateway, settings, identity)
    gateway.pvcs[(identity.namespace, volume.pvc_name)] = PvcState(
        name=volume.pvc_name, namespace=identity.namespace,
        requested_size="1Gi", bound_size="1Gi", phase="Bound",
        storage_class="standard")
    gateway.apply_network_policy({"metadata": {
        "name": identity.name("netpol"), "namespace": identity.namespace,
        "labels": identity.labels("network-policy")}})
    secret = identity.name("secret", execution=1)
    gateway.create_secret({"metadata": {
        "name": secret, "namespace": identity.namespace,
        "labels": identity.labels("secret", execution=1)}})
    gateway.create_pod({"metadata": {
        "name": "pod-1", "namespace": identity.namespace,
        "labels": identity.labels("step", step="dev", execution=1)}})
    coordinator = CleanupCoordinator(gateway, identity, volume, settings)
    plan = coordinator.plan(job_started=True, export_completed=True,
                            abandoned=False)
    with pytest.raises(BackendCleanupError):
        coordinator.execute(plan)
    assert (identity.namespace, identity.name("netpol")) in gateway.network_policies
    assert (identity.namespace, volume.pvc_name) in gateway.pvcs
    assert (identity.namespace, secret) in gateway.secrets


def test_reaper_waits_for_pods_before_deleting_isolation_and_storage(tmp_path):
    from dataclasses import replace
    from fabriek_kubernetes.cluster.gateway import PvcState
    from fabriek_kubernetes.settings import Timeouts

    class _NoopPodDelete(FakeClusterGateway):
        def delete_pod(self, name, namespace, *, timeout=None):
            self.delete_timeouts[f"pod:{name}"] = timeout

    gateway = _NoopPodDelete()
    current = _identity(tmp_path)
    settings = replace(_settings(), timeouts=Timeouts(
        cleanup_seconds=0.1, api_seconds=0.05))
    prior = ResourceIdentity(scope=current.scope, run=current.run,
                             session="old-session", entry=current.entry,
                             namespace="fabriek")
    pvc = prior.name("pvc")
    gateway.pvcs[(prior.namespace, pvc)] = PvcState(
        name=pvc, namespace=prior.namespace, requested_size="1Gi",
        bound_size="1Gi", phase="Bound", storage_class="standard")
    gateway.apply_network_policy({"metadata": {
        "name": prior.name("netpol"), "namespace": prior.namespace,
        "labels": prior.labels("network-policy")}})
    secret = prior.name("secret", execution=1)
    gateway.create_secret({"metadata": {
        "name": secret, "namespace": prior.namespace,
        "labels": prior.labels("secret", execution=1)}})
    gateway.create_pod({"metadata": {
        "name": "pod-1", "namespace": prior.namespace,
        "labels": prior.labels("step", step="dev", execution=1)}})
    ledger = RecoveryLedger(str(tmp_path))
    ledger.save(LedgerEntry(
        scope=current.scope, run=current.run, session="old-session",
        entry=current.entry, namespace=prior.namespace, pvc_name=pvc,
        workspace=str(tmp_path), export_completed=True))
    with pytest.raises(BackendExecutionError):
        OrphanReaper(gateway, current, ledger, settings).reap()
    assert (prior.namespace, prior.name("netpol")) in gateway.network_policies
    assert (prior.namespace, pvc) in gateway.pvcs
    assert (prior.namespace, secret) in gateway.secrets
    assert ledger.load(current.scope) is not None


def _pvc(gateway, name, namespace):
    from fabriek_kubernetes.cluster.gateway import PvcState

    gateway.pvcs[(namespace, name)] = PvcState(
        name=name, namespace=namespace, requested_size="1Gi",
        bound_size="1Gi", phase="Bound", storage_class="standard")


def _netpol(gateway, identity):
    gateway.apply_network_policy({"metadata": {
        "name": identity.name("netpol"), "namespace": identity.namespace,
        "labels": identity.labels("network-policy")}})


def _secret(gateway, identity, execution=1):
    name = identity.name("secret", execution=execution)
    gateway.create_secret({"metadata": {
        "name": name, "namespace": identity.namespace,
        "labels": identity.labels("secret", execution=execution)}})
    return name


def test_a_network_policy_delete_failure_preserves_the_pvc(tmp_path):
    from fabriek.plugin import BackendCleanupError
    from fabriek_kubernetes.cluster.gateway import PvcState  # noqa: F401

    settings = _settings()
    identity = _identity(tmp_path)
    volume = RunVolume(FakeClusterGateway(), settings, identity)
    cleanup_gateway = FakeClusterGateway()
    _pvc(cleanup_gateway, volume.pvc_name, identity.namespace)
    _netpol(cleanup_gateway, identity)
    cleanup_gateway.fail_deletes.add(f"netpol:{identity.name('netpol')}")
    coordinator = CleanupCoordinator(cleanup_gateway, identity, volume,
                                     settings)
    plan = coordinator.plan(job_started=True, export_completed=True,
                            abandoned=False)
    with pytest.raises(BackendCleanupError):
        coordinator.execute(plan)
    assert (identity.namespace, volume.pvc_name) in cleanup_gateway.pvcs

    reaper_gateway = FakeClusterGateway()
    prior = ResourceIdentity(scope=identity.scope, run=identity.run,
                             session="old-session", entry=identity.entry,
                             namespace="fabriek")
    pvc = prior.name("pvc")
    _pvc(reaper_gateway, pvc, prior.namespace)
    _netpol(reaper_gateway, prior)
    reaper_gateway.fail_deletes.add(f"netpol:{prior.name('netpol')}")
    ledger = RecoveryLedger(str(tmp_path / "reaper"))
    ledger.save(LedgerEntry(
        scope=identity.scope, run=identity.run, session="old-session",
        entry=identity.entry, namespace=prior.namespace, pvc_name=pvc,
        workspace=str(tmp_path), export_completed=True))
    with pytest.raises(BackendExecutionError):
        OrphanReaper(reaper_gateway, identity, ledger, settings).reap()
    assert (prior.namespace, pvc) in reaper_gateway.pvcs
    assert ledger.load(identity.scope) is not None


def test_a_job_delete_failure_still_deletes_secrets_but_preserves_isolation_and_storage(
        tmp_path):
    from fabriek.plugin import BackendCleanupError
    from unit15_fake_gateway import FakeJob

    settings = _settings()
    identity = _identity(tmp_path)
    volume = RunVolume(FakeClusterGateway(), settings, identity)
    cleanup_gateway = FakeClusterGateway()
    _pvc(cleanup_gateway, volume.pvc_name, identity.namespace)
    _netpol(cleanup_gateway, identity)
    secret = _secret(cleanup_gateway, identity)
    job = FakeJob(name=identity.name("step", step="dev", execution=1),
                  namespace=identity.namespace, command="true", role="step",
                  labels=identity.labels("step", step="dev", execution=1),
                  pod_name="pod-1", outcome="succeeded")
    cleanup_gateway.jobs[(identity.namespace, job.name)] = job
    cleanup_gateway.fail_deletes.add(f"job:{job.name}")
    coordinator = CleanupCoordinator(cleanup_gateway, identity, volume,
                                     settings)
    plan = coordinator.plan(job_started=True, export_completed=True,
                            abandoned=False)
    with pytest.raises(BackendCleanupError):
        coordinator.execute(plan)
    assert (identity.namespace, secret) not in cleanup_gateway.secrets
    assert (identity.namespace, identity.name("netpol")) in (
        cleanup_gateway.network_policies)
    assert (identity.namespace, volume.pvc_name) in cleanup_gateway.pvcs

    reaper_gateway = FakeClusterGateway()
    prior = ResourceIdentity(scope=identity.scope, run=identity.run,
                             session="old-session", entry=identity.entry,
                             namespace="fabriek")
    pvc = prior.name("pvc")
    _pvc(reaper_gateway, pvc, prior.namespace)
    _netpol(reaper_gateway, prior)
    reaper_secret = _secret(reaper_gateway, prior)
    reaper_job = FakeJob(name=prior.name("step", step="dev", execution=1),
                         namespace=prior.namespace, command="true",
                         role="step",
                         labels=prior.labels("step", step="dev",
                                             execution=1),
                         pod_name="pod-1", outcome="succeeded")
    reaper_gateway.jobs[(prior.namespace, reaper_job.name)] = reaper_job
    reaper_gateway.fail_deletes.add(f"job:{reaper_job.name}")
    ledger = RecoveryLedger(str(tmp_path / "reaper"))
    ledger.save(LedgerEntry(
        scope=identity.scope, run=identity.run, session="old-session",
        entry=identity.entry, namespace=prior.namespace, pvc_name=pvc,
        workspace=str(tmp_path), export_completed=True))
    with pytest.raises(BackendExecutionError):
        OrphanReaper(reaper_gateway, identity, ledger, settings).reap()
    assert (prior.namespace, reaper_secret) not in reaper_gateway.secrets
    assert (prior.namespace, prior.name("netpol")) in (
        reaper_gateway.network_policies)
    assert (prior.namespace, pvc) in reaper_gateway.pvcs
    assert ledger.load(identity.scope) is not None

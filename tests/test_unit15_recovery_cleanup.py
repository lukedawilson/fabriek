"""Recovery ledger and cleanup preservation."""

from __future__ import annotations

import pytest

from fabriek.plugin import BackendCleanupError, PluginConfig
from fabriek_kubernetes.cleanup import CleanupCoordinator
from fabriek_kubernetes.identity import ResourceIdentity
from fabriek_kubernetes.manifests import ManifestRenderer
from fabriek_kubernetes.recovery import LedgerEntry, RecoveryLedger
from fabriek_kubernetes.settings import SettingsResolver
from fabriek_kubernetes.workspace.baseline import SeedBaselineStore
from fabriek_kubernetes.workspace.volume import RunVolume
from tests.support.unit15_fake_gateway import FakeClusterGateway


def _noop_fence():
    import threading
    from fabriek_kubernetes.concurrency.maintenance import Fence
    return Fence(threading.Event(), lambda: None)

_IMAGE = "registry.example/step@sha256:" + "a" * 64


def _settings():
    return SettingsResolver().resolve(PluginConfig({
        "kubeconfig_content": "clusters: []", "namespace": "fabriek",
        "storage_class": "standard", "image": _IMAGE,
        "transfer_image": _IMAGE}))


def _identity():
    return ResourceIdentity(run="run-abc", session="sess", entry="run-abc",
                            namespace="fabriek")


def test_ledger_round_trip_and_hashed_filename(tmp_path):
    ledger = RecoveryLedger(str(tmp_path))
    entry = LedgerEntry(run="run-abc", session="sess", pvc_name="pvc",
                        export_completed=True)
    ledger.save(entry)
    loaded = ledger.load("run-abc")
    assert loaded is not None and loaded.export_completed is True
    assert "run-abc" not in ledger.path("run-abc").name
    ledger.clear("run-abc")
    assert ledger.load("run-abc") is None


def _volume(gateway, settings=None):
    return RunVolume(gateway, settings or _settings(), _identity(),
                     ManifestRenderer())


def test_cleanup_allowed_deletes_pvc(tmp_path):
    gateway = FakeClusterGateway()
    volume = _volume(gateway)
    volume.ensure(0)
    volume.mark_workspace_changed()
    volume.record_export_completed()
    coordinator = CleanupCoordinator(gateway, _identity(), volume, _settings())
    report = coordinator.execute(coordinator.plan(
        export_completed=True, abandoned=False, workspace_unique=True))
    assert "pvc" in report.deleted
    assert gateway.get_pvc(volume.pvc_name, "fabriek") is None


def test_cleanup_preserves_when_workspace_may_be_unique():
    gateway = FakeClusterGateway()
    volume = _volume(gateway)
    volume.ensure(0)
    volume.mark_workspace_changed()
    coordinator = CleanupCoordinator(gateway, _identity(), volume, _settings())
    report = coordinator.execute(coordinator.plan(
        export_completed=False, abandoned=False, workspace_unique=True))
    assert report.preserved
    assert gateway.get_pvc(volume.pvc_name, "fabriek") is not None


def test_cleanup_failure_aggregates_into_backend_cleanup_error():
    class _FailingGateway(FakeClusterGateway):
        def delete_pvc(self, name, namespace):
            raise RuntimeError("delete failed")

    gateway = _FailingGateway()
    volume = _volume(gateway)
    volume.ensure(0)
    volume.mark_workspace_changed()
    volume.record_export_completed()
    coordinator = CleanupCoordinator(gateway, _identity(), volume, _settings())
    with pytest.raises(BackendCleanupError) as exc:
        coordinator.execute(coordinator.plan(
            export_completed=True, abandoned=False, workspace_unique=True))
    assert "pvc" in str(exc.value)


def test_cleanup_deletes_secrets_and_transfer_through_gateway():
    gateway = FakeClusterGateway()
    volume = _volume(gateway)
    volume.ensure(0)
    volume.mark_workspace_changed()
    volume.record_export_completed()
    renderer = ManifestRenderer()
    identity = _identity()
    gateway.create_secret(renderer.step_secret(
        identity, _settings(), 1, {"TOKEN": "x"}))
    gateway.create_pod(renderer.transfer_pod(identity, _settings(), "export"))
    coordinator = CleanupCoordinator(gateway, identity, volume, _settings())
    coordinator.execute(coordinator.plan(
        export_completed=True, abandoned=False, workspace_unique=True))
    assert gateway.secrets == {}
    assert gateway.list_pods("fabriek", identity.selector(role="transfer")) == ()


def test_reap_preserves_without_export_or_abandonment(tmp_path):
    from fabriek_kubernetes.recovery import OrphanReaper
    gateway = FakeClusterGateway()
    volume = _volume(gateway)
    volume.ensure(0)
    volume.mark_workspace_changed()
    ledger = RecoveryLedger(str(tmp_path))
    entry = LedgerEntry(run="run-abc", session="sess", namespace="fabriek",
                        pvc_name=volume.pvc_name,
                        resources={"all": [volume.pvc_name]})
    ledger.save(entry)
    reaper = OrphanReaper(
        gateway, _identity(), ledger, _settings(),
        SeedBaselineStore(str(tmp_path)), fence=_noop_fence())
    report = reaper.reap(abandon=False, entry=entry)
    assert report.preserved
    assert gateway.get_pvc(volume.pvc_name, "fabriek") is not None
    assert ledger.load("run-abc") is not None


def test_no_job_started_allows_delete():
    gateway = FakeClusterGateway()
    volume = _volume(gateway)
    volume.ensure(0)
    coordinator = CleanupCoordinator(gateway, _identity(), volume, _settings())
    report = coordinator.execute(coordinator.plan(
        export_completed=False, abandoned=False, workspace_unique=False))
    assert "pvc" in report.deleted


def test_cleanup_retain_keeps_the_run_resource_set():
    gateway = FakeClusterGateway()
    volume = _volume(gateway)
    volume.ensure(0)
    volume.mark_workspace_changed()
    volume.record_export_completed()
    coordinator = CleanupCoordinator(gateway, _identity(), volume, _settings())
    report = coordinator.execute(coordinator.plan(
        export_completed=True, abandoned=False, workspace_unique=True,
        retain=True))
    assert report.preserved
    assert gateway.get_pvc(volume.pvc_name, "fabriek") is not None


def test_recover_adopts_a_pending_accepted_job(tmp_path):
    from fabriek_kubernetes.cluster.gateway import JobState
    from fabriek_kubernetes.recovery import OrphanReaper

    class _PendingJobGateway(FakeClusterGateway):
        def get_job(self, name, namespace):
            return JobState(name=name, namespace=namespace, active=False,
                            succeeded=0, failed=0)

    gateway = _PendingJobGateway()
    identity = _identity()
    name = identity.name("step", step="dev", execution=1)
    ledger = RecoveryLedger(str(tmp_path))
    entry = LedgerEntry(run="run-abc", session="sess", entry="run-abc",
                        namespace="fabriek",
                        active_job={"name": name, "step": "dev",
                                    "role": "step", "execution": 1})
    ledger.save(entry)
    reaper = OrphanReaper(gateway, identity, ledger, _settings(),
                          SeedBaselineStore(str(tmp_path)))
    report = reaper.recover()
    assert report.adopted == (name,)


def test_no_ledger_lists_and_preserves_run_scoped_resources(tmp_path):
    gateway = FakeClusterGateway()
    identity = _identity()
    name = identity.name("transfer", step="seed")
    gateway.create_pod({
        "metadata": {"name": name, "namespace": "fabriek",
                     "labels": dict(identity.labels("transfer",
                                                    step="seed"))}})
    from fabriek_kubernetes.recovery import OrphanReaper
    reaper = OrphanReaper(gateway, identity, RecoveryLedger(str(tmp_path)),
                          _settings(), SeedBaselineStore(str(tmp_path)))
    report = reaper.recover()
    assert name in report.preserved
    assert name in gateway.pods, "a ledger-less resource is never deleted"


def _counted_fence(limit=None):
    import threading
    from fabriek_kubernetes.concurrency.maintenance import Fence
    from fabriek_kubernetes.errors import LeaseLostError

    calls = {"n": 0}

    def check():
        calls["n"] += 1
        if limit is not None and calls["n"] > limit:
            raise LeaseLostError("lost")

    return Fence(threading.Event(), check), calls


def test_cleanup_fences_before_every_delete():
    gateway = FakeClusterGateway()
    volume = _volume(gateway)
    volume.ensure(0)
    volume.mark_workspace_changed()
    volume.record_export_completed()
    fence, calls = _counted_fence()
    coordinator = CleanupCoordinator(gateway, _identity(), volume, _settings(),
                                     fence=fence)
    coordinator.execute(coordinator.plan(
        export_completed=True, abandoned=False, workspace_unique=True))
    deletes = sum(1 for call, _ in gateway.calls
                  if call in ("delete_job", "delete_secret", "delete_pod",
                              "delete_network_policy", "delete_pvc"))
    assert calls["n"] >= deletes >= 1


def test_cleanup_fence_failure_leaves_the_remaining_resources():
    from fabriek_kubernetes.errors import LeaseLostError
    from fabriek_kubernetes.manifests import ManifestRenderer

    gateway = FakeClusterGateway()
    volume = _volume(gateway)
    volume.ensure(0)
    volume.mark_workspace_changed()
    volume.record_export_completed()
    identity = _identity()
    gateway.create_secret(ManifestRenderer().step_secret(
        identity, _settings(), 1, {"TOKEN": "x"}))
    fence, _calls = _counted_fence(limit=2)
    coordinator = CleanupCoordinator(gateway, identity, volume, _settings(),
                                     fence=fence)
    with pytest.raises(LeaseLostError):
        coordinator.execute(coordinator.plan(
            export_completed=True, abandoned=False, workspace_unique=True))
    assert gateway.secrets, "the remaining resources are preserved"
    assert gateway.get_pvc(volume.pvc_name, "fabriek") is not None


def test_reaper_reraises_a_lease_loss_instead_of_reporting_failure(tmp_path):
    from fabriek_kubernetes.errors import LeaseLostError
    from fabriek_kubernetes.recovery import LedgerEntry, OrphanReaper

    gateway = FakeClusterGateway()
    identity = _identity()
    from fabriek_kubernetes.manifests import ManifestRenderer
    gateway.create_job(ManifestRenderer().job(
        identity, _settings(), __import__(
            "fabriek_kubernetes.execution.jobs",
            fromlist=["JobSpec"]).JobSpec(role="step", command="sleep 30",
                                          step="dev")))
    ledger = RecoveryLedger(str(tmp_path))
    entry = LedgerEntry(run="run-abc", session="sess", entry="run-abc",
                        namespace="fabriek", export_completed=True,
                        resources={"all": []})
    ledger.save(entry)
    fence, _calls = _counted_fence(limit=0)
    reaper = OrphanReaper(gateway, identity, ledger, _settings(),
                          SeedBaselineStore(str(tmp_path)), fence=fence)
    with pytest.raises(LeaseLostError):
        reaper.reap(abandon=True, entry=entry)
    assert gateway.jobs, "the Job is preserved after a lost Lease"


def test_reaper_reports_non_lease_failures(tmp_path):
    from fabriek_kubernetes.recovery import LedgerEntry, OrphanReaper

    class _ListFails(FakeClusterGateway):
        def list_jobs(self, namespace, selector):
            raise RuntimeError("listing broke")

    gateway = _ListFails()
    ledger = RecoveryLedger(str(tmp_path))
    entry = LedgerEntry(run="run-abc", session="sess", entry="run-abc",
                        namespace="fabriek", export_completed=True,
                        resources={"all": ["pvc-x"]})
    ledger.save(entry)
    report = OrphanReaper(gateway, _identity(), ledger, _settings(),
                          SeedBaselineStore(str(tmp_path)),
                          fence=_noop_fence()).reap(abandon=True, entry=entry)
    assert report.failed, "a non-Lease failure returns OrphanReport.failed"


def test_ledger_adopted_defaults_false():
    entry = LedgerEntry()
    assert entry.adopted is False


def test_ledger_reads_old_json_without_adopted_as_false():
    entry = LedgerEntry.from_json('{"run": "run-1", "session": "s"}')
    assert entry.adopted is False


def test_ledger_adopted_true_round_trips():
    entry = LedgerEntry(run="run-1", adopted=True)
    restored = LedgerEntry.from_json(entry.to_json())
    assert restored.adopted is True


def _store_with_baseline(tmp_path, run="run-abc", session="sess"):
    import io
    from fabriek_kubernetes.workspace.archive import SeedArchive, SeedEntry
    from fabriek_kubernetes.workspace.baseline import (
        BaselineClaim, SeedBaselineStore)
    store = SeedBaselineStore(str(tmp_path))
    claim = BaselineClaim(
        run=run, session=session, entry=run, namespace="fabriek",
        cluster_id="cluster", settings_hash="hash", workspace="/ws",
        pvc_name="pvc", pvc_uid="uid-1")
    seed = SeedArchive(
        stream=io.BytesIO(b"x"),
        entries=(SeedEntry(path="a.py", kind="file", mode=0o644, size=1,
                           sha256="b" * 64, link_target=""),),
        sha256="a" * 64, size_bytes=1)
    store.complete(seed, claim)
    return store


def test_reaper_clears_the_baseline_after_the_ledger(tmp_path):
    from fabriek_kubernetes.recovery import OrphanReaper

    gateway = FakeClusterGateway()
    volume = _volume(gateway)
    volume.ensure(0)
    ledger = RecoveryLedger(str(tmp_path))
    entry = LedgerEntry(run="run-abc", session="sess", entry="run-abc",
                        namespace="fabriek", pvc_name=volume.pvc_name,
                        pvc_uid=volume.state.uid, export_completed=True,
                        resources={"all": [volume.pvc_name]})
    ledger.save(entry)
    store = _store_with_baseline(tmp_path)
    report = OrphanReaper(gateway, _identity(), ledger, _settings(), store,
                          fence=_noop_fence()).reap(
        abandon=False, entry=entry)
    assert report.reaped
    assert ledger.load("run-abc") is None
    assert not store.has_run("run-abc")


def test_reaper_reports_a_baseline_clear_failure_as_a_warning(tmp_path):
    from fabriek_kubernetes.recovery import OrphanReaper

    gateway = FakeClusterGateway()
    volume = _volume(gateway)
    volume.ensure(0)
    ledger = RecoveryLedger(str(tmp_path))
    entry = LedgerEntry(run="run-abc", session="sess", entry="run-abc",
                        namespace="fabriek", pvc_name=volume.pvc_name,
                        pvc_uid=volume.state.uid, export_completed=True,
                        resources={"all": [volume.pvc_name]})
    ledger.save(entry)
    store = _store_with_baseline(tmp_path)

    def _fail(run):
        raise OSError("disk full")

    store.clear = _fail
    report = OrphanReaper(gateway, _identity(), ledger, _settings(), store,
                          fence=_noop_fence()).reap(
        abandon=False, entry=entry)
    assert report.warnings
    assert ledger.load("run-abc") is None


def test_reaper_refuses_a_recreated_pvc_uid(tmp_path):
    from fabriek_kubernetes.recovery import OrphanReaper

    gateway = FakeClusterGateway()
    volume = _volume(gateway)
    volume.ensure(0)
    ledger = RecoveryLedger(str(tmp_path))
    entry = LedgerEntry(run="run-abc", session="sess", entry="run-abc",
                        namespace="fabriek", pvc_name=volume.pvc_name,
                        pvc_uid="a-different-uid", export_completed=True,
                        resources={"all": [volume.pvc_name]})
    ledger.save(entry)
    report = OrphanReaper(gateway, _identity(), ledger, _settings(),
                          SeedBaselineStore(str(tmp_path)),
                          fence=_noop_fence()).reap(
        abandon=False, entry=entry)
    assert report.failed
    assert gateway.get_pvc(volume.pvc_name, "fabriek") is not None


def test_cleanup_refuses_a_recreated_pvc_uid():
    gateway = FakeClusterGateway()
    volume = _volume(gateway)
    volume.ensure(0)
    volume.mark_workspace_changed()
    volume.record_export_completed()
    volume.pvc_uid = "a-different-uid"
    coordinator = CleanupCoordinator(gateway, _identity(), volume, _settings())
    with pytest.raises(BackendCleanupError):
        coordinator.execute(coordinator.plan(
            export_completed=True, abandoned=False, workspace_unique=True))
    assert gateway.get_pvc(volume.pvc_name, "fabriek") is not None

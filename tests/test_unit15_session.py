"""Session lifecycle through the real production entry points."""

from __future__ import annotations

import io
import tarfile

import pytest

from fabriek.plugin import (
    BackendCancelledError,
    BackendExecutionError,
    BackendOpenRequest,
    ExecutionRequest,
    PluginConfig,
    PrepareRequest,
)
from fabriek_kubernetes.provider import KubernetesBackendProvider
from tests.support.unit15_fake_gateway import FakeClusterGateway

_IMAGE = "registry.example/step@sha256:" + "a" * 64


def _tar(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for name, content in files.items():
            data = content.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


class _Factory:
    def __init__(self) -> None:
        self.current = FakeClusterGateway()

    def create(self, credentials):
        return self.current


def _config(**overrides):
    data = {
        "kubeconfig_content": "clusters: []\ncontexts: []\n",
        "namespace": "fabriek", "storage_class": "standard",
        "image": _IMAGE, "transfer_image": _IMAGE, "proxy_image": _IMAGE,
        "egress_profiles": {"work": {"targets": ["example.com"]}},
        "egress_profile": "work",
    }
    data.update(overrides)
    return PluginConfig(data)


def _policy():
    import json
    return json.dumps({
        "format": 1, "state_dir": "/state", "exclude_paths": [".git"],
        "cache_paths": [], "write_paths": ["."],
        "steps": {"dev": {"mounts": [{"path": ".", "mode": "rw"}]}},
    })


def _open(tmp_path, factory, name="run", **config):
    workspace = tmp_path / name
    (workspace / "src").mkdir(parents=True)
    (workspace / "src" / "app.py").write_text("initial\n")
    provider = KubernetesBackendProvider(client_factory=factory)
    return provider.open(BackendOpenRequest(
        run_id=name, workspace=str(workspace), state_dir=str(tmp_path),
        config=_config(**config), metadata={"workspace_policy": _policy()}))


def test_full_lifecycle_exports_and_cleans(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory)
    prepared = asyncio_run(session.prepare(PrepareRequest(
        workspace=str(tmp_path / "run"), state_dir=str(tmp_path))))
    assert prepared.root.endswith("run")
    result = asyncio_run(session.execute(ExecutionRequest(
        command="printf hello", step="dev")))
    assert result.exit_code == 0
    assert "hello" in result.stdout
    assert result.wrote_workspace is True
    factory.current.export_archive = _tar({"src/app.py": "updated\n"})
    report = asyncio_run(session.export(_ExportRequest()))
    assert report.exported is True
    assert (tmp_path / "run" / "src" / "app.py").read_text() == "updated\n"
    pvc_name = list(factory.current.pvcs)[0]
    assert factory.current.get_pvc(pvc_name, "fabriek") is not None
    asyncio_run(session.close())
    assert factory.current.get_pvc(pvc_name, "fabriek") is None


def asyncio_run(coro):
    import asyncio
    return asyncio.run(coro)


def _ExportRequest():
    from fabriek.plugin import ExportRequest
    return ExportRequest()


def test_execute_before_prepare_fails(tmp_path):
    factory = _Factory()
    workspace = tmp_path / "empty"
    workspace.mkdir()
    provider = KubernetesBackendProvider(client_factory=factory)
    session = provider.open(BackendOpenRequest(
        run_id="run", workspace=str(workspace), state_dir=str(tmp_path),
        config=_config(), metadata={}))
    with pytest.raises(BackendExecutionError):
        asyncio_run(session.execute(ExecutionRequest(command="true")))


def test_close_preserves_without_export(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory, name="preserve")
    asyncio_run(session.prepare(PrepareRequest(
        workspace=str(tmp_path / "preserve"), state_dir=str(tmp_path))))
    asyncio_run(session.execute(ExecutionRequest(command="printf hi",
                                                 step="dev")))
    pvc_names = list(factory.current.pvcs)
    asyncio_run(session.close())
    assert pvc_names and factory.current.get_pvc(pvc_names[0], "fabriek")


def test_uncertain_job_create_retains_intent_and_blocks_cleanup(tmp_path):
    from fabriek_kubernetes.recovery import RecoveryLedger

    class _CreateResponseFails(FakeClusterGateway):
        def create_job(self, manifest):
            super().create_job(manifest)
            raise BackendExecutionError("the Job create response was lost")

    factory = _Factory()
    factory.current = _CreateResponseFails()
    session = _open(tmp_path, factory, name="uncertain")
    _prepare(session, "uncertain")
    # A completed export before the Job would otherwise let close treat the
    # possibly-created Job and its PVC as safe to discard.
    asyncio_run(session.export(_ExportRequest()))
    with pytest.raises(BackendExecutionError):
        asyncio_run(session.execute(ExecutionRequest(
            command="sleep 30", step="dev", timeout=20.0)))
    job_name = next(iter(factory.current.jobs))
    entry = RecoveryLedger(str(tmp_path)).load("uncertain")
    assert entry is not None
    assert entry.export_completed is False, (
        "the Job intent must invalidate the prior export before the create")
    assert entry.active_job.get("name") == job_name, (
        "the Job intent must be durable before the create is submitted")
    pvc_name = next(iter(factory.current.pvcs))
    asyncio_run(session.close())
    assert factory.current.get_pvc(pvc_name, "fabriek") is not None, (
        "an unexported, possibly-running Job must preserve the claim")
    assert job_name in factory.current.jobs
    factory.current.delete_job(job_name, "fabriek")


def test_export_refuses_a_leftover_running_pod(tmp_path):
    from fabriek_kubernetes.cluster.gateway import ContainerStatus, PodState
    from fabriek_kubernetes.recovery import RecoveryLedger

    factory = _Factory()
    session = _open(tmp_path, factory, name="writerpod")
    _prepare(session, "writerpod")
    identity = session._resource_identity
    factory.current.pods["leftover-pod"] = PodState(
        name="leftover-pod", namespace="fabriek", phase="Running",
        container_statuses=(ContainerStatus(name="step", running=True),))
    factory.current.pod_labels["leftover-pod"] = dict(
        identity.labels("step", step="dev", execution=1))
    with pytest.raises(BackendExecutionError) as exc:
        asyncio_run(session.export(_ExportRequest()))
    assert "leftover-pod" in str(exc.value)
    assert "moving workspace" in str(exc.value)
    entry = RecoveryLedger(str(tmp_path)).load("writerpod")
    assert entry is not None and entry.export_completed is False
    _dispose(session)


def test_execution_env_values_are_redacted_from_the_log_stream(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory, name="redact")
    _prepare(session, "redact")
    secret = "s3cr3t-env-value"
    result = asyncio_run(session.execute(ExecutionRequest(
        command=f"printf '%s\\n' '{secret}'", step="dev",
        env={"TOKEN": secret})))
    assert result.exit_code == 0
    assert result.stdout.strip() == secret
    retained = session._logs.retained()
    assert retained
    assert all(secret not in event.message for event in retained), (
        "the step environment value must be registered with the log redactor")
    assert any("<redacted>" in event.message for event in retained)
    _dispose(session)


def test_provision_empty_is_noop_and_failure_raises(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory, name="prov")
    asyncio_run(session.prepare(PrepareRequest(
        workspace=str(tmp_path / "prov"), state_dir=str(tmp_path))))
    asyncio_run(session.provision("", {}))
    with pytest.raises(BackendExecutionError):
        asyncio_run(session.provision("false", {}))


def test_cancel_raises_backend_cancelled(tmp_path):
    """Cancellation that wins raises BackendCancelledError, never success.

    Reconciliation: the public conformance seam and the shared engine both
    require execute to finish, so ``run_conformance`` tolerates this raised
    cancel. A cancelled Job is never reported as a passing result.
    """
    factory = _Factory()
    session = _open(tmp_path, factory, name="cancel")
    asyncio_run(session.prepare(PrepareRequest(
        workspace=str(tmp_path / "cancel"), state_dir=str(tmp_path))))
    import asyncio

    async def run():
        task = asyncio.create_task(session.execute(ExecutionRequest(
            command="sleep 30", step="dev", timeout=20.0)))
        await asyncio.sleep(0.05)
        await session.cancel("test")
        try:
            await asyncio.wait_for(task, timeout=5.0)
        except BackendCancelledError:
            return "cancelled"
        return "returned"

    assert asyncio.run(run()) == "cancelled"


def test_session_takes_run_lease_and_publishes_reference(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory, name="lease")
    asyncio_run(session.prepare(PrepareRequest(
        workspace=str(tmp_path / "lease"), state_dir=str(tmp_path))))
    assert len(factory.current.leases) == 1
    references = [cm for cm in factory.current.config_maps.values()
                  if cm.labels.get("fabriek.io/role") == "run-reference"]
    assert references and references[0].data["state"] == "active"
    asyncio_run(session.close())
    assert factory.current.leases == {}


def _prepare(session, name):
    return asyncio_run(session.prepare(PrepareRequest(
        workspace=str(session._workspace), state_dir=str(
            session._open_request.state_dir))))


def _dispose(session):
    try:
        session._supervisor.stop()
    except Exception:
        pass
    try:
        session._lease.release()
    except Exception:
        pass
    try:
        session._guard.release()
    except Exception:
        pass


def test_provision_fence_failure_creates_no_job_and_preserves_pvc(tmp_path):
    from fabriek_kubernetes.errors import LeaseLostError
    factory = _Factory()
    session = _open(tmp_path, factory, name="provf")
    _prepare(session, "provf")
    session._lease_lost.set()
    with pytest.raises(LeaseLostError):
        asyncio_run(session.provision("echo hi", {}))
    assert factory.current.jobs == {}
    assert factory.current.pvcs, "the PVC is preserved on a lost Lease"
    _dispose(session)


def test_execute_fence_failure_at_start_creates_no_job(tmp_path):
    from fabriek_kubernetes.errors import LeaseLostError
    factory = _Factory()
    session = _open(tmp_path, factory, name="execf")
    _prepare(session, "execf")
    session._lease_lost.set()
    with pytest.raises(LeaseLostError):
        asyncio_run(session.execute(ExecutionRequest(
            command="printf hi", step="dev")))
    assert factory.current.jobs == {}
    _dispose(session)


def test_execute_fence_failure_after_job_preserves_the_active_job(tmp_path):
    import asyncio
    from fabriek_kubernetes.errors import LeaseLostError
    from fabriek_kubernetes.recovery import RecoveryLedger

    factory = _Factory()
    session = _open(tmp_path, factory, name="execafter")
    _prepare(session, "execafter")

    async def run():
        task = asyncio.create_task(session.execute(ExecutionRequest(
            command="sleep 0.4", step="dev", timeout=10.0)))
        deadline = asyncio.get_running_loop().time() + 2.0
        while not factory.current.jobs:
            if asyncio.get_running_loop().time() > deadline:
                raise AssertionError("the Job never started")
            await asyncio.sleep(0.01)
        session._lease_lost.set()
        with pytest.raises(LeaseLostError):
            await task

    asyncio.run(run())
    assert session._jobs.active_job is not None, (
        "a fence loss after the Job finishes keeps it for the reaper")
    entry = RecoveryLedger(str(tmp_path)).load("execafter")
    assert entry is not None and entry.active_job.get("name")
    _dispose(session)


def test_prepare_after_export_keeps_the_live_claim(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory, name="reexport")
    workspace = str(tmp_path / "reexport")
    asyncio_run(session.prepare(PrepareRequest(
        workspace=workspace, state_dir=str(tmp_path))))
    asyncio_run(session.execute(ExecutionRequest(
        command="printf hi", step="dev")))
    factory.current.export_archive = _tar({"src/app.py": "updated\n"})
    report = asyncio_run(session.export(_ExportRequest()))
    assert report.exported is True
    pvc_name = list(factory.current.pvcs)[0]

    again = asyncio_run(session.prepare(PrepareRequest(
        workspace=workspace, state_dir=str(tmp_path))))
    assert again.root == workspace
    assert factory.current.get_pvc(pvc_name, "fabriek") is not None, (
        "a repeated prepare must not reap the session's own exported claim")
    result = asyncio_run(session.execute(ExecutionRequest(
        command="printf again", step="dev")))
    assert result.exit_code == 0
    assert result.stdout == "again"
    _dispose(session)


def test_export_fence_failure_does_not_record_completion(tmp_path):
    from fabriek_kubernetes.errors import LeaseLostError
    from fabriek_kubernetes.recovery import RecoveryLedger

    factory = _Factory()
    session = _open(tmp_path, factory, name="exportf")
    _prepare(session, "exportf")
    asyncio_run(session.execute(ExecutionRequest(
        command="printf hi", step="dev")))
    factory.current.export_archive = _tar({"src/app.py": "changed\n"})
    session._lease_lost.set()
    with pytest.raises(LeaseLostError):
        asyncio_run(session.export(_ExportRequest()))
    entry = RecoveryLedger(str(tmp_path)).load("exportf")
    assert entry is not None and entry.export_completed is False
    _dispose(session)


def test_close_fence_failure_preserves_resources(tmp_path):
    from fabriek_kubernetes.errors import LeaseLostError
    factory = _Factory()
    session = _open(tmp_path, factory, name="closef")
    _prepare(session, "closef")
    asyncio_run(session.execute(ExecutionRequest(
        command="printf hi", step="dev")))
    pvc_name = list(factory.current.pvcs)[0]
    session._lease_lost.set()
    with pytest.raises(LeaseLostError):
        asyncio_run(session.close())
    assert factory.current.get_pvc(pvc_name, "fabriek") is not None


def test_cancel_before_create_creates_no_job(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory, name="cancelnone")
    _prepare(session, "cancelnone")
    asyncio_run(session.cancel("test"))
    assert factory.current.jobs == {}
    _dispose(session)


def test_cancel_after_create_deletes_the_active_job_once(tmp_path):
    import asyncio

    class _Counting(FakeClusterGateway):
        def __init__(self):
            super().__init__()
            self.deletes = 0

        def delete_job(self, name, namespace, *, propagation="Foreground"):
            self.deletes += 1
            return super().delete_job(name, namespace,
                                      propagation=propagation)

    factory = _Factory()
    factory.current = _Counting()
    session = _open(tmp_path, factory, name="cancelone")
    _prepare(session, "cancelone")

    async def run():
        task = asyncio.create_task(session.execute(ExecutionRequest(
            command="sleep 30", step="dev", timeout=20.0)))
        while not factory.current.jobs:
            await asyncio.sleep(0.01)
        await session.cancel("test")
        with pytest.raises(BackendCancelledError):
            await task

    asyncio.run(run())
    assert factory.current.deletes == 1
    _dispose(session)


def test_delete_active_keeps_the_handle_when_the_delete_fails():
    import asyncio
    from fabriek_kubernetes.execution.jobs import JobHandle, StepJobRunner
    from fabriek_kubernetes.execution.logs import LogStreamer
    from fabriek_kubernetes.identity import ResourceIdentity
    from fabriek_kubernetes.manifests import ManifestRenderer
    from fabriek_kubernetes.settings import SettingsResolver
    from fabriek_kubernetes.workspace.volume import RunVolume

    class _DeleteFails(FakeClusterGateway):
        def delete_job(self, name, namespace, *, propagation="Foreground"):
            raise RuntimeError("delete failed")

    settings = SettingsResolver().resolve(PluginConfig({
        "kubeconfig_content": "clusters: []", "namespace": "fabriek",
        "storage_class": "standard", "image": _IMAGE,
        "transfer_image": _IMAGE}))
    identity = ResourceIdentity(run="r", session="s", entry="r",
                                namespace="fabriek")
    gateway = _DeleteFails()
    volume = RunVolume(gateway, settings, identity, ManifestRenderer())
    finished = []
    runner = StepJobRunner(
        gateway, settings, identity, volume, LogStreamer(),
        on_finished=lambda: finished.append(True))
    runner._active = JobHandle(name="job", namespace="fabriek",
                               pod_name=None, step="dev", execution=1)
    runner._delete_active()
    assert runner.active_job is not None
    assert finished == [], "_on_finished fires only after a successful delete"


def test_wait_for_pod_checks_cancel():
    import asyncio
    from fabriek.plugin import BackendCancelledError
    from fabriek_kubernetes.execution.jobs import StepJobRunner
    from fabriek_kubernetes.execution.logs import LogStreamer
    from fabriek_kubernetes.identity import ResourceIdentity
    from fabriek_kubernetes.manifests import ManifestRenderer
    from fabriek_kubernetes.settings import SettingsResolver
    from fabriek_kubernetes.workspace.volume import RunVolume

    settings = SettingsResolver().resolve(PluginConfig({
        "kubeconfig_content": "clusters: []", "namespace": "fabriek",
        "storage_class": "standard", "image": _IMAGE,
        "transfer_image": _IMAGE}))
    identity = ResourceIdentity(run="r", session="s", entry="r",
                                namespace="fabriek")
    gateway = FakeClusterGateway()
    volume = RunVolume(gateway, settings, identity, ManifestRenderer())
    runner = StepJobRunner(gateway, settings, identity, volume, LogStreamer())
    runner._cancelled = True
    from fabriek_kubernetes.execution.jobs import JobSpec
    with pytest.raises(BackendCancelledError):
        asyncio.run(runner._wait_for_pod(JobSpec(role="step", command="true"),
                                         1e9))


def test_execute_waits_for_a_pending_step_pod_before_pumping_logs(tmp_path):
    from fabriek_kubernetes.cluster.gateway import ContainerStatus, PodState

    class _PendingFirst(FakeClusterGateway):
        def __init__(self):
            super().__init__()
            self.pending_polls = 3

        def list_pods(self, namespace, selector):
            pods = super().list_pods(namespace, selector)
            job_pods = {job.pod_name for job in self.jobs.values()}
            if self.pending_polls > 0:
                pending = tuple(
                    PodState(name=pod.name, namespace=pod.namespace,
                             phase="Pending",
                             container_statuses=(ContainerStatus(
                                 name="step", running=False),))
                    for pod in pods if pod.name in job_pods)
                if pending:
                    self.pending_polls -= 1
                    return pending
            return pods

        def read_pod_log(self, name, namespace, *, container=None,
                         follow=True, tail_lines=None):
            if self.pending_polls > 0:
                raise BackendExecutionError(
                    "container is waiting to start")
            return super().read_pod_log(
                name, namespace, container=container, follow=follow,
                tail_lines=tail_lines)

    factory = _Factory()
    factory.current = _PendingFirst()
    session = _open(tmp_path, factory, name="pending")
    _prepare(session, "pending")
    result = asyncio_run(session.execute(ExecutionRequest(
        command="sleep 0.2; printf ready", step="dev")))
    assert result.exit_code == 0
    assert result.stdout == "ready"
    _dispose(session)


def test_find_pod_propagates_a_listing_failure():
    from fabriek.plugin import BackendAuthenticationError
    from fabriek_kubernetes.execution.jobs import JobSpec, StepJobRunner
    from fabriek_kubernetes.execution.logs import LogStreamer
    from fabriek_kubernetes.identity import ResourceIdentity
    from fabriek_kubernetes.manifests import ManifestRenderer
    from fabriek_kubernetes.settings import SettingsResolver
    from fabriek_kubernetes.workspace.volume import RunVolume

    class _ListFails(FakeClusterGateway):
        def list_pods(self, namespace, selector):
            raise BackendAuthenticationError("the supplied credentials expired")

    settings = SettingsResolver().resolve(PluginConfig({
        "kubeconfig_content": "clusters: []", "namespace": "fabriek",
        "storage_class": "standard", "image": _IMAGE,
        "transfer_image": _IMAGE}))
    identity = ResourceIdentity(run="r", session="s", entry="r",
                                namespace="fabriek")
    gateway = _ListFails()
    volume = RunVolume(gateway, settings, identity, ManifestRenderer())
    runner = StepJobRunner(gateway, settings, identity, volume, LogStreamer())
    with pytest.raises(BackendAuthenticationError):
        runner._find_pod(JobSpec(role="step", command="true", step="dev",
                                 execution=1))


def test_find_pod_selects_the_current_execution():
    from fabriek_kubernetes.execution.jobs import JobSpec, StepJobRunner
    from fabriek_kubernetes.execution.logs import LogStreamer
    from fabriek_kubernetes.identity import ResourceIdentity
    from fabriek_kubernetes.manifests import ManifestRenderer
    from fabriek_kubernetes.settings import SettingsResolver
    from fabriek_kubernetes.workspace.volume import RunVolume

    settings = SettingsResolver().resolve(PluginConfig({
        "kubeconfig_content": "clusters: []", "namespace": "fabriek",
        "storage_class": "standard", "image": _IMAGE,
        "transfer_image": _IMAGE}))
    identity = ResourceIdentity(run="r", session="s", entry="r",
                                namespace="fabriek")
    gateway = FakeClusterGateway()
    for execution in (2, 1):
        labels = dict(identity.labels("step", step="dev",
                                      execution=execution))
        gateway.create_job({
            "metadata": {"name": identity.name(
                "step", step="dev", execution=execution),
                "namespace": "fabriek", "labels": labels},
            "spec": {
                "activeDeadlineSeconds": 30,
                "template": {"metadata": {"labels": labels},
                             "spec": {"containers": [
                                 {"args": ["-c", "true"]}]}},
            },
        })
    volume = RunVolume(gateway, settings, identity, ManifestRenderer())
    runner = StepJobRunner(gateway, settings, identity, volume, LogStreamer())
    pod = runner._find_pod(JobSpec(role="step", command="true", step="dev",
                                   execution=2))
    assert pod == identity.name("step", step="dev", execution=2) + "-pod"
    for name in list(gateway.jobs):
        gateway.delete_job(name, "fabriek")


def test_stale_holder_deleting_an_adopted_job_leaves_no_adoption(tmp_path):
    from fabriek_kubernetes.execution.jobs import JobHandle, StepJobRunner
    from fabriek_kubernetes.execution.logs import LogStreamer
    from fabriek_kubernetes.identity import ResourceIdentity
    from fabriek_kubernetes.manifests import ManifestRenderer
    from fabriek_kubernetes.recovery import OrphanReaper, RecoveryLedger
    from fabriek_kubernetes.settings import SettingsResolver
    from fabriek_kubernetes.workspace.volume import RunVolume

    settings = SettingsResolver().resolve(PluginConfig({
        "kubeconfig_content": "clusters: []", "namespace": "fabriek",
        "storage_class": "standard", "image": _IMAGE,
        "transfer_image": _IMAGE}))
    identity = ResourceIdentity(run="r", session="s", entry="r",
                                namespace="fabriek")
    gateway = FakeClusterGateway()
    gateway.create_job(ManifestRenderer().job(
        identity, settings, __import__(
            "fabriek_kubernetes.execution.jobs", fromlist=["JobSpec"]).JobSpec(
            role="step", command="sleep 30", step="dev")))
    job_name = next(iter(gateway.jobs))
    volume = RunVolume(gateway, settings, identity, ManifestRenderer())
    runner = StepJobRunner(gateway, settings, identity, volume,
                           LogStreamer())
    runner._active = JobHandle(name=job_name, namespace="fabriek",
                               pod_name=None, step="dev", execution=1)
    runner._delete_active()
    assert gateway.get_job(job_name, "fabriek") is None
    ledger = RecoveryLedger(str(tmp_path))
    from fabriek_kubernetes.recovery import LedgerEntry
    entry = LedgerEntry(run="r", session="s", entry="r", namespace="fabriek",
                        resources={"all": []},
                        active_job={"name": job_name, "step": "dev",
                                    "role": "step", "execution": 1})
    ledger.save(entry)
    from fabriek_kubernetes.workspace.baseline import SeedBaselineStore
    report = OrphanReaper(gateway, identity, ledger, settings,
                          SeedBaselineStore(str(tmp_path))).recover(
        entry=entry, own_claim=True)
    assert report.adopted == (), "a deleted adopted Job cannot be adopted"


def test_prepare_stores_the_seed_before_transfer(tmp_path):
    from fabriek_kubernetes.workspace.archive import SeedArchive

    factory = _Factory()
    session = _open(tmp_path, factory, name="seedsnap")
    seen = {}
    original = session._transfer.seed

    def record(plan, seed):
        seen["at_transfer"] = session._seed
        seen["seed"] = seed
        return original(plan, seed)

    session._transfer.seed = record
    _prepare(session, "seedsnap")
    assert isinstance(seen["seed"], SeedArchive)
    assert seen["at_transfer"] is seen["seed"]
    assert session._seed is seen["seed"]
    assert {entry.path for entry in session._seed.entries} >= {"src/app.py"}
    _dispose(session)


def test_export_passes_the_baseline_and_fence_to_apply(tmp_path):
    from fabriek_kubernetes.workspace.baseline import Baseline

    factory = _Factory()
    session = _open(tmp_path, factory, name="exportargs")
    _prepare(session, "exportargs")
    asyncio_run(session.execute(ExecutionRequest(
        command="printf hi", step="dev")))
    factory.current.export_archive = _tar({"src/app.py": "changed\n"})
    seen = {}
    original = session._mirror.apply

    def record(archive, plan, policy, baseline, fence):
        seen["baseline"] = baseline
        seen["fence"] = fence
        return original(archive, plan, policy, baseline, fence)

    session._mirror.apply = record
    asyncio_run(session.export(_ExportRequest()))
    assert isinstance(seen["baseline"], Baseline)
    assert seen["baseline"].header.status == "complete"
    assert seen["fence"] is session._fence
    _dispose(session)


def test_fence_failure_before_apply_writes_nothing(tmp_path):
    from fabriek_kubernetes.errors import LeaseLostError

    factory = _Factory()
    session = _open(tmp_path, factory, name="prewrite")
    _prepare(session, "prewrite")
    asyncio_run(session.execute(ExecutionRequest(
        command="printf hi", step="dev")))
    factory.current.export_archive = _tar({"src/app.py": "changed\n"})
    session._lease_lost.set()
    with pytest.raises(LeaseLostError):
        asyncio_run(session.export(_ExportRequest()))
    assert (tmp_path / "prewrite" / "src" / "app.py").read_text() == "initial\n"
    _dispose(session)


def test_fence_failure_after_apply_leaves_no_completion(tmp_path):
    from fabriek_kubernetes.errors import LeaseLostError
    from fabriek_kubernetes.recovery import RecoveryLedger

    factory = _Factory()
    session = _open(tmp_path, factory, name="postwrite")
    _prepare(session, "postwrite")
    asyncio_run(session.execute(ExecutionRequest(
        command="printf hi", step="dev")))
    factory.current.export_archive = _tar({"src/app.py": "changed\n"})
    original = session._mirror.apply

    def apply_then_lose(*args, **kwargs):
        result = original(*args, **kwargs)
        session._lease_lost.set()
        return result

    session._mirror.apply = apply_then_lose
    with pytest.raises(LeaseLostError):
        asyncio_run(session.export(_ExportRequest()))
    assert (tmp_path / "postwrite" / "src" / "app.py").read_text() == "changed\n"
    entry = RecoveryLedger(str(tmp_path)).load("postwrite")
    assert entry is not None and entry.export_completed is False
    _dispose(session)


def test_valid_empty_tar_deletes_every_seeded_file(tmp_path):
    from fabriek_kubernetes.recovery import RecoveryLedger

    factory = _Factory()
    session = _open(tmp_path, factory, name="emptyremote")
    workspace = tmp_path / "emptyremote"
    _prepare(session, "emptyremote")
    asyncio_run(session.execute(ExecutionRequest(
        command="printf hi", step="dev")))
    factory.current.export_archive = b"\x00" * 1024
    report = asyncio_run(session.export(_ExportRequest()))
    assert report.exported is True
    assert "deleted=1" in report.detail
    assert not (workspace / "src" / "app.py").exists()
    entry = RecoveryLedger(str(tmp_path)).load("emptyremote")
    assert entry is not None and entry.export_completed is True
    _dispose(session)


def test_absent_seeded_path_is_deleted(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory, name="absent")
    workspace = tmp_path / "absent"
    (workspace / "gone.txt").write_text("seed-gone")
    _prepare(session, "absent")
    asyncio_run(session.execute(ExecutionRequest(
        command="printf hi", step="dev")))
    factory.current.export_archive = _tar({"src/app.py": "changed\n"})
    report = asyncio_run(session.export(_ExportRequest()))
    assert not (workspace / "gone.txt").exists()
    assert "deleted=1" in report.detail
    _dispose(session)


def _prepare_session(session):
    return asyncio_run(session.prepare(PrepareRequest(
        workspace=str(session._workspace),
        state_dir=str(session._open_request.state_dir))))


def test_prepare_waits_for_deployment_readiness_before_proxy_ready(tmp_path):
    from fabriek_kubernetes.cluster.gateway import DeploymentStatus

    class _SlowGateway(FakeClusterGateway):
        def __init__(self):
            super().__init__()
            self.status_reads = 0

        def get_deployment_status(self, namespace, name):
            self.status_reads += 1
            if self.status_reads <= 2:
                return DeploymentStatus(1, 1, 0, 0, 1)
            return super().get_deployment_status(namespace, name)

    factory = _Factory()
    factory.current = _SlowGateway()
    session = _open(tmp_path, factory, name="ready")
    _prepare_session(session)
    assert factory.current.status_reads >= 3
    messages = [event.message for event in session._logs.retained()]
    assert "proxy_ready" in messages


def test_readiness_timeout_fails_prepare(tmp_path):
    from fabriek.plugin import BackendTimeoutError
    from fabriek_kubernetes.cluster.gateway import DeploymentStatus

    class _NeverReady(FakeClusterGateway):
        def get_deployment_status(self, namespace, name):
            return DeploymentStatus(1, 1, 0, 0, 1)

    factory = _Factory()
    factory.current = _NeverReady()
    session = _open(tmp_path, factory, name="timeout",
                    proxy_ready_timeout_seconds=0.05)
    with pytest.raises(BackendTimeoutError):
        _prepare_session(session)


def test_deny_profile_prepares_without_a_proxy(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory, name="deny", egress_profile="deny",
                    egress_profiles={}, proxy_image=None)
    _prepare_session(session)
    gateway = factory.current
    assert gateway.deployments == {}
    assert not [name for name, lease in gateway.leases.items()
                if name.startswith("fk-lock-profile-")]
    references = [cm for cm in gateway.config_maps.values()
                  if cm.labels.get("fabriek.io/role") == "run-reference"]
    assert references == []
    messages = [event.message for event in session._logs.retained()]
    assert "proxy_skipped" in messages
    assert "proxy_ready" not in messages


def test_target_profile_without_proxy_image_fails_before_resources(tmp_path):
    from fabriek.plugin import BackendConfigurationError

    factory = _Factory()
    with pytest.raises(BackendConfigurationError):
        _open(tmp_path, factory, name="noproxy", proxy_image=None)
    assert factory.current.leases == {}
    assert factory.current.config_maps == {}
    assert factory.current.deployments == {}


def test_no_egress_step_gets_no_proxy_env_but_keeps_the_run_label(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory, name="noegress")
    _prepare_session(session)
    asyncio_run(session.execute(ExecutionRequest(
        command="printf ok", step="dev")))
    manifests = list(factory.current.job_manifests.values())
    step = [m for m in manifests
            if m["metadata"]["labels"]["fabriek.io/role"] == "step"][0]
    container = step["spec"]["template"]["spec"]["containers"][0]
    assert "env" not in container
    assert step["metadata"]["labels"]["fabriek.io/profile"] == "work"


def test_declared_egress_step_gets_the_proxy_environment(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory, name="egress")
    _prepare_session(session)
    asyncio_run(session.execute(ExecutionRequest(
        command="printf ok", step="dev", egress="example.com")))
    manifests = list(factory.current.job_manifests.values())
    step = [m for m in manifests
            if m["metadata"]["labels"]["fabriek.io/role"] == "step"][0]
    env = {item["name"]: item["value"]
           for item in step["spec"]["template"]["spec"]["containers"][0][
               "env"]}
    assert env["HTTP_PROXY"].startswith("http://fk-proxy-")
    assert ".fabriek.svc:" in env["HTTP_PROXY"]


def test_provision_job_gets_proxy_env_and_the_run_profile_label(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory, name="provision")
    _prepare_session(session)
    asyncio_run(session.provision("true", {}))
    manifests = list(factory.current.job_manifests.values())
    provision = [m for m in manifests
                 if m["metadata"]["labels"]["fabriek.io/role"] ==
                 "provision"][0]
    container = provision["spec"]["template"]["spec"]["containers"][0]
    env = {item["name"]: item["value"] for item in container["env"]}
    assert "HTTP_PROXY" in env
    assert provision["metadata"]["labels"]["fabriek.io/profile"] == "work"


def test_export_without_a_ledger_refuses_explicitly(tmp_path):
    from fabriek.plugin import BackendConfigurationError
    from fabriek_kubernetes.recovery import RecoveryLedger

    factory = _Factory()
    session = _open(tmp_path, factory, name="noledger")
    _prepare(session, "noledger")
    asyncio_run(session.execute(ExecutionRequest(
        command="printf hi", step="dev")))
    RecoveryLedger(str(tmp_path)).clear("noledger")
    with pytest.raises(BackendConfigurationError) as exc:
        asyncio_run(session.export(_ExportRequest()))
    assert "no recovery ledger for run 'noledger'" in str(exc.value)
    _dispose(session)


def test_export_refuses_a_missing_baseline_for_a_non_adopted_run(tmp_path):
    from fabriek.plugin import BackendConfigurationError
    from fabriek_kubernetes.workspace.baseline import SeedBaselineStore

    factory = _Factory()
    session = _open(tmp_path, factory, name="pre100")
    _prepare(session, "pre100")
    asyncio_run(session.execute(ExecutionRequest(
        command="printf hi", step="dev")))
    # A pre-100 preserved run has a ledger but no baseline; the ledger's
    # adopted flag is false.
    SeedBaselineStore(str(tmp_path)).clear("pre100")
    with pytest.raises(BackendConfigurationError) as exc:
        asyncio_run(session.export(_ExportRequest()))
    message = str(exc.value)
    assert "no seed baseline for run 'pre100'" in message
    assert "predates baseline capture" in message
    _dispose(session)


def test_final_fence_failure_emits_export_partial(tmp_path):
    from fabriek_kubernetes.errors import LeaseLostError

    factory = _Factory()
    session = _open(tmp_path, factory, name="partial")
    _prepare(session, "partial")
    asyncio_run(session.execute(ExecutionRequest(
        command="printf hi", step="dev")))
    factory.current.export_archive = _tar({"src/app.py": "changed\n"})
    original = session._mirror.apply

    def apply_then_lose(*args, **kwargs):
        result = original(*args, **kwargs)
        session._lease_lost.set()
        return result

    session._mirror.apply = apply_then_lose
    with pytest.raises(LeaseLostError):
        asyncio_run(session.export(_ExportRequest()))
    messages = [event.message for event in session._logs.retained()]
    assert "export_partial" in messages
    assert "export_complete" not in messages
    _dispose(session)


def test_export_emits_one_note_per_preserved_path(tmp_path):
    factory = _Factory()
    session = _open(tmp_path, factory, name="notes")
    workspace = tmp_path / "notes"
    (workspace / "extra.txt").write_text("initial\n")
    _prepare(session, "notes")
    asyncio_run(session.execute(ExecutionRequest(
        command="printf hi", step="dev")))
    (workspace / "src" / "app.py").write_text("locally edited\n")
    (workspace / "extra.txt").write_text("locally edited\n")
    factory.current.export_archive = b"\x00" * 1024
    report = asyncio_run(session.export(_ExportRequest()))
    assert report.exported is False
    events = [event for event in session._logs.retained()
              if event.message == "export_note"]
    assert sorted(event.payload["path"] for event in events) == [
        "extra.txt", "src/app.py"]
    assert all(event.payload["reason"] == "modified" for event in events)
    assert all(event.payload["action"] == "preserved" for event in events)
    _dispose(session)


def test_close_refuses_a_recreated_pvc_uid(tmp_path):
    from dataclasses import replace

    from fabriek.plugin import BackendCleanupError
    from fabriek_kubernetes.recovery import RecoveryLedger

    factory = _Factory()
    session = _open(tmp_path, factory, name="recreated")
    _prepare(session, "recreated")
    asyncio_run(session.execute(ExecutionRequest(
        command="printf hi", step="dev")))
    factory.current.export_archive = _tar({"src/app.py": "changed\n"})
    asyncio_run(session.export(_ExportRequest()))
    name = next(iter(factory.current.pvcs))
    factory.current.pvcs[name] = replace(
        factory.current.pvcs[name], uid="recreated-uid")
    with pytest.raises(BackendCleanupError) as exc:
        asyncio_run(session.close())
    assert "was recreated with UID recreated-uid" in str(exc.value)
    assert factory.current.get_pvc(name, "fabriek").uid == "recreated-uid"
    assert RecoveryLedger(str(tmp_path)).load("recreated") is not None
    _dispose(session)

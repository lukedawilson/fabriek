"""Unit-15: one Job per prepared execution and terminal fact mapping."""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "support"))

from fabriek.plugin import (  # noqa: E402
    BackendCancelledError,
    BackendExecutionError,
    ExecutionRequest,
    PrepareRequest,
)
from unit15_fake_gateway import FakeClusterGateway  # noqa: E402
from unit15_helpers import open_session, policy  # noqa: E402

_STEPS = {"dev": {"mounts": [{"path": ".", "mode": "rw"}]}}


def _prepared_session(tmp_path, gateway):
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    session, _ = open_session(
        gateway, tmp_path, workspace_files={"a.txt": "x"},
        workspace_policy=policy(workspace, state, steps=_STEPS))
    asyncio.run(session.prepare(
        PrepareRequest(workspace=str(workspace), state_dir=str(state))))
    return session, workspace


def test_execute_before_prepare_fails(tmp_path):
    gateway = FakeClusterGateway()
    session, _ = open_session(gateway, tmp_path,
                              workspace_policy=policy(tmp_path / "workspace",
                                                      tmp_path / "state"))
    with pytest.raises(BackendExecutionError):
        asyncio.run(session.execute(ExecutionRequest(command="true", step="dev")))


def test_successful_execution_returns_facts_and_one_new_job(tmp_path):
    gateway = FakeClusterGateway()
    session, _ = _prepared_session(tmp_path, gateway)
    before = len(gateway.jobs)
    result = asyncio.run(session.execute(
        ExecutionRequest(command="printf conformance-ok", step="dev")))
    assert result.exit_code == 0
    assert "conformance-ok" in result.stdout
    assert result.backend_name == "kubernetes"
    assert result.wrote_workspace is True
    assert len(gateway.jobs) == before + 1


def test_nonzero_exit_is_a_result_not_an_exception(tmp_path):
    gateway = FakeClusterGateway()
    session, _ = _prepared_session(tmp_path, gateway)
    result = asyncio.run(session.execute(
        ExecutionRequest(command="false", step="dev")))
    assert result.succeeded() is False
    assert result.exit_code != 0


def test_deadline_returns_a_timeout_result(tmp_path):
    gateway = FakeClusterGateway()
    session, _ = _prepared_session(tmp_path, gateway)
    result = asyncio.run(session.execute(
        ExecutionRequest(command="sleep 30", step="dev", timeout=1)))
    assert result.timed_out is True
    assert result.exit_code is None
    assert result.succeeded() is False
    step_jobs = [job for job in gateway.jobs.values() if job.role == "step"]
    assert step_jobs, "the timed-out execution must still have a Job"
    assert all(job.deleted for job in step_jobs), (
        "a timed-out Job must be deleted before another workspace operation")


def test_cancellation_raises_and_never_reports_success(tmp_path):
    gateway = FakeClusterGateway()
    session, _ = _prepared_session(tmp_path, gateway)

    async def scenario():
        task = asyncio.create_task(session.execute(
            ExecutionRequest(command="sleep 30", step="dev", timeout=25)))
        await asyncio.sleep(0.1)
        await session.cancel("test")
        await asyncio.wait_for(task, timeout=5)

    with pytest.raises(BackendCancelledError):
        asyncio.run(scenario())
    assert session.status == "prepared"


def test_no_declaration_step_reports_no_workspace_write(tmp_path):
    gateway = FakeClusterGateway()
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    session, _ = open_session(
        gateway, tmp_path, workspace_files={"a.txt": "x"},
        workspace_policy=policy(workspace, state, steps={}))
    asyncio.run(session.prepare(
        PrepareRequest(workspace=str(workspace), state_dir=str(state))))
    result = asyncio.run(session.execute(
        ExecutionRequest(command="printf conformance-ok", step="dev")))
    assert result.wrote_workspace is False


def test_a_broken_log_stream_fails_the_session_loudly(tmp_path):
    gateway = FakeClusterGateway()
    session, _ = _prepared_session(tmp_path, gateway)

    def broken_log(*args, **kwargs):
        raise RuntimeError("the log stream broke")
        yield ""  # pragma: no cover - makes this a generator

    gateway.read_pod_log = broken_log
    with pytest.raises(BackendExecutionError):
        asyncio.run(session.execute(
            ExecutionRequest(command="printf conformance-ok", step="dev")))


def test_only_the_created_jobs_pod_is_used_when_two_jobs_share_a_role(tmp_path):
    from fabriek_kubernetes.cluster.gateway import PodState
    from unit15_fake_gateway import FakeJob

    gateway = FakeClusterGateway()
    session, _ = _prepared_session(tmp_path, gateway)
    stale = FakeJob(name="stale-step", namespace="fabriek", command="true",
                    role="step", labels={"fabriek.io/role": "step"},
                    pod_name="stale-pod", outcome="succeeded",
                    log_lines=["stale-output"])
    gateway.jobs[("fabriek", "stale-step")] = stale
    gateway.pods[("fabriek", "stale-pod")] = PodState(
        name="stale-pod", namespace="fabriek", phase="Running", ready=True)
    result = asyncio.run(session.execute(
        ExecutionRequest(command="printf conformance-ok", step="dev")))
    assert "conformance-ok" in result.stdout
    assert "stale-output" not in result.stdout


def test_a_pending_pod_is_waited_for_until_ready(tmp_path):
    from fabriek_kubernetes.cluster.gateway import PodState

    class _LateReady(FakeClusterGateway):
        def __init__(self):
            super().__init__()
            self.calls = 0

        def list_pods(self, namespace, selector, *, timeout=None):
            self.calls += 1
            pods = super().list_pods(namespace, selector, timeout=timeout)
            if self.calls < 3 and pods:
                pod = pods[0]
                return (PodState(name=pod.name, namespace=pod.namespace,
                                 phase="Pending", ready=False),)
            return pods

        def get_job(self, name, namespace):
            from fabriek_kubernetes.cluster.gateway import JobState
            if self.calls < 3:
                return JobState(name=name, namespace=namespace, active=True)
            return super().get_job(name, namespace)

    gateway = _LateReady()
    session, _ = _prepared_session(tmp_path, gateway)
    result = asyncio.run(session.execute(
        ExecutionRequest(command="printf conformance-ok", step="dev")))
    assert result.exit_code == 0
    assert gateway.calls >= 3


def test_a_terminal_job_without_a_pod_fails_loudly(tmp_path):
    from fabriek_kubernetes.cluster.gateway import JobState

    class _NoPod(FakeClusterGateway):
        def get_job(self, name, namespace):
            return JobState(name=name, namespace=namespace, succeeded=1,
                            conditions=(("Complete", ""),))

        def list_pods(self, namespace, selector, *, timeout=None):
            return ()

    gateway = _NoPod()
    session, _ = _prepared_session(tmp_path, gateway)
    with pytest.raises(BackendExecutionError) as excinfo:
        asyncio.run(session.execute(
            ExecutionRequest(command="true", step="dev")))
    assert "logs are unavailable" in str(excinfo.value)


def test_an_idle_log_stream_raises_a_typed_stream_error(tmp_path):
    from fabriek_kubernetes.errors import BackendStreamError
    from unit15_helpers import backend_config, open_session

    gateway = FakeClusterGateway()
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    session, _ = open_session(
        gateway, tmp_path,
        config=backend_config(tmp_path, timeouts={"log_idle_seconds": 0.05}),
        workspace_files={"a.txt": "x"},
        workspace_policy=policy(workspace, state, steps=_STEPS))
    asyncio.run(session.prepare(
        PrepareRequest(workspace=str(workspace), state_dir=str(state))))

    def idle_log(name, namespace, **kwargs):
        yield "one line"
        import time as _time
        _time.sleep(1.0)

    gateway.read_pod_log = idle_log
    with pytest.raises(BackendStreamError):
        asyncio.run(session.execute(
            ExecutionRequest(command="true", step="dev", timeout=5)))


def test_a_log_eof_before_terminal_raises_a_typed_stream_error(tmp_path):
    from fabriek_kubernetes.errors import BackendStreamError
    from unit15_helpers import backend_config, open_session

    gateway = FakeClusterGateway()
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    session, _ = open_session(
        gateway, tmp_path,
        config=backend_config(
            tmp_path, timeouts={"log_eof_grace_seconds": 0.05}),
        workspace_files={"a.txt": "x"},
        workspace_policy=policy(workspace, state, steps=_STEPS))
    asyncio.run(session.prepare(
        PrepareRequest(workspace=str(workspace), state_dir=str(state))))

    def empty_log(name, namespace, **kwargs):
        return iter(())

    gateway.read_pod_log = empty_log
    with pytest.raises(BackendStreamError):
        asyncio.run(session.execute(
            ExecutionRequest(command="sleep 30", step="dev", timeout=0.2)))


def test_collected_stdout_is_redacted(tmp_path):
    gateway = FakeClusterGateway()
    session, _ = _prepared_session(tmp_path, gateway)

    def secret_log(name, namespace, **kwargs):
        yield "token super-secret"

    gateway.read_pod_log = secret_log
    result = asyncio.run(session.execute(ExecutionRequest(
        command="true", step="dev", env={"STEP_TOKEN": "super-secret"})))
    assert "super-secret" not in result.stdout
    assert "<redacted>" in result.stdout


def test_the_ledger_is_dirty_before_the_job_is_created(tmp_path):
    from fabriek_kubernetes.recovery import RecoveryLedger
    from unit15_helpers import open_session

    gateway = FakeClusterGateway()
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    session, _ = open_session(
        gateway, tmp_path, workspace_files={"a.txt": "x"},
        workspace_policy=policy(workspace, state, steps=_STEPS))
    asyncio.run(session.prepare(
        PrepareRequest(workspace=str(workspace), state_dir=str(state))))
    seen = {}
    original = gateway.create_job

    def capture(manifest):
        entry = RecoveryLedger(str(state)).load(session.identity.scope)
        seen["entry"] = entry
        original(manifest)

    gateway.create_job = capture
    asyncio.run(session.execute(
        ExecutionRequest(command="printf conformance-ok", step="dev")))
    assert seen["entry"] is not None
    assert seen["entry"].export_completed is False


def test_cancel_reserves_and_deletes_the_job_before_pod_resolution(tmp_path):
    gateway = FakeClusterGateway()
    session, _ = _prepared_session(tmp_path, gateway)

    async def scenario():
        task = asyncio.create_task(session.execute(
            ExecutionRequest(command="sleep 30", step="dev", timeout=25)))
        await asyncio.sleep(0.05)
        await session.cancel("test")
        await asyncio.wait_for(task, timeout=5)

    with pytest.raises(BackendCancelledError):
        asyncio.run(scenario())
    step_jobs = [job for job in gateway.jobs.values() if job.role == "step"]
    assert step_jobs and all(job.deleted for job in step_jobs)


def test_adopted_job_cancels_while_its_pod_is_unresolved(tmp_path):
    from fabriek_kubernetes.cluster.gateway import PvcState
    from fabriek_kubernetes.identity import ResourceIdentity
    from fabriek_kubernetes.manifests import JobSpec, ManifestRenderer
    from fabriek_kubernetes.recovery import LedgerEntry, RecoveryLedger
    from fabriek_kubernetes.settings import SettingsResolver
    from fabriek_kubernetes.workspace.policy import MountDeclaration
    from unit15_helpers import backend_config

    gateway = FakeClusterGateway()
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    session, _ = open_session(
        gateway, tmp_path, workspace_files={"a.txt": "x"},
        workspace_policy=policy(workspace, state, steps=_STEPS))
    settings = SettingsResolver().resolve(backend_config(tmp_path))
    current = session.identity
    prior = ResourceIdentity(
        scope=current.scope, run=current.run, session="prior-session",
        entry=current.entry, namespace=current.namespace)
    prior_pvc = prior.name("pvc")
    gateway.pvcs[(prior.namespace, prior_pvc)] = PvcState(
        name=prior_pvc, namespace=prior.namespace, requested_size="1Gi",
        bound_size="1Gi", phase="Bound", storage_class="standard")
    spec = JobSpec(command="sleep 30", step="dev", execution=1, role="step",
                   mounts=(MountDeclaration(path=".", mode="rw"),),
                   step_label="dev")
    gateway.create_job(ManifestRenderer().job(prior, settings, spec, prior_pvc))
    (pod_namespace, pod_name), = list(gateway.pods)
    gateway.drop_pod(pod_name, pod_namespace)
    RecoveryLedger(str(state)).save(LedgerEntry(
        scope=current.scope, run=current.run, session="prior-session",
        entry=current.entry, namespace=current.namespace, pvc_name=prior_pvc,
        workspace=str(workspace), export_completed=False, abandoned=False))
    asyncio.run(session.prepare(
        PrepareRequest(workspace=str(workspace), state_dir=str(state))))

    async def scenario():
        task = asyncio.create_task(session.execute(
            ExecutionRequest(command="sleep 30", step="dev", timeout=25)))
        await asyncio.sleep(0.1)
        await session.cancel("test")
        with pytest.raises(BackendCancelledError):
            await asyncio.wait_for(task, timeout=5)

    asyncio.run(scenario())
    step_jobs = [job for job in gateway.jobs.values() if job.role == "step"]
    assert len(step_jobs) == 1, "adoption must not create a second Job"
    assert step_jobs[0].deleted, "cancel must delete the adopted Job"


def test_delete_job_waits_for_its_pods_to_disappear(tmp_path):
    gateway = FakeClusterGateway()
    session, _ = _prepared_session(tmp_path, gateway)
    asyncio.run(session.execute(
        ExecutionRequest(command="printf conformance-ok", step="dev")))
    job = [item for item in gateway.jobs.values() if item.role == "step"][0]
    gateway.delete_job(job.name, "fabriek")
    assert gateway.get_pod(job.pod_name, "fabriek") is None


def test_close_during_execute_cancels_waits_and_preserves(tmp_path):
    gateway = FakeClusterGateway()
    session, _ = _prepared_session(tmp_path, gateway)

    async def scenario():
        task = asyncio.create_task(session.execute(
            ExecutionRequest(command="sleep 30", step="dev", timeout=25)))
        await asyncio.sleep(0.05)
        await session.close()
        try:
            await asyncio.wait_for(task, timeout=5)
        except BackendCancelledError:
            pass

    asyncio.run(scenario())
    assert gateway.pvcs, "a possibly unique workspace must be preserved"
    assert session.status == "closed"


def test_a_resumed_scope_with_mismatched_settings_is_refused(tmp_path):
    from fabriek_kubernetes.recovery import LedgerEntry, RecoveryLedger
    from unit15_helpers import open_session

    gateway = FakeClusterGateway()
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    session, _ = open_session(
        gateway, tmp_path, workspace_files={"a.txt": "x"},
        workspace_policy=policy(workspace, state, steps=_STEPS))
    identity = session.identity
    RecoveryLedger(str(state)).save(LedgerEntry(
        scope=identity.scope, run=identity.run, session="old",
        entry=identity.entry, namespace=identity.namespace,
        pvc_name=identity.name("pvc"), workspace=str(workspace),
        export_completed=True, transfer_image="other@sha256:" + "d" * 64))
    with pytest.raises(BackendExecutionError):
        asyncio.run(session.prepare(
            PrepareRequest(workspace=str(workspace), state_dir=str(state))))


class _ChunkedSecretGateway(FakeClusterGateway):
    def create_job(self, manifest):
        super().create_job(manifest)
        namespace = manifest["metadata"]["namespace"]
        name = manifest["metadata"]["name"]
        self.jobs[(namespace, name)].log_lines = ["split-", "secret-value"]


def test_log_chunks_cannot_split_a_secret_across_redaction(tmp_path):
    gateway = _ChunkedSecretGateway()
    session, _ = _prepared_session(tmp_path, gateway)
    result = asyncio.run(session.execute(ExecutionRequest(
        command="printf conformance-ok", step="dev",
        env={"TOKEN": "split-secret-value"})))
    assert "split-" not in result.stdout
    assert "secret-value" not in result.stdout


def test_a_log_pump_failure_stops_the_job_without_waiting_for_the_deadline(
        tmp_path):
    gateway = FakeClusterGateway()
    session, _ = _prepared_session(tmp_path, gateway)

    def broken_log(*_args, **_kwargs):
        yield "first line"
        raise RuntimeError("stream broke")

    gateway.read_pod_log = broken_log
    started = time.monotonic()
    with pytest.raises(BackendExecutionError):
        asyncio.run(session.execute(
            ExecutionRequest(command="sleep 30", step="dev", timeout=1)))
    assert time.monotonic() - started < 0.5, (
        "a broken mandatory log stream must not wait for the Job deadline")
    step_jobs = [job for job in gateway.jobs.values() if job.role == "step"]
    assert step_jobs and all(job.deleted for job in step_jobs), (
        "a broken log stream must stop the Job")


def test_adopted_job_with_a_missing_secret_fails_before_logs(tmp_path):
    from fabriek_kubernetes.cluster.gateway import PvcState
    from fabriek_kubernetes.identity import ResourceIdentity
    from fabriek_kubernetes.manifests import JobSpec, ManifestRenderer
    from fabriek_kubernetes.recovery import LedgerEntry, RecoveryLedger
    from fabriek_kubernetes.settings import SettingsResolver
    from fabriek_kubernetes.workspace.policy import MountDeclaration
    from unit15_helpers import backend_config

    gateway = FakeClusterGateway()
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    session, _ = open_session(
        gateway, tmp_path, workspace_files={"a.txt": "x"},
        workspace_policy=policy(workspace, state, steps=_STEPS))
    settings = SettingsResolver().resolve(backend_config(tmp_path))
    current = session.identity
    prior = ResourceIdentity(
        scope=current.scope, run=current.run, session="prior-session",
        entry=current.entry, namespace=current.namespace)
    prior_pvc = prior.name("pvc")
    gateway.pvcs[(prior.namespace, prior_pvc)] = PvcState(
        name=prior_pvc, namespace=prior.namespace, requested_size="1Gi",
        bound_size="1Gi", phase="Bound", storage_class="standard")
    spec = JobSpec(command="sleep 30", step="dev", execution=1, role="step",
                   mounts=(MountDeclaration(path=".", mode="rw"),),
                   step_label="dev")
    gateway.create_job(ManifestRenderer().job(prior, settings, spec, prior_pvc))
    RecoveryLedger(str(state)).save(LedgerEntry(
        scope=current.scope, run=current.run, session="prior-session",
        entry=current.entry, namespace=current.namespace, pvc_name=prior_pvc,
        workspace=str(workspace), export_completed=False, abandoned=False,
        execution_secret="missing-secret"))
    asyncio.run(session.prepare(
        PrepareRequest(workspace=str(workspace), state_dir=str(state))))

    started = time.monotonic()
    with pytest.raises(BackendExecutionError):
        asyncio.run(session.execute(
            ExecutionRequest(command="printf conformance-ok", step="dev",
                             timeout=1)))
    assert time.monotonic() - started < 0.5, (
        "a missing adopted Secret must fail before the log pump starts")

"""Unit-15: session lifecycle through the production provider."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "support"))

from fabriek.plugin import (  # noqa: E402
    BackendOpenRequest,
    ExecutionRequest,
    ExportRequest,
    PluginConfig,
    PrepareRequest,
)
from fabriek_kubernetes.provider import KubernetesBackendProvider  # noqa: E402
from unit15_fake_gateway import FakeClusterGateway, fake_client_factory  # noqa: E402
from unit15_helpers import backend_config, open_session, policy  # noqa: E402

_STEPS = {"dev": {"mounts": [{"path": ".", "mode": "rw"}]}}


def _session(tmp_path, gateway, workspace_policy, *, files=None):
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    session, _ = open_session(
        gateway, tmp_path, workspace_files=files or {"a.txt": "x"},
        workspace_policy=workspace_policy(workspace, state))
    return session, workspace, state


def _prepare(session, workspace, state):
    return asyncio.run(session.prepare(
        PrepareRequest(workspace=str(workspace), state_dir=str(state))))


def test_prepare_is_idempotent_and_creates_one_claim(tmp_path):
    gateway = FakeClusterGateway()
    session, workspace, state = _session(
        tmp_path, gateway, lambda w, s: policy(w, s, steps=_STEPS))
    first = _prepare(session, workspace, state)
    second = _prepare(session, workspace, state)
    assert first == second
    assert first.root == str(workspace)
    assert len(gateway.pvcs) == 1


def test_export_before_prepare_reports_nothing_exported(tmp_path):
    gateway = FakeClusterGateway()
    session, _workspace, _state = _session(tmp_path, gateway,
                                          lambda w, s: policy(w, s))
    report = asyncio.run(session.export(ExportRequest()))
    assert report.exported is False


def test_close_preserves_after_an_unexported_job(tmp_path):
    gateway = FakeClusterGateway()
    session, workspace, state = _session(
        tmp_path, gateway, lambda w, s: policy(w, s, steps=_STEPS))
    _prepare(session, workspace, state)
    asyncio.run(session.execute(
        ExecutionRequest(command="printf conformance-ok", step="dev")))
    asyncio.run(session.close())
    assert gateway.pvcs, "a possibly unique workspace must be preserved"
    job_name = next(iter(gateway.jobs))
    assert gateway.jobs[job_name].deleted is False


def test_close_deletes_after_export_following_the_last_job(tmp_path):
    gateway = FakeClusterGateway()
    session, workspace, state = _session(
        tmp_path, gateway, lambda w, s: policy(w, s, steps=_STEPS))
    _prepare(session, workspace, state)
    asyncio.run(session.execute(
        ExecutionRequest(command="printf conformance-ok", step="dev")))
    asyncio.run(session.export(ExportRequest()))
    asyncio.run(session.close())
    assert gateway.pvcs == {}


def test_a_later_job_resets_the_export_permission(tmp_path):
    gateway = FakeClusterGateway()
    session, workspace, state = _session(
        tmp_path, gateway, lambda w, s: policy(w, s, steps=_STEPS))
    _prepare(session, workspace, state)
    asyncio.run(session.execute(
        ExecutionRequest(command="printf conformance-ok", step="dev")))
    asyncio.run(session.export(ExportRequest()))
    asyncio.run(session.execute(
        ExecutionRequest(command="printf conformance-ok", step="dev")))
    asyncio.run(session.close())
    assert gateway.pvcs, "an export before a later job must not authorize deletion"


def test_close_is_idempotent(tmp_path):
    gateway = FakeClusterGateway()
    session, workspace, state = _session(
        tmp_path, gateway, lambda w, s: policy(w, s, steps=_STEPS))
    _prepare(session, workspace, state)
    asyncio.run(session.close())
    before = len(gateway.deleted)
    asyncio.run(session.close())
    assert len(gateway.deleted) == before


def test_each_open_creates_an_independent_identity(tmp_path):
    gateway = FakeClusterGateway()
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    state = tmp_path / "state"
    state.mkdir()
    request = BackendOpenRequest(
        run_id="run-1", workspace=str(workspace), state_dir=str(state),
        config=PluginConfig(backend_config(tmp_path)))
    provider = KubernetesBackendProvider(
        client_factory=fake_client_factory(gateway))
    first = provider.open(request)
    second = provider.open(request)
    assert first.identity.session != second.identity.session
    assert first.identity.scope == second.identity.scope


def test_prepare_refuses_a_preserved_workspace(tmp_path):
    from fabriek.plugin import BackendExecutionError
    from fabriek_kubernetes.recovery import LedgerEntry, RecoveryLedger
    from fabriek_kubernetes.cluster.gateway import PvcState

    gateway = FakeClusterGateway()
    session, workspace, state = _session(
        tmp_path, gateway, lambda w, s: policy(w, s, steps=_STEPS))
    identity = session.identity
    prior_pvc = identity.name("pvc") + "-prior"
    gateway.pvcs[(identity.namespace, prior_pvc)] = PvcState(
        name=prior_pvc, namespace=identity.namespace, requested_size="1Gi",
        bound_size="1Gi", phase="Bound", storage_class="standard")
    RecoveryLedger(str(state)).save(LedgerEntry(
        scope=identity.scope, run=identity.run, session="prior-session",
        entry=identity.entry, namespace=identity.namespace,
        pvc_name=prior_pvc, workspace=str(workspace),
        export_completed=False, abandoned=False))
    with pytest.raises(BackendExecutionError):
        asyncio.run(session.prepare(
            PrepareRequest(workspace=str(workspace), state_dir=str(state))))
    assert (identity.namespace, prior_pvc) in gateway.pvcs


def test_prepare_stops_when_reap_preserves_a_young_dead_workspace(tmp_path):
    from fabriek.plugin import BackendExecutionError
    from fabriek_kubernetes.recovery import LedgerEntry, RecoveryLedger
    from fabriek_kubernetes.cluster.gateway import PvcState

    import time

    gateway = FakeClusterGateway()
    session, workspace, state = _session(
        tmp_path, gateway, lambda w, s: policy(w, s, steps=_STEPS))
    identity = session.identity
    prior_pvc = identity.name("pvc") + "-prior"
    gateway.pvcs[(identity.namespace, prior_pvc)] = PvcState(
        name=prior_pvc, namespace=identity.namespace, requested_size="1Gi",
        bound_size="1Gi", phase="Bound", storage_class="standard")
    RecoveryLedger(str(state)).save(LedgerEntry(
        scope=identity.scope, run=identity.run, session="prior-session",
        entry=identity.entry, namespace=identity.namespace,
        pvc_name=prior_pvc, workspace=str(workspace),
        export_completed=True, abandoned=False,
        owner_pid=999999999, updated_at=str(time.time())))
    with pytest.raises(BackendExecutionError, match="preserves workspace"):
        asyncio.run(session.prepare(
            PrepareRequest(workspace=str(workspace), state_dir=str(state))))
    assert (identity.namespace, prior_pvc) in gateway.pvcs


def test_provision_runs_one_setup_job(tmp_path):
    gateway = FakeClusterGateway()
    session, workspace, state = _session(
        tmp_path, gateway, lambda w, s: policy(w, s, steps=_STEPS))
    _prepare(session, workspace, state)
    asyncio.run(session.provision("printf conformance-ok", {}))
    roles = [job.role for job in gateway.jobs.values()]
    assert "provision" in roles


def test_two_provisions_use_unique_job_names(tmp_path):
    gateway = FakeClusterGateway()
    session, workspace, state = _session(
        tmp_path, gateway, lambda w, s: policy(w, s, steps=_STEPS))
    _prepare(session, workspace, state)
    asyncio.run(session.provision("printf one", {}))
    asyncio.run(session.provision("printf two", {}))
    jobs = [job for job in gateway.jobs.values() if job.role == "provision"]
    assert len(jobs) == 2
    assert len({job.name for job in jobs}) == 2


def test_failed_provision_raises(tmp_path):
    from fabriek.plugin import BackendExecutionError

    gateway = FakeClusterGateway()
    session, workspace, state = _session(
        tmp_path, gateway, lambda w, s: policy(w, s, steps=_STEPS))
    _prepare(session, workspace, state)
    with pytest.raises(BackendExecutionError):
        asyncio.run(session.provision("false", {}))


def test_job_start_persists_the_export_reset_to_the_ledger(tmp_path):
    from fabriek.plugin import ExportRequest
    from fabriek_kubernetes.identity import ResourceIdentity
    from fabriek_kubernetes.recovery import OrphanReaper, RecoveryLedger
    from fabriek_kubernetes.settings import SettingsResolver
    from unit15_helpers import backend_config

    gateway = FakeClusterGateway()
    session, workspace, state = _session(
        tmp_path, gateway, lambda w, s: policy(w, s, steps=_STEPS))
    _prepare(session, workspace, state)
    asyncio.run(session.execute(
        ExecutionRequest(command="printf conformance-ok", step="dev")))
    asyncio.run(session.export(ExportRequest()))
    ledger = RecoveryLedger(str(state))
    scope = session.identity.scope
    assert ledger.load(scope).export_completed is True

    asyncio.run(session.execute(
        ExecutionRequest(command="printf conformance-ok", step="dev")))

    entry = ledger.load(scope)
    assert entry is not None and entry.export_completed is False
    settings = SettingsResolver().resolve(backend_config(tmp_path))
    fresh = ResourceIdentity(
        scope=entry.scope, run=entry.run, session="fresh-session",
        entry=entry.entry, namespace=entry.namespace)
    report = OrphanReaper(gateway, fresh, ledger, settings).reap()
    assert report.reaped == ()
    assert report.preserved


def test_prepare_adopts_a_matching_active_job_instead_of_refusing(tmp_path):
    from fabriek_kubernetes.identity import ResourceIdentity
    from fabriek_kubernetes.manifests import JobSpec, ManifestRenderer
    from fabriek_kubernetes.recovery import LedgerEntry, RecoveryLedger
    from fabriek_kubernetes.settings import SettingsResolver
    from fabriek_kubernetes.workspace.policy import MountDeclaration
    from unit15_helpers import backend_config

    gateway = FakeClusterGateway()
    session, workspace, state = _session(
        tmp_path, gateway, lambda w, s: policy(w, s, steps=_STEPS))
    settings = SettingsResolver().resolve(backend_config(tmp_path))
    current = session.identity
    prior = ResourceIdentity(
        scope=current.scope, run=current.run, session="prior-session",
        entry=current.entry, namespace=current.namespace)
    from fabriek_kubernetes.cluster.gateway import PvcState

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
        workspace=str(workspace), export_completed=False, abandoned=False))

    prepared = _prepare(session, workspace, state)
    assert prepared.root == str(workspace)
    assert set(gateway.pvcs) == {(prior.namespace, prior_pvc)}, "adopt, do not create"
    assert session.identity.session == "prior-session"

    before = len(gateway.jobs)
    result = asyncio.run(session.execute(
        ExecutionRequest(command="sleep 30", step="dev", timeout=1)))
    assert result.timed_out is True
    assert len(gateway.jobs) == before, "adoption must not create a second Job"


def test_execute_accepts_matching_egress_and_rejects_a_mismatch(tmp_path):
    from fabriek.plugin import BackendConfigurationError
    from unit15_helpers import PROXY_IMAGE, backend_config, open_session

    gateway = FakeClusterGateway()
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    config = backend_config(
        tmp_path, egress_profile="internet",
        egress_profiles={"internet": ["example.com:443"]},
        proxy_image=PROXY_IMAGE)
    session, _ = open_session(
        gateway, tmp_path, config=config, workspace_files={"a.txt": "x"},
        workspace_policy=policy(workspace, state, steps=_STEPS))
    _prepare(session, workspace, state)
    result = asyncio.run(session.execute(ExecutionRequest(
        command="printf conformance-ok", step="dev",
        egress="example.com:443")))
    assert result.exit_code == 0
    with pytest.raises(BackendConfigurationError):
        asyncio.run(session.execute(ExecutionRequest(
            command="true", step="dev", egress="evil.example:443")))


def test_close_deletes_the_execution_secret(tmp_path):
    gateway = FakeClusterGateway()
    session, workspace, state = _session(
        tmp_path, gateway, lambda w, s: policy(w, s, steps=_STEPS))
    _prepare(session, workspace, state)
    asyncio.run(session.execute(ExecutionRequest(
        command="printf conformance-ok", step="dev",
        env={"STEP_TOKEN": "super-secret"})))
    assert gateway.secrets, "a per-execution Secret must be created"
    from fabriek.plugin import ExportRequest
    asyncio.run(session.export(ExportRequest()))
    asyncio.run(session.close())
    assert gateway.secrets == {}, "the Secret must be deleted with its Job"


def test_prepare_fails_loudly_on_an_unsupported_file_mode(tmp_path):
    from fabriek.plugin import BackendConfigurationError

    gateway = FakeClusterGateway()
    session, workspace, state = _session(
        tmp_path, gateway, lambda w, s: policy(w, s, steps=_STEPS))
    os.chmod(workspace / "a.txt", 0o400)
    with pytest.raises(BackendConfigurationError):
        _prepare(session, workspace, state)


def test_prepare_fails_when_the_namespace_is_not_restricted(tmp_path):
    from fabriek.plugin import BackendConfigurationError

    gateway = FakeClusterGateway()
    gateway.namespace_labels = {}
    session, workspace, state = _session(
        tmp_path, gateway, lambda w, s: policy(w, s, steps=_STEPS))
    with pytest.raises(BackendConfigurationError):
        _prepare(session, workspace, state)


def test_prepare_fails_when_a_required_permission_is_denied(tmp_path):
    from fabriek.plugin import BackendConfigurationError
    from fabriek_kubernetes.cluster.gateway import PermissionResult

    class _Denied(FakeClusterGateway):
        def check_permissions(self, checks):
            return tuple(PermissionResult(check=check, allowed=False,
                                          reason="denied") for check in checks)

    session, workspace, state = _session(
        tmp_path, _Denied(), lambda w, s: policy(w, s, steps=_STEPS))
    with pytest.raises(BackendConfigurationError):
        _prepare(session, workspace, state)


def test_no_declaration_step_has_no_working_directory(tmp_path):
    gateway = FakeClusterGateway()
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    session, _ = open_session(
        gateway, tmp_path, workspace_files={"a.txt": "x"},
        workspace_policy=policy(workspace, state, steps={}))
    _prepare(session, workspace, state)
    captured = {}
    original = gateway.create_job

    def capture(manifest):
        captured["manifest"] = manifest
        original(manifest)

    gateway.create_job = capture
    asyncio.run(session.execute(ExecutionRequest(
        command="printf conformance-ok", step="dev", cwd=str(workspace))))
    container = captured["manifest"]["spec"]["template"]["spec"]["containers"][0]
    assert "workingDir" not in container
    assert "volumeMounts" not in container


def test_a_declared_mount_clears_the_working_directory_through_it(tmp_path):
    gateway = FakeClusterGateway()
    session, workspace, state = _session(
        tmp_path, gateway, lambda w, s: policy(w, s, steps=_STEPS))
    _prepare(session, workspace, state)
    captured = {}
    original = gateway.create_job

    def capture(manifest):
        captured["manifest"] = manifest
        original(manifest)

    gateway.create_job = capture
    asyncio.run(session.execute(ExecutionRequest(
        command="printf conformance-ok", step="dev", cwd=str(workspace))))
    container = captured["manifest"]["spec"]["template"]["spec"]["containers"][0]
    assert container["workingDir"] == session._settings.workspace_mount_path
    assert container["volumeMounts"]


def test_cancel_raises_cleanup_error_when_the_job_delete_fails(tmp_path):
    from fabriek.plugin import BackendCleanupError
    from fabriek_kubernetes.execution.jobs import JobHandle

    class _FailDelete(FakeClusterGateway):
        def delete_job(self, name, namespace, *, propagation="Foreground",
                       timeout=None):
            raise RuntimeError("delete denied")

    gateway = _FailDelete()
    session, workspace, state = _session(
        tmp_path, gateway, lambda w, s: policy(w, s, steps=_STEPS))
    _prepare(session, workspace, state)
    session._jobs._active = JobHandle(
        name="job", namespace="fabriek", pod_name=None, step="dev")
    session._volume.job_started = True
    with pytest.raises(BackendCleanupError):
        asyncio.run(session.cancel("test"))
    asyncio.run(session.close())
    assert gateway.pvcs, "a started Job with no export must preserve the PVC"


def test_cancel_delete_failure_without_a_started_job_still_deletes_the_pvc(tmp_path):
    from fabriek.plugin import BackendCleanupError
    from fabriek_kubernetes.execution.jobs import JobHandle

    class _FailDelete(FakeClusterGateway):
        def delete_job(self, name, namespace, *, propagation="Foreground",
                       timeout=None):
            raise RuntimeError("delete denied")

    gateway = _FailDelete()
    session, workspace, state = _session(
        tmp_path, gateway, lambda w, s: policy(w, s, steps=_STEPS))
    _prepare(session, workspace, state)
    session._jobs._active = JobHandle(
        name="job", namespace="fabriek", pod_name=None, step="dev")
    with pytest.raises(BackendCleanupError):
        asyncio.run(session.cancel("test"))
    asyncio.run(session.close())
    assert gateway.pvcs == {}, "no started Job means the workspace is disposable"


def test_close_deletes_the_pvc_when_no_job_started(tmp_path):
    gateway = FakeClusterGateway()
    session, workspace, state = _session(
        tmp_path, gateway, lambda w, s: policy(w, s, steps=_STEPS))
    _prepare(session, workspace, state)
    asyncio.run(session.close())
    assert gateway.pvcs == {}


def test_custom_labels_are_applied_to_run_resources(tmp_path):
    from unit15_helpers import backend_config

    gateway = FakeClusterGateway()
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    session, _ = open_session(
        gateway, tmp_path, config=backend_config(tmp_path, labels={"team": "platform"}),
        workspace_files={"a.txt": "x"},
        workspace_policy=policy(workspace, state, steps=_STEPS))
    _prepare(session, workspace, state)
    labels = gateway.network_policies[
        ("fabriek", session.identity.name("netpol"))]
    assert labels["team"] == "platform"


def test_workspace_retention_preserve_keeps_resources_after_export(tmp_path):
    from unit15_helpers import backend_config

    gateway = FakeClusterGateway()
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    session, _ = open_session(
        gateway, tmp_path,
        config=backend_config(tmp_path, workspace_retention="preserve"),
        workspace_files={"a.txt": "x"},
        workspace_policy=policy(workspace, state, steps=_STEPS))
    _prepare(session, workspace, state)
    asyncio.run(session.execute(
        ExecutionRequest(command="printf conformance-ok", step="dev")))
    asyncio.run(session.export(ExportRequest()))
    asyncio.run(session.close())
    assert gateway.pvcs, "preserve retention must keep the run resource set"


def test_a_corrupt_ledger_fails_prepare_loudly(tmp_path):
    from fabriek.plugin import BackendExecutionError

    gateway = FakeClusterGateway()
    session, workspace, state = _session(
        tmp_path, gateway, lambda w, s: policy(w, s, steps=_STEPS))
    root = state / "fabriek-kubernetes" / "ledger"
    root.mkdir(parents=True)
    corrupt = root / f"{session.identity.scope}.json"
    corrupt.write_text("{not valid json", "utf-8")
    with pytest.raises(BackendExecutionError):
        _prepare(session, workspace, state)
    assert corrupt.is_file(), "a loud failure must preserve the ledger"


def test_preflight_derives_the_full_permission_matrix(tmp_path):
    from fabriek_kubernetes.security import permission_matrix

    class _Capture(FakeClusterGateway):
        def __init__(self):
            super().__init__()
            self.checks = ()

        def check_permissions(self, checks):
            self.checks = tuple(checks)
            return super().check_permissions(checks)

    gateway = _Capture()
    session, workspace, state = _session(
        tmp_path, gateway, lambda w, s: policy(w, s, steps=_STEPS))
    _prepare(session, workspace, state)
    assert gateway.checks == permission_matrix()


def test_export_requires_a_complete_archive_and_preserves(tmp_path):
    from fabriek.plugin import BackendExecutionError
    from fabriek_kubernetes.recovery import RecoveryLedger
    from fabriek_kubernetes.workspace.transfer import ExportArchive

    gateway = FakeClusterGateway()
    session, workspace, state = _session(
        tmp_path, gateway, lambda w, s: policy(w, s, steps=_STEPS))
    _prepare(session, workspace, state)
    asyncio.run(session.execute(
        ExecutionRequest(command="printf conformance-ok", step="dev")))

    def incomplete(policy):
        import io
        return ExportArchive(stream=io.BytesIO(b""), entries=(),
                             size_bytes=0, complete=False)

    session._transfer.export = incomplete
    with pytest.raises(BackendExecutionError):
        asyncio.run(session.export(ExportRequest()))
    asyncio.run(session.close())
    assert gateway.pvcs, "an incomplete export must preserve the PVC"
    entry = RecoveryLedger(str(state)).load(session.identity.scope)
    assert entry is not None and entry.export_completed is False


def test_a_failed_proxy_readiness_preserves_the_pvc(tmp_path):
    from fabriek.plugin import BackendExecutionError
    from unit15_helpers import PROXY_IMAGE, backend_config, open_session

    gateway = FakeClusterGateway()
    gateway.deployment_ready = lambda name, namespace: False
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    config = backend_config(
        tmp_path, egress_profile="internet",
        egress_profiles={"internet": ["example.com:443"]},
        proxy_image=PROXY_IMAGE,
        timeouts={"proxy_ready_seconds": 0.05})
    session, _ = open_session(
        gateway, tmp_path, config=config, workspace_files={"a.txt": "x"},
        workspace_policy=policy(workspace, state, steps=_STEPS))
    with pytest.raises(BackendExecutionError):
        _prepare(session, workspace, state)
    assert gateway.pvcs, "a failed prepare must preserve the PVC"


def test_a_typed_stream_error_survives_the_session(tmp_path):
    from fabriek_kubernetes.errors import BackendStreamError

    gateway = FakeClusterGateway()
    session, workspace, state = _session(
        tmp_path, gateway, lambda w, s: policy(w, s, steps=_STEPS))
    _prepare(session, workspace, state)

    def broken_log(name, namespace, **kwargs):
        raise RuntimeError("stream broke")
        yield ""

    gateway.read_pod_log = broken_log
    with pytest.raises(BackendStreamError):
        asyncio.run(session.execute(
            ExecutionRequest(command="printf conformance-ok", step="dev")))


def test_an_adopted_job_restores_redactions_from_the_recorded_secret(tmp_path):
    from fabriek_kubernetes.cluster.gateway import PvcState
    from fabriek_kubernetes.identity import ResourceIdentity
    from fabriek_kubernetes.manifests import JobSpec, ManifestRenderer
    from fabriek_kubernetes.recovery import LedgerEntry, RecoveryLedger
    from fabriek_kubernetes.settings import SettingsResolver
    from fabriek_kubernetes.workspace.policy import MountDeclaration
    from unit15_fake_gateway import FakeJob
    from unit15_helpers import backend_config

    gateway = FakeClusterGateway()
    session, workspace, state = _session(
        tmp_path, gateway, lambda w, s: policy(w, s, steps=_STEPS))
    settings = SettingsResolver().resolve(backend_config(tmp_path))
    current = session.identity
    prior = ResourceIdentity(
        scope=current.scope, run=current.run, session="prior-session",
        entry=current.entry, namespace=current.namespace)
    prior_pvc = prior.name("pvc")
    gateway.pvcs[(prior.namespace, prior_pvc)] = PvcState(
        name=prior_pvc, namespace=prior.namespace, requested_size="1Gi",
        bound_size="1Gi", phase="Bound", storage_class="standard")
    secret = prior.name("secret", execution=1)
    gateway.create_secret({"metadata": {
        "name": secret, "namespace": prior.namespace,
        "labels": prior.labels("secret", execution=1)},
        "stringData": {"STEP_TOKEN": "super-secret"}})
    spec = JobSpec(command="sleep 30", step="dev", execution=1, role="step",
                   mounts=(MountDeclaration(path=".", mode="rw"),),
                   step_label="dev", env_secret=secret)
    gateway.create_job(ManifestRenderer().job(prior, settings, spec, prior_pvc))
    job = gateway.jobs[(prior.namespace, prior.name(
        "step", step="dev", execution=1))]
    job.log_lines = ["token super-secret"]
    RecoveryLedger(str(state)).save(LedgerEntry(
        scope=current.scope, run=current.run, session="prior-session",
        entry=current.entry, namespace=current.namespace, pvc_name=prior_pvc,
        workspace=str(workspace), export_completed=False, abandoned=False,
        execution_secret=secret))

    _prepare(session, workspace, state)
    result = asyncio.run(session.execute(
        ExecutionRequest(command="sleep 30", step="dev", timeout=1)))
    assert "super-secret" not in result.stdout
    assert "<redacted>" in result.stdout


def test_execute_and_provision_jobs_carry_the_proxy_env(tmp_path):
    from unit15_helpers import PROXY_IMAGE, backend_config, open_session

    gateway = FakeClusterGateway()
    workspace = tmp_path / "workspace"
    state = tmp_path / "state"
    config = backend_config(
        tmp_path, egress_profile="internet",
        egress_profiles={"internet": ["example.com:443"]},
        proxy_image=PROXY_IMAGE)
    session, _ = open_session(
        gateway, tmp_path, config=config, workspace_files={"a.txt": "x"},
        workspace_policy=policy(workspace, state, steps=_STEPS))
    _prepare(session, workspace, state)
    captured = []
    original = gateway.create_job

    def capture(manifest):
        captured.append(manifest)
        original(manifest)

    gateway.create_job = capture
    asyncio.run(session.execute(
        ExecutionRequest(command="printf conformance-ok", step="dev")))
    asyncio.run(session.provision("printf conformance-ok", {}))
    step_container = captured[0]["spec"]["template"]["spec"]["containers"][0]
    provision_container = captured[1]["spec"]["template"]["spec"]["containers"][0]
    for container in (step_container, provision_container):
        values = {item["name"]: item["value"] for item in container["env"]}
        assert values["HTTP_PROXY"].startswith("http://fk-proxy-")
        assert values["NO_PROXY"] == "127.0.0.1,localhost,.svc,.cluster.local"


def test_cancel_returning_while_execute_is_in_flight_cannot_succeed(tmp_path):
    from fabriek.plugin import BackendCancelledError
    from fabriek_kubernetes.execution.jobs import JobOutcome

    gateway = FakeClusterGateway()
    session, workspace, state = _session(
        tmp_path, gateway, lambda w, s: policy(w, s, steps=_STEPS))
    _prepare(session, workspace, state)

    from fabriek_kubernetes.manifests import JobSpec

    class _StepJobRunner:
        async def run(self, spec):
            assert isinstance(spec, JobSpec)
            session._cancelled = True
            return JobOutcome(
                exit_code=0, stdout="", stderr="", duration_seconds=0.0,
                timed_out=False, wrote_workspace=False, job_name="job",
                pod_name=None, cancelled=False)

    session._jobs = _StepJobRunner()
    with pytest.raises(BackendCancelledError):
        asyncio.run(session.execute(
            ExecutionRequest(command="printf conformance-ok", step="dev")))

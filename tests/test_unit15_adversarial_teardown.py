"""Unit-15 adversarial: teardown ordering and failure boundaries."""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import pytest
from hypothesis import HealthCheck, example, given, settings

sys.path.insert(0, str(Path(__file__).resolve().parent / "support"))

from fabriek.plugin import (  # noqa: E402
    BackendCleanupError,
    BackendExecutionError,
    BackendOpenRequest,
)
from fabriek_kubernetes.cleanup import CleanupCoordinator  # noqa: E402
from fabriek_kubernetes.cluster.gateway import PvcState  # noqa: E402
from fabriek_kubernetes.egress.profiles import EgressProfileCatalog  # noqa: E402
from fabriek_kubernetes.egress.proxy import EgressProxyInstaller  # noqa: E402
from fabriek_kubernetes.identity import ResourceIdentity  # noqa: E402
from fabriek_kubernetes.recovery import (  # noqa: E402
    LedgerEntry,
    OrphanReaper,
    RecoveryLedger,
)
from fabriek_kubernetes.settings import KubernetesSettings, Timeouts  # noqa: E402
from fabriek_kubernetes.workspace.volume import RunVolume  # noqa: E402
from unit15_adversarial import (  # noqa: E402
    EXAMPLES,
    ProxyCase,
    TeardownCase,
    proxy_cases,
    teardown_cases,
)
from unit15_fake_gateway import FakeClusterGateway, FakeJob  # noqa: E402

_NAMESPACE = "fabriek"
_SETTINGS = settings(
    max_examples=EXAMPLES, deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture])


def _settings(cleanup=0.05):
    return KubernetesSettings(
        namespace=_NAMESPACE, service_account="runner",
        image="step@sha256:" + "a" * 64,
        transfer_image="t@sha256:" + "b" * 64, storage_class="standard",
        proxy_image="p@sha256:" + "c" * 64,
        egress_profiles={"internet": ["example.com:443"]},
        timeouts=Timeouts(cleanup_seconds=cleanup, api_seconds=0.05))


def _identity(tmp_path):
    request = BackendOpenRequest(run_id="run-1", workspace=str(tmp_path),
                                 state_dir=str(tmp_path))
    return ResourceIdentity.create(request, _settings())


def _pvc(gateway, name):
    gateway.pvcs[(_NAMESPACE, name)] = PvcState(
        name=name, namespace=_NAMESPACE, requested_size="1Gi",
        bound_size="1Gi", phase="Bound", storage_class="standard")


_DECOY_DIMENSIONS = ("managed-by", "scope", "run", "session")


def _decoys(gateway, identity):
    """Secrets that match every identity selector dimension but one.

    Each decoy carries the full identity label set with a single selector
    dimension altered, so dropping any one label from the production cleanup
    selector would select and delete it. The role dimension is not a decoy:
    ``list_by_role`` enforces ``fabriek.io/role=secret`` independently of the
    selector string, so a role-decoy would never be listed. A global snapshot
    of all decoys proves that only identity-matching resources go.
    """
    base = identity.labels("secret", execution=1)
    names = []
    for dimension in _DECOY_DIMENSIONS:
        labels = dict(base)
        if dimension == "managed-by":
            labels["app.kubernetes.io/managed-by"] = "other"
        else:
            labels[f"fabriek.io/{dimension}"] = "other"
        name = identity.name("secret", execution=1) + "-d-" + dimension
        gateway.create_secret({"metadata": {
            "name": name, "namespace": _NAMESPACE, "labels": labels}})
        names.append(name)
    return tuple(names)


def _install(gateway, identity, *, has_pod, pod_terminates, failure,
             pod_wait):
    job = FakeJob(name=identity.name("step", step="dev", execution=1),
                  namespace=_NAMESPACE, command="true", role="step",
                  labels=identity.labels("step", step="dev", execution=1),
                  pod_name="pod-1", outcome="succeeded")
    gateway.jobs[(_NAMESPACE, job.name)] = job
    secret = identity.name("secret", execution=1)
    gateway.create_secret({"metadata": {
        "name": secret, "namespace": _NAMESPACE,
        "labels": identity.labels("secret", execution=1)}})
    netpol = identity.name("netpol")
    gateway.apply_network_policy({"metadata": {
        "name": netpol, "namespace": _NAMESPACE,
        "labels": identity.labels("network-policy")}})
    decoys = _decoys(gateway, identity)
    if has_pod:
        gateway.create_pod({"metadata": {
            "name": "pod-stuck", "namespace": _NAMESPACE,
            "labels": identity.labels("step", step="dev", execution=1)}})
    if failure == "job":
        gateway.fail_deletes.add(f"job:{job.name}")
    elif failure == "secret":
        gateway.fail_deletes.add(f"secret:{secret}")
    elif failure == "netpol":
        gateway.fail_deletes.add(f"netpol:{netpol}")
    if failure == "pod":
        original = gateway.delete_pod

        def fail_pod(name, namespace, *, timeout=None):
            gateway.drop_pod("pod-stuck", namespace)
            raise RuntimeError("pod delete denied")

        gateway.delete_pod = fail_pod
    elif pod_wait:
        def hold_pod(name, namespace, *, timeout=None):
            gateway.delete_timeouts[f"pod:{name}"] = timeout

        gateway.delete_pod = hold_pod
    return job.name, secret, netpol, decoys


def _assert_cleanup(case: TeardownCase, tmp_path):
    if case.failure == "pod" and not case.has_pod:
        case = replace(case, failure="none")
    gateway = FakeClusterGateway()
    settings = _settings(cleanup=0.5)
    identity = _identity(tmp_path)
    volume = RunVolume(gateway, settings, identity)
    pod_stuck = case.has_pod and (
        case.failure == "pod_wait"
        or (not case.pod_terminates and case.failure != "pod"))
    job, secret, netpol, decoys = _install(
        gateway, identity, has_pod=case.has_pod,
        pod_terminates=case.pod_terminates, failure=case.failure,
        pod_wait=pod_stuck)
    _pvc(gateway, volume.pvc_name)
    plan = CleanupCoordinator(gateway, identity, volume, settings).plan(
        job_started=True, export_completed=case.export_completed,
        abandoned=case.abandoned)
    if plan.preserve:
        return
    coordinator = CleanupCoordinator(gateway, identity, volume, settings)
    if pod_stuck or case.failure in {"job", "pod", "secret", "netpol"}:
        with pytest.raises(BackendCleanupError):
            coordinator.execute(plan)
    else:
        coordinator.execute(plan)
    if pod_stuck:
        assert (_NAMESPACE, secret) in gateway.secrets
        assert (_NAMESPACE, netpol) in gateway.network_policies
        assert (_NAMESPACE, volume.pvc_name) in gateway.pvcs
    elif case.failure in {"job", "pod"}:
        assert (_NAMESPACE, secret) not in gateway.secrets
        assert (_NAMESPACE, netpol) in gateway.network_policies
        assert (_NAMESPACE, volume.pvc_name) in gateway.pvcs
    elif case.failure == "secret":
        assert (_NAMESPACE, secret) in gateway.secrets
        assert (_NAMESPACE, netpol) in gateway.network_policies
        assert (_NAMESPACE, volume.pvc_name) in gateway.pvcs
    elif case.failure == "netpol":
        assert (_NAMESPACE, netpol) in gateway.network_policies
        assert (_NAMESPACE, volume.pvc_name) in gateway.pvcs
    else:
        assert (_NAMESPACE, netpol) not in gateway.network_policies
        assert (_NAMESPACE, volume.pvc_name) not in gateway.pvcs
        assert (_NAMESPACE, secret) not in gateway.secrets
        assert gateway.jobs[(_NAMESPACE, job)].deleted is True
    assert all((_NAMESPACE, name) in gateway.secrets
               for name in decoys)


def _assert_reaper(case: TeardownCase, tmp_path):
    if case.failure == "pod" and not case.has_pod:
        case = replace(case, failure="none")
    gateway = FakeClusterGateway()
    settings = _settings(cleanup=0.5)
    current = _identity(tmp_path / "current")
    prior = ResourceIdentity(
        scope=current.scope, run=current.run,
        session=current.session if case.same_session else "old-session",
        entry=current.entry, namespace=_NAMESPACE)
    volume = RunVolume(gateway, settings, prior)
    pod_stuck = case.has_pod and (
        case.failure == "pod_wait"
        or (not case.pod_terminates and case.failure != "pod"))
    job, secret, netpol, decoys = _install(
        gateway, prior, has_pod=case.has_pod,
        pod_terminates=case.pod_terminates, failure=case.failure,
        pod_wait=pod_stuck)
    _pvc(gateway, volume.pvc_name)
    ledger = RecoveryLedger(str(tmp_path / "state"))
    ledger.save(LedgerEntry(
        scope=current.scope, run=current.run, session=prior.session,
        entry=current.entry, namespace=_NAMESPACE, pvc_name=volume.pvc_name,
        workspace=str(tmp_path), export_completed=True))
    reaper = OrphanReaper(gateway, current, ledger, settings)
    if case.same_session:
        reaper.reap()
        assert gateway.jobs[(_NAMESPACE, job)].deleted is False
        assert (_NAMESPACE, secret) in gateway.secrets
        assert (_NAMESPACE, netpol) in gateway.network_policies
        assert (_NAMESPACE, volume.pvc_name) in gateway.pvcs
        assert ledger.load(current.scope) is not None
        assert all((_NAMESPACE, name) in gateway.secrets for name in decoys)
        return
    if pod_stuck or case.failure in {"job", "pod", "secret", "netpol"}:
        with pytest.raises(BackendExecutionError):
            reaper.reap()
    else:
        reaper.reap()
    if pod_stuck:
        assert (_NAMESPACE, secret) in gateway.secrets
        assert (_NAMESPACE, netpol) in gateway.network_policies
        assert (_NAMESPACE, volume.pvc_name) in gateway.pvcs
    elif case.failure in {"job", "pod"}:
        assert (_NAMESPACE, secret) not in gateway.secrets
        assert (_NAMESPACE, netpol) in gateway.network_policies
        assert (_NAMESPACE, volume.pvc_name) in gateway.pvcs
    elif case.failure == "secret":
        assert (_NAMESPACE, secret) in gateway.secrets
        assert (_NAMESPACE, netpol) in gateway.network_policies
        assert (_NAMESPACE, volume.pvc_name) in gateway.pvcs
    elif case.failure == "netpol":
        assert (_NAMESPACE, netpol) in gateway.network_policies
        assert (_NAMESPACE, volume.pvc_name) in gateway.pvcs
    else:
        assert (_NAMESPACE, netpol) not in gateway.network_policies
        assert (_NAMESPACE, volume.pvc_name) not in gateway.pvcs
        assert gateway.jobs[(_NAMESPACE, job)].deleted is True
    assert all((_NAMESPACE, name) in gateway.secrets
               for name in decoys)
    if case.failure == "none" and not pod_stuck:
        assert ledger.load(current.scope) is None


@given(case=teardown_cases)
@example(case=TeardownCase(True, False, "none", True, False))
@example(case=TeardownCase(False, True, "job", True, False))
@example(case=TeardownCase(False, True, "netpol", True, False))
@example(case=TeardownCase(True, True, "none", True, False, True))
@_SETTINGS
def test_cleanup_and_reaping_split_teardown_failure_boundaries(case, tmp_path):
    _assert_cleanup(case, tmp_path)
    _assert_reaper(case, tmp_path)


@given(case=proxy_cases)
@example(case=ProxyCase("stale", "service"))
@example(case=ProxyCase("stale", "configmap"))
@example(case=ProxyCase("missing"))
@example(case=ProxyCase("mixed"))
@_SETTINGS
def test_proxy_prune_deletes_network_policy_last(case, tmp_path):
    settings = _settings()
    gateway = FakeClusterGateway()
    profile = EgressProfileCatalog.from_settings(settings).get("internet")
    handle = EgressProxyInstaller(gateway, settings).ensure(profile)
    namespace = settings.namespace
    labels = gateway.config_maps[handle.config_map]["metadata"]["labels"]
    if case.label_mode == "missing":
        labels.pop("fabriek.io/profile")
    elif case.label_mode == "mixed":
        labels["fabriek.io/profile"] = "other-profile"
    if case.label_mode in {"missing", "mixed"}:
        with pytest.raises(BackendCleanupError):
            EgressProxyInstaller(gateway, settings).prune(set())
        assert handle.deployment in gateway.deployments
        assert handle.service in gateway.services
        assert handle.config_map in gateway.config_maps
        assert (namespace, handle.network_policy) in gateway.network_policies
        return
    if case.label_mode == "active":
        removed = EgressProxyInstaller(gateway, settings).prune(
            {profile.label_value})
        assert removed == ()
        assert handle.deployment in gateway.deployments
        assert (namespace, handle.network_policy) in gateway.network_policies
        return
    if case.failure == "pod_stuck":
        gateway.create_pod({"metadata": {
            "name": handle.deployment + "-pod", "namespace": namespace,
            "labels": {"fabriek.io/role": "egress-proxy",
                       "fabriek.io/profile": profile.label_value}}})
    elif case.failure != "none":
        gateway.fail_deletes.add(f"{case.failure}:{handle.deployment}")
    if case.failure == "none":
        removed = EgressProxyInstaller(gateway, settings).prune(set())
        assert removed == (handle.deployment,)
        assert handle.deployment not in gateway.deployments
        assert handle.service not in gateway.services
        assert handle.config_map not in gateway.config_maps
        assert (namespace, handle.network_policy) not in gateway.network_policies
        return
    with pytest.raises(BackendCleanupError):
        EgressProxyInstaller(gateway, settings).prune(set())
    assert (namespace, handle.network_policy) in gateway.network_policies
    if case.failure in {"deployment", "service", "pod_stuck"}:
        assert handle.service in gateway.services
    if case.failure in {"deployment", "service", "configmap", "pod_stuck"}:
        assert handle.config_map in gateway.config_maps


def test_successful_teardown_removes_only_identity_resources(tmp_path):
    gateway = FakeClusterGateway()
    settings = _settings(cleanup=0.5)
    identity = _identity(tmp_path)
    volume = RunVolume(gateway, settings, identity)
    job, secret, netpol, decoys = _install(
        gateway, identity, has_pod=True, pod_terminates=True,
        failure="none", pod_wait=False)
    _pvc(gateway, volume.pvc_name)
    coordinator = CleanupCoordinator(gateway, identity, volume, settings)
    coordinator.execute(coordinator.plan(
        job_started=True, export_completed=True, abandoned=False))
    assert gateway.jobs[(_NAMESPACE, job)].deleted is True
    assert (_NAMESPACE, secret) not in gateway.secrets
    assert (_NAMESPACE, netpol) not in gateway.network_policies
    assert (_NAMESPACE, volume.pvc_name) not in gateway.pvcs
    assert all((_NAMESPACE, name) in gateway.secrets
               for name in decoys)


def test_fake_gateway_default_removal_is_immediate():
    gateway = FakeClusterGateway()
    gateway.create_pod({"metadata": {
        "name": "pod-1", "namespace": _NAMESPACE,
        "labels": {"fabriek.io/role": "transfer"}}})
    gateway.delete_pod("pod-1", _NAMESPACE)
    assert "pod:pod-1" in gateway.deleted
    assert gateway.get_pod("pod-1", _NAMESPACE) is None

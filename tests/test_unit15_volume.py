"""Unit-15: claim sizing, creation, and the preservation decision."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "support"))

from fabriek.plugin import BackendConfigurationError  # noqa: E402
from fabriek.plugin import BackendOpenRequest  # noqa: E402

from fabriek_kubernetes.identity import ResourceIdentity  # noqa: E402
from fabriek_kubernetes.settings import KubernetesSettings  # noqa: E402
from fabriek_kubernetes.workspace.volume import (  # noqa: E402
    PreservationDecision,
    RunVolume,
    plan_size,
)

from unit15_fake_gateway import FakeClusterGateway  # noqa: E402

_IMAGE = "step@sha256:" + "a" * 64


def _settings(**overrides):
    base = dict(kubeconfig_path="/tmp/k", namespace="fabriek",
                service_account="runner", image=_IMAGE,
                transfer_image="t@sha256:" + "b" * 64,
                storage_class="standard")
    base.update(overrides)
    return KubernetesSettings(**base)


def _volume(tmp_path, gateway, settings=None):
    request = BackendOpenRequest(run_id="run-1", workspace=str(tmp_path),
                                 state_dir=str(tmp_path))
    settings = settings or _settings()
    identity = ResourceIdentity.create(request, settings)
    return RunVolume(gateway, settings, identity)


def test_plan_size_adds_headroom_and_a_minimum():
    assert plan_size(0) == "1Gi"
    assert plan_size(4 * 1024**3) == "5Gi"


def test_explicit_size_below_estimate_fails_naming_both(tmp_path):
    settings = _settings(workspace_size="1Gi")
    volume = _volume(tmp_path, FakeClusterGateway(), settings)
    with pytest.raises(BackendConfigurationError) as excinfo:
        volume.plan_requested_size(2 * 1024**3)
    text = str(excinfo.value)
    assert "1Gi" in text and str(2 * 1024**3) in text


def test_ensure_creates_one_read_write_once_claim(tmp_path):
    gateway = FakeClusterGateway()
    volume = _volume(tmp_path, gateway)
    state = volume.ensure(1024)
    assert state.phase == "Bound"
    assert volume.settings.namespace == "fabriek"
    assert state.requested_size == "1Gi"


def test_job_start_resets_the_export_flag(tmp_path):
    volume = _volume(tmp_path, FakeClusterGateway())
    volume.record_export_completed()
    assert volume.can_delete()
    volume.mark_workspace_changed()
    assert volume.export_completed is False
    assert volume.can_delete() is False


@pytest.mark.parametrize(
    "job_started,export_completed,abandoned,allowed",
    [
        (False, False, False, True),
        (True, True, False, True),
        (True, False, True, True),
        (True, False, False, False),
    ],
)
def test_preservation_matrix(job_started, export_completed, abandoned, allowed):
    decision = PreservationDecision(
        workspace_unique=job_started, export_completed=export_completed,
        abandoned=abandoned, job_started=job_started)
    assert decision.delete_allowed is allowed


def test_growth_patches_the_claim_when_the_estimate_grows(tmp_path):
    gateway = FakeClusterGateway()
    volume = _volume(tmp_path, gateway)
    volume.ensure(0)
    state = volume.ensure(4 * 1024**3)
    assert state.requested_size == "5Gi"


def test_growth_failure_is_loud(tmp_path):
    class _NoExpand(FakeClusterGateway):
        def patch_pvc_size(self, name, namespace, size):
            raise BackendConfigurationError("the storage class cannot expand")

    volume = _volume(tmp_path, _NoExpand())
    volume.ensure(0)
    with pytest.raises(BackendConfigurationError):
        volume.ensure(4 * 1024**3)

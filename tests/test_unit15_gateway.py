"""Real gateway typed states: PVC uid/labels/annotations and Lease annotations."""

from __future__ import annotations

import types

import pytest

from fabriek.plugin import BackendExecutionError
from fabriek_kubernetes.cluster.gateway import RealClusterGateway
from tests.support.unit15_stub_client import (
    State,
    build,
    lease_object,
    pvc_object,
)


def _gateway(state):
    return RealClusterGateway(
        build(state),
        configuration=types.SimpleNamespace(host="https://x", ssl_ca_cert=None))


def test_pvc_state_carries_uid_labels_and_annotations():
    state = State()
    state.pvcs["pvc"] = pvc_object(
        uid="uid-42", labels={"fabriek.io/run": "r"},
        annotations={"fabriek.io/prepared": "1"})
    pvc = _gateway(state).get_pvc("pvc", "fabriek")
    assert pvc.uid == "uid-42"
    assert pvc.labels["fabriek.io/run"] == "r"
    assert pvc.annotations["fabriek.io/prepared"] == "1"


def test_list_pvcs_uses_the_selector():
    state = State()
    state.pvcs["a"] = pvc_object(name="a")
    state.pvcs["b"] = pvc_object(name="b")
    pvcs = _gateway(state).list_pvcs("fabriek", "fabriek.io/run=r")
    assert {pvc.name for pvc in pvcs} == {"a", "b"}
    assert ("list_pvcs", "fabriek.io/run=r") in state.calls


def test_patch_pvc_metadata_sets_annotation_without_size_change():
    state = State()
    state.pvcs["pvc"] = pvc_object(annotations={})
    pvc = _gateway(state).patch_pvc_metadata(
        "pvc", "fabriek", {"fabriek.io/quarantine": "run-1"})
    assert pvc.annotations["fabriek.io/quarantine"] == "run-1"
    body = state.patch_bodies[-1][1]
    assert "spec" not in body
    assert body["metadata"]["annotations"]["fabriek.io/quarantine"] == "run-1"


def test_lease_state_carries_epoch_annotation():
    state = State()
    state.leases["lease"] = lease_object(
        annotations={"fabriek.io/epoch": "4"})
    lease = _gateway(state).get_lease("lease", "fabriek")
    assert lease.annotations["fabriek.io/epoch"] == "4"


def test_delete_absent_resource_is_success():
    state = State()
    state.errors["delete_pvc"] = 404
    state.errors["delete_job"] = 404
    state.errors["delete_pod"] = 404
    state.errors["delete_secret"] = 404
    state.errors["delete_network_policy"] = 404
    state.errors["delete_config_map"] = 404
    state.errors["delete_lease"] = 404
    gateway = _gateway(state)
    gateway.delete_pvc("pvc", "fabriek")
    gateway.delete_job("job", "fabriek")
    gateway.delete_pod("pod", "fabriek")
    gateway.delete_secret("secret", "fabriek")
    gateway.delete_network_policy("np", "fabriek")
    gateway.delete_config_map("cm", "fabriek")
    gateway.delete_lease("lease", "fabriek", "3")


def test_non_404_delete_failure_is_loud():
    state = State()
    state.errors["delete_pvc"] = 500
    with pytest.raises(BackendExecutionError):
        _gateway(state).delete_pvc("pvc", "fabriek")

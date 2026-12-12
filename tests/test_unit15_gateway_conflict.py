"""409 discrimination: Lease vs reference ConfigMap vs generic conflicts."""

from __future__ import annotations

import types

import pytest

from fabriek.plugin import BackendExecutionError
from fabriek_kubernetes.cluster.gateway import RealClusterGateway
from fabriek_kubernetes.concurrency.lease import LeaseGuard
from fabriek_kubernetes.errors import LeaseConflictError, ReferenceConflictError
from fabriek_kubernetes.settings import LeaseSettings
from tests.support.unit15_stub_client import State, build


def _gateway(state):
    return RealClusterGateway(
        build(state),
        configuration=types.SimpleNamespace(host="https://x", ssl_ca_cert=None))


def test_lease_create_409_is_lease_conflict():
    state = State()
    state.errors["create_lease"] = 409
    with pytest.raises(LeaseConflictError):
        _gateway(state).create_lease(
            {"metadata": {"name": "l", "namespace": "fabriek"}})


def test_lease_update_409_is_lease_conflict():
    state = State()
    state.errors["update_lease"] = 409
    with pytest.raises(LeaseConflictError):
        _gateway(state).update_lease(
            "l", "fabriek", {"metadata": {"name": "l"}}, "1")


def test_lease_delete_409_is_lease_conflict():
    state = State()
    state.errors["delete_lease"] = 409
    with pytest.raises(LeaseConflictError):
        _gateway(state).delete_lease("l", "fabriek", "1")


def test_configmap_patch_409_is_reference_conflict():
    state = State()
    state.errors["patch_config_map"] = 409
    with pytest.raises(ReferenceConflictError):
        _gateway(state).patch_config_map("cm", "fabriek", {}, "1")


def test_configmap_delete_409_is_reference_conflict():
    state = State()
    state.errors["delete_config_map"] = 409
    with pytest.raises(ReferenceConflictError):
        _gateway(state).delete_config_map("cm", "fabriek", "1")


def test_other_409_stays_generic():
    state = State()
    state.errors["create_job"] = 409
    with pytest.raises(BackendExecutionError) as exc:
        _gateway(state).create_job(
            {"metadata": {"name": "j", "namespace": "fabriek"}})
    assert not isinstance(exc.value, (LeaseConflictError,
                                      ReferenceConflictError))


class _ConfigMapOnlyConflict:
    def get_lease(self, name, namespace):
        return None

    def create_lease(self, manifest):
        raise ReferenceConflictError("not a lease conflict")


def test_lease_guard_does_not_catch_reference_conflict():
    guard = LeaseGuard(_ConfigMapOnlyConflict(), "fabriek", "l", "h",
                       LeaseSettings(acquire_timeout_seconds=1))
    with pytest.raises(ReferenceConflictError):
        guard.acquire()

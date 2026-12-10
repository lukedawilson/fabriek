"""Delete methods treat an absent resource as success."""

from __future__ import annotations

import types

import pytest

from fabriek.plugin import BackendExecutionError
from fabriek_kubernetes.cluster.gateway import RealClusterGateway
from tests.support.unit15_stub_client import State, build


def _gateway(state):
    return RealClusterGateway(
        build(state),
        configuration=types.SimpleNamespace(host="https://x", ssl_ca_cert=None))


def test_service_and_deployment_delete_absent_is_success():
    state = State()
    state.errors["delete_service"] = 404
    state.errors["delete_deployment"] = 404
    gateway = _gateway(state)
    gateway.delete_service("svc", "fabriek")
    gateway.delete_deployment("dep", "fabriek")


def test_absent_pod_and_secret_delete_are_success():
    state = State()
    state.errors["delete_pod"] = 404
    state.errors["delete_secret"] = 404
    gateway = _gateway(state)
    gateway.delete_pod("pod", "fabriek")
    gateway.delete_secret("secret", "fabriek")


def test_a_real_delete_failure_stays_loud():
    state = State()
    state.errors["delete_secret"] = 500
    with pytest.raises(BackendExecutionError):
        _gateway(state).delete_secret("secret", "fabriek")

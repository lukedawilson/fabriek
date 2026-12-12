"""Run, profile, and cluster keys use the checkpoint thread ID, not a scope."""

from __future__ import annotations

import pytest

from fabriek.plugin import BackendConfigurationError
from fabriek_kubernetes.concurrency.keys import (
    ClusterIdentity,
    ProfileKey,
    RunKey,
    validate_run_id,
)


def test_run_key_uses_thread_id_and_never_a_scope_label():
    key = RunKey(cluster_id="c", namespace="fabriek", run_id="thread-123")
    assert key.run_id == "thread-123"
    assert key.lease_name().startswith("fk-lock-run-")
    assert len(key.lease_name()) <= 63
    assert "scope" not in key.lease_name()
    assert "thread-123" in key.lease_name()


def test_long_run_and_session_names_are_hashed():
    key = RunKey("c", "fabriek", "r" * 200)
    assert len(key.lease_name()) <= 63
    assert len(key.reference_name("s" * 200)) <= 63


def test_cluster_identity_depends_on_server_and_ca():
    base = ClusterIdentity.compute("https://a", "ca", "cluster")
    assert base.value != ClusterIdentity.compute(
        "https://b", "ca", "cluster").value
    assert base.value != ClusterIdentity.compute(
        "https://a", "other-ca", "cluster").value
    assert len(base.value) == 16


def test_profile_key_hashes_long_labels():
    key = ProfileKey("c", "fabriek", "p" * 200)
    assert len(key.lease_name()) <= 63
    assert key.lease_name().startswith("fk-lock-profile-")


@pytest.mark.parametrize("run_id", ["", "a/b", "a\\b", "line\nfeed"])
def test_invalid_run_ids_rejected(run_id):
    with pytest.raises(BackendConfigurationError):
        validate_run_id(run_id)

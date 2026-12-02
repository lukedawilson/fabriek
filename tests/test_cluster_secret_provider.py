"""Cluster secret provider: pure shapes and the seam registration (step 5)."""

from __future__ import annotations

import base64
import importlib.util
import os
import uuid

import pytest

from fabriek.cluster.secret_provider import (KubernetesSecretProvider,
                                             decode_secret_data,
                                             secret_manifest)
from fabriek.engine.secrets import PROVIDERS, SecretResolutionError


def test_secret_manifest_base64_encodes_once():
    manifest = secret_manifest(name="s", namespace="ns",
                               data={"token": "abc", "key": "xyz"})
    assert manifest["type"] == "Opaque"
    assert base64.b64decode(manifest["data"]["token"]).decode() == "abc"
    assert manifest["data"]["key"] == base64.b64encode(b"xyz").decode()


def test_decode_secret_data_round_trips():
    encoded = {"token": base64.b64encode(b"abc").decode()}
    assert decode_secret_data(encoded) == {"token": "abc"}


def test_decode_rejects_bad_base64():
    with pytest.raises(SecretResolutionError):
        decode_secret_data({"token": "not base64!"})


def test_provider_requires_namespace_and_locator_shape():
    with pytest.raises(ValueError):
        KubernetesSecretProvider("")
    provider = KubernetesSecretProvider("ns")
    with pytest.raises(SecretResolutionError, match="<secret>/<key>"):
        provider.resolve(["nodata"])


def test_register_provider_refuses_duplicates():
    from fabriek.engine.secrets import register_provider

    class _Provider:
        name = "env"

        def resolve(self, keys, selectors=None):
            return {}

    with pytest.raises(ValueError):
        register_provider(_Provider())
    assert "kubernetes" not in PROVIDERS


KUBECONFIG = os.environ.get("FABRIEK_KUBECONFIG_B64")


def _ready() -> bool:
    return bool(KUBECONFIG) and importlib.util.find_spec("kubernetes") is not None


@pytest.mark.k8s
@pytest.mark.skipif(not _ready(),
                    reason="needs a prepared cluster and FABRIEK_KUBECONFIG_B64")
def test_resolves_from_a_real_kubernetes_secret():
    from kubernetes import client as k8s_client
    from kubernetes import config as k8s_config

    from fabriek.cluster.k8s_backend import decode_kubeconfig
    from fabriek.cluster.test_auth import namespace_manifest

    kubeconfig = decode_kubeconfig(KUBECONFIG)
    k8s_config.load_kube_config_from_dict(kubeconfig)
    api = k8s_client.CoreV1Api()
    namespace = f"fabriek-secret-{uuid.uuid4().hex[:8]}"
    api.create_namespace(namespace_manifest(namespace=namespace))
    try:
        api.create_namespaced_secret(namespace, secret_manifest(
            name="tenant", namespace=namespace,
            data={"token": "value-123"}))
        provider = KubernetesSecretProvider(namespace, client=api)
        assert provider.resolve(["tenant/token"]) == {
            "tenant/token": "value-123"}
        with pytest.raises(SecretResolutionError):
            provider.resolve(["tenant/missing"])
    finally:
        api.delete_namespace(namespace)


def test_register_cluster_provider_behind_the_seam():
    from fabriek.cluster.secret_provider import register_cluster_provider

    registry: dict = {}
    provider = register_cluster_provider("ns", client=object(),
                                         registry=registry)
    assert registry["kubernetes"] is provider
    with pytest.raises(ValueError):
        register_cluster_provider("ns", client=object(), registry=registry)

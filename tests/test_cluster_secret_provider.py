"""Cluster secret provider: pure shapes and the seam registration (step 5)."""

from __future__ import annotations

import base64
import importlib.util
import os

import pytest

from fabriek.cluster.secret_provider import (KubernetesSecretProvider,
                                             decode_secret_data,
                                             resolve_step_secrets,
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

    from tests.conftest import k8s_test_namespace

    kubeconfig = decode_kubeconfig(KUBECONFIG)
    k8s_config.load_kube_config_from_dict(kubeconfig)
    api = k8s_client.CoreV1Api()
    namespace, manage_namespace = k8s_test_namespace()
    if manage_namespace:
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
        api.delete_namespaced_secret("tenant", namespace)
        if manage_namespace:
            api.delete_namespace(namespace)

class _FakeSecretClient:
    def read_namespaced_secret(self, name, namespace):
        if name != "tenant" or namespace != "fabriek-system":
            raise RuntimeError("404 not found")
        encoded = base64.b64encode(b"value-123").decode("ascii")
        return type("Secret", (), {"data": {"token": encoded}})()


def _provider():
    return KubernetesSecretProvider("fabriek-system",
                                    client=_FakeSecretClient())


def test_the_locator_never_becomes_the_step_env_name():
    resolved = resolve_step_secrets(
        {"tenant-token": {"from": "kubernetes", "key": "tenant/token"}},
        ["tenant-token"], kubernetes=_provider())
    assert resolved == {"tenant-token": "value-123"}
    assert "tenant/token" not in resolved


def test_a_bare_kubernetes_ref_fails_with_a_locator_error():
    with pytest.raises(SecretResolutionError, match="<secret>/<key>"):
        resolve_step_secrets(
            {"token": {"from": "kubernetes", "key": "token"}},
            ["token"], kubernetes=_provider())


def test_a_missing_key_fails_loudly():
    with pytest.raises(SecretResolutionError, match="not found"):
        _provider().resolve(["tenant/missing"])


def test_an_env_ref_is_keyed_by_the_spec_key():
    resolved = resolve_step_secrets(
        {"svc-token": {"from": "env", "key": "HOST_TOKEN"}},
        ["svc-token"], environ={"HOST_TOKEN": "abc"})
    assert resolved == {"HOST_TOKEN": "abc"}


def test_secret_spec_accepts_the_kubernetes_provider():
    from fabriek.core.config import SecretSpec

    spec = SecretSpec(**{"from": "kubernetes", "key": "tenant/token"})
    assert spec.from_ == "kubernetes"
    assert spec.key == "tenant/token"


class TestTenantSecretMap:
    def test_valid_map_resolves_each_tenant(self):
        from fabriek.cluster.secret_provider import TenantSecretMap

        mapping = TenantSecretMap({"alpha": "tenant-alpha",
                                   "beta": "tenant-beta"})
        assert mapping.secret_for("alpha") == "tenant-alpha"
        assert mapping.secret_names() == ("tenant-alpha", "tenant-beta")
        assert mapping.canonical_json() == '{"alpha":"tenant-alpha","beta":"tenant-beta"}'

    def test_duplicate_secret_for_two_tenants_is_rejected(self):
        from fabriek.cluster.secret_provider import TenantSecretMap

        with pytest.raises(ValueError, match="more than one tenant"):
            TenantSecretMap({"alpha": "shared", "beta": "shared"})

    def test_invalid_secret_name_is_rejected(self):
        from fabriek.cluster.secret_provider import TenantSecretMap

        with pytest.raises(ValueError, match="invalid Kubernetes"):
            TenantSecretMap({"alpha": "Bad_Name"})

    def test_control_plane_token_secret_is_rejected(self):
        from fabriek.cluster.secret_provider import TenantSecretMap

        with pytest.raises(ValueError, match="control-plane"):
            TenantSecretMap({"alpha": "fabriek-api-tokens"})

    def test_from_json_rejects_a_non_object(self):
        from fabriek.cluster.secret_provider import TenantSecretMap

        with pytest.raises(ValueError):
            TenantSecretMap.from_json("[]")

    def test_unmapped_tenant_fails_loudly(self):
        from fabriek.cluster.secret_provider import TenantSecretMap

        with pytest.raises(SecretResolutionError, match="no mapped"):
            TenantSecretMap({"alpha": "tenant-alpha"}).secret_for("gamma")


class _LabelledSecretClient:
    def __init__(self, *, label="alpha"):
        self.label = label

    def read_namespaced_secret(self, name, namespace):
        encoded = base64.b64encode(b"value-123").decode("ascii")
        meta = type("Meta", (), {"labels": {"fabriek.io/tenant-id": self.label}})()
        return type("Secret", (), {"data": {"OPENAI_API_KEY": encoded},
                                   "metadata": meta})()


def test_tenant_scoped_provider_resolves_only_the_alias():
    from fabriek.cluster.secret_provider import TENANT_LABEL  # noqa: F401

    provider = KubernetesSecretProvider(
        "fabriek-system", tenant="alpha", secret_name="tenant-alpha",
        client=_LabelledSecretClient())
    assert provider.resolve(["tenant/OPENAI_API_KEY"]) == {
        "tenant/OPENAI_API_KEY": "value-123"}


def test_tenant_scoped_provider_refuses_a_physical_secret_name():
    provider = KubernetesSecretProvider(
        "fabriek-system", tenant="alpha", secret_name="tenant-alpha",
        client=_LabelledSecretClient())
    with pytest.raises(SecretResolutionError, match="physical Secret"):
        provider.resolve(["tenant-alpha/OPENAI_API_KEY"])


def test_tenant_scoped_provider_rejects_a_mismatched_label():
    provider = KubernetesSecretProvider(
        "fabriek-system", tenant="alpha", secret_name="tenant-alpha",
        client=_LabelledSecretClient(label="beta"))
    with pytest.raises(SecretResolutionError, match="not labelled"):
        provider.resolve(["tenant/OPENAI_API_KEY"])


def test_cluster_only_resolution_refuses_env_and_file():
    specs = {"svc": {"from": "env", "key": "HOST_TOKEN"}}
    with pytest.raises(SecretResolutionError, match="not allowed in cluster"):
        resolve_step_secrets(specs, ["svc"], environ={"HOST_TOKEN": "a"},
                             cluster_only=True)

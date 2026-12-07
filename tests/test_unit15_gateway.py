"""Unit-15: the gateway is import-safe without the Kubernetes client installed."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from fabriek.plugin import BackendAuthenticationError

from fabriek_kubernetes.cluster import gateway as gateway_module
from fabriek_kubernetes.credentials import ClusterCredentials

GATEWAY_SOURCE = Path(gateway_module.__file__).read_text("utf-8")


def test_module_has_no_top_level_kubernetes_import():
    tree = ast.parse(GATEWAY_SOURCE)
    for node in tree.body:
        if isinstance(node, ast.Import):
            assert all(not alias.name.startswith("kubernetes")
                       for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert not (node.module or "").startswith("kubernetes")


def test_real_factory_fails_loudly_without_the_client():
    if _client_installed():
        pytest.skip("the Kubernetes client is installed in this environment")
    factory = gateway_module.KubernetesClientFactory()
    with pytest.raises(BackendAuthenticationError):
        factory.create(ClusterCredentials(kubeconfig_content="apiVersion: v1"))


def _client_installed() -> bool:
    import importlib.util
    return importlib.util.find_spec("kubernetes") is not None

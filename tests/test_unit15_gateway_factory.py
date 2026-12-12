"""The gateway factory builds an isolated configuration and API client per call."""

from __future__ import annotations

import sys
import types

import pytest

from fabriek_kubernetes.cluster.gateway import build_real_gateway
from fabriek_kubernetes.credentials import ClusterCredentials


class _Loader:
    def __init__(self):
        self.calls = []

    def load_kube_config(self, **kwargs):
        self.calls.append(kwargs)


def _install_stub(monkeypatch):
    record: list[tuple[str, object]] = []
    loader = _Loader()
    configurations: list[object] = []
    api_clients: list[object] = []

    class Configuration:
        host = "https://cluster.example"
        ssl_ca_cert = None

        def __init__(self):
            configurations.append(self)

        def get_default_copy(self):
            raise AssertionError("the global default must never be used")

    class ApiClient:
        def __init__(self, configuration=None):
            self.configuration = configuration
            api_clients.append(self)

    def api_class(name):
        class Api:
            def __init__(self, api_client=None):
                record.append((name, api_client))
        Api.__name__ = name
        return Api

    class VersionApi:
        def __init__(self, api_client=None):
            record.append(("VersionApi", api_client))

        def get_code(self):
            return types.SimpleNamespace(git_version="v1.36.0")

    client = types.SimpleNamespace(
        Configuration=Configuration, ApiClient=ApiClient,
        CoreV1Api=api_class("CoreV1Api"),
        BatchV1Api=api_class("BatchV1Api"),
        NetworkingV1Api=api_class("NetworkingV1Api"),
        AppsV1Api=api_class("AppsV1Api"),
        CoordinationV1Api=api_class("CoordinationV1Api"),
        AuthorizationV1Api=api_class("AuthorizationV1Api"),
        StorageV1Api=api_class("StorageV1Api"),
        VersionApi=VersionApi,
    )
    config = types.SimpleNamespace(load_kube_config=loader.load_kube_config)
    module = types.ModuleType("kubernetes")
    module.client = client
    module.config = config
    monkeypatch.setitem(sys.modules, "kubernetes", module)
    return record, loader, configurations, api_clients


def test_loader_is_called_with_an_explicit_client_configuration(monkeypatch):
    record, loader, configurations, _clients = _install_stub(monkeypatch)
    build_real_gateway(ClusterCredentials(
        kubeconfig_content="clusters: []\ncontexts: []\n"))
    assert loader.calls
    call = loader.calls[0]
    assert "client_configuration" in call
    assert call["client_configuration"] is configurations[0]
    assert "context" in call


def test_every_api_class_receives_the_injected_client(monkeypatch):
    record, _loader, _configurations, api_clients = _install_stub(monkeypatch)
    build_real_gateway(ClusterCredentials(
        kubeconfig_path="/tmp/kubeconfig"))
    assert api_clients
    api_client = api_clients[0]
    assert record
    for _name, received in record:
        assert received is api_client


def test_server_version_uses_the_injected_client(monkeypatch):
    record, _loader, _configurations, api_clients = _install_stub(monkeypatch)
    gateway = build_real_gateway(ClusterCredentials(
        kubeconfig_path="/tmp/kubeconfig"))
    assert gateway.server_version() == "v1.36.0"
    assert ("VersionApi", api_clients[0]) in record


def test_two_calls_produce_independent_clients(monkeypatch):
    _record, _loader, configurations, api_clients = _install_stub(monkeypatch)
    credentials = ClusterCredentials(kubeconfig_path="/tmp/kubeconfig")
    first = build_real_gateway(credentials)
    second = build_real_gateway(credentials)
    assert first is not second
    assert len(configurations) == 2 and configurations[0] is not configurations[1]
    assert len(api_clients) == 2 and api_clients[0] is not api_clients[1]


class _GatewayView:
    """A distinct gateway object that shares one fake cluster's state."""

    def __init__(self, base):
        object.__setattr__(self, "_base", base)

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, "_base"), name)


def test_session_and_heartbeat_and_log_gateways_are_distinct(tmp_path):
    import asyncio
    import json

    from fabriek.plugin import BackendOpenRequest, PluginConfig, PrepareRequest
    from fabriek_kubernetes.provider import KubernetesBackendProvider
    from tests.support.unit15_fake_gateway import FakeClusterGateway

    shared = FakeClusterGateway()
    views: list[object] = []

    class _Factory:
        def create(self, credentials):
            view = _GatewayView(shared)
            views.append(view)
            return view

    workspace = tmp_path / "run"
    (workspace / "src").mkdir(parents=True)
    (workspace / "src" / "app.py").write_text("initial\n")
    image = "registry.example/step@sha256:" + "a" * 64
    config = PluginConfig({
        "kubeconfig_content": "clusters: []\ncontexts: []\n",
        "namespace": "fabriek", "storage_class": "standard",
        "image": image, "transfer_image": image})
    policy = json.dumps({
        "format": 1, "state_dir": "/state", "exclude_paths": [".git"],
        "cache_paths": [], "write_paths": ["."], "steps": {}})
    session = KubernetesBackendProvider(client_factory=_Factory()).open(
        BackendOpenRequest(run_id="run", workspace=str(workspace),
                           state_dir=str(tmp_path), config=config,
                           metadata={"workspace_policy": policy}))
    asyncio.run(session.prepare(PrepareRequest(workspace=str(workspace),
                                               state_dir=str(tmp_path))))
    supervisor = session._supervisor
    gateways = {
        id(session._gateway),
        id(session._log_gateway),
        id(supervisor.lease_heartbeat._guard.gateway),
        id(supervisor.reference_heartbeat._store.gateway),
    }
    assert len(gateways) == 4, "session, log pump, and both heartbeats differ"
    for view in (session._gateway, session._log_gateway,
                 supervisor.lease_heartbeat._guard.gateway,
                 supervisor.reference_heartbeat._store.gateway):
        assert isinstance(view, _GatewayView)
    asyncio.run(session.close())

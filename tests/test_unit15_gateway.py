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


import io
import sys
import types


class _FakeWS:
    def __init__(self, returncode=0, stdout=b"", stderr=b"", keep_open=False):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        self.keep_open = keep_open
        self.stderr_reads = 0
        self.writes: list[bytes] = []
        self.closed = False
        self.drained = False

    def is_open(self):
        if self.keep_open:
            return True
        return not self.closed and not self.drained

    def update(self, timeout=1):
        return None

    def read_stdout(self, timeout=1):
        data, self.stdout = self.stdout, b""
        if not data:
            self.drained = True
        return data

    def read_stderr(self, timeout=1):
        self.stderr_reads += 1
        data, self.stderr = self.stderr, b""
        return data

    def write_stdin(self, data):
        assert isinstance(data, bytes)
        self.writes.append(data)

    def close(self):
        self.closed = True


def _install_fake_kubernetes(monkeypatch, stream_factory):
    class ApiException(Exception):
        def __init__(self, status=0, reason=""):
            super().__init__(reason)
            self.status = status
            self.reason = reason

    class WebSocketConnectionClosedException(Exception):
        pass

    kubernetes = types.ModuleType("kubernetes")
    stream_mod = types.ModuleType("kubernetes.stream")
    stream_mod.stream = stream_factory
    ws_client = types.ModuleType("kubernetes.stream.ws_client")
    ws_client.WebSocketConnectionClosedException = WebSocketConnectionClosedException
    client_mod = types.ModuleType("kubernetes.client")
    rest_mod = types.ModuleType("kubernetes.client.rest")
    rest_mod.ApiException = ApiException
    client_mod.rest = rest_mod
    kubernetes.stream = stream_mod
    kubernetes.client = client_mod
    for name, module in {
            "kubernetes": kubernetes,
            "kubernetes.stream": stream_mod,
            "kubernetes.stream.ws_client": ws_client,
            "kubernetes.client": client_mod,
            "kubernetes.client.rest": rest_mod}.items():
        monkeypatch.setitem(sys.modules, name, module)
    return ApiException, WebSocketConnectionClosedException


def _gateway(monkeypatch, ws):
    api_exception, _ws_exc = _install_fake_kubernetes(
        monkeypatch, lambda *a, **k: ws)

    class CoreV1Api:
        def __init__(self):
            self.connect_get_namespaced_pod_exec = object()

        def delete_namespaced_pod(self, name, namespace, **_kwargs):
            raise api_exception(status=404, reason="not found")

    class Empty:
        pass

    _core_cls = CoreV1Api

    class Module:
        CoreV1Api = _core_cls
        BatchV1Api = Empty
        NetworkingV1Api = Empty
        AppsV1Api = Empty
        AuthorizationV1Api = Empty
        VersionApi = Empty

    return gateway_module.KubernetesClusterGateway(Module())


def test_exec_stream_writes_binary_chunks_without_a_decode_or_eot(monkeypatch):
    payload = bytes(range(256)) * 500
    ws = _FakeWS(returncode=0, stdout=b"out")
    gateway = _gateway(monkeypatch, ws)
    stdout = io.BytesIO()
    code = gateway.exec_stream(
        "pod", "ns", container="c", command=["tar", "-x"],
        stdin=io.BytesIO(payload), stdout=stdout, timeout=5)
    assert code == 0
    assert stdout.getvalue() == b"out"
    assert b"".join(ws.writes) == payload
    assert max(len(chunk) for chunk in ws.writes) <= 32768
    assert sum(len(chunk) for chunk in ws.writes) == len(payload)


def test_exec_stream_rejects_a_none_return_code(monkeypatch):
    from fabriek_kubernetes.errors import BackendStreamError

    ws = _FakeWS(returncode=None, stdout=b"")
    gateway = _gateway(monkeypatch, ws)
    with pytest.raises(BackendStreamError):
        gateway.exec_stream("pod", "ns", container="c", command=["tar"],
                            stdin=io.BytesIO(b"x"), timeout=5)


def test_exec_stream_wraps_a_websocket_failure(monkeypatch):
    from fabriek_kubernetes.errors import BackendStreamError

    api_exception, ws_exc = _install_fake_kubernetes(monkeypatch, None)
    sys.modules["kubernetes.stream"].stream = (
        lambda *a, **k: (_ for _ in ()).throw(ws_exc("closed")))

    class CoreV1Api:
        def __init__(self):
            self.connect_get_namespaced_pod_exec = object()

    class Empty:
        pass

    _core_cls = CoreV1Api

    class Module:
        CoreV1Api = _core_cls
        BatchV1Api = Empty
        NetworkingV1Api = Empty
        AppsV1Api = Empty
        AuthorizationV1Api = Empty
        VersionApi = Empty

    gateway = gateway_module.KubernetesClusterGateway(Module())
    with pytest.raises(BackendStreamError) as excinfo:
        gateway.exec_stream("pod-1", "ns", container="c",
                            command=["tar", "-x"], stdin=io.BytesIO(b"x"),
                            timeout=5)
    assert "pod-1" in str(excinfo.value)
    assert "tar" in str(excinfo.value)


def test_exec_stream_enforces_one_total_deadline(monkeypatch):
    from fabriek_kubernetes.errors import BackendStreamError

    ws = _FakeWS(returncode=0, stdout=b"", keep_open=True)
    gateway = _gateway(monkeypatch, ws)
    with pytest.raises(BackendStreamError):
        gateway.exec_stream("pod", "ns", container="c", command=["tar"],
                            stdin=io.BytesIO(b"x"), timeout=0.05)


def test_delete_pod_treats_404_as_already_deleted(monkeypatch):
    ws = _FakeWS()
    gateway = _gateway(monkeypatch, ws)
    gateway.delete_pod("gone", "ns")


def test_exec_stream_reads_and_forwards_stderr(monkeypatch):
    ws = _FakeWS(returncode=0, stdout=b"out", stderr=b"tar: warning")
    gateway = _gateway(monkeypatch, ws)
    stdout = io.BytesIO()
    stderr = io.BytesIO()
    code = gateway.exec_stream(
        "pod", "ns", container="c", command=["tar", "-x"],
        stdin=io.BytesIO(b"data"), stdout=stdout, stderr=stderr, timeout=5)
    assert code == 0
    assert stdout.getvalue() == b"out"
    assert stderr.getvalue() == b"tar: warning"
    assert ws.stderr_reads >= 1

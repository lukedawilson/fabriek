"""Real gateway typed states: PVC uid/labels/annotations and Lease annotations."""

from __future__ import annotations

import io
import types

import pytest

from fabriek.plugin import BackendExecutionError
from fabriek_kubernetes.cluster.gateway import RealClusterGateway
from tests.support.unit15_stub_client import (
    State,
    build,
    config_map_object,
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


def test_pvc_state_accepts_an_unbound_claim_with_no_capacity():
    state = State()
    claim = pvc_object(phase="Pending")
    claim.status.capacity = None
    state.pvcs["pvc"] = claim
    pvc = _gateway(state).get_pvc("pvc", "fabriek")
    assert pvc.phase == "Pending"
    assert pvc.bound_size is None


def test_permission_checks_set_the_configured_namespace():
    from fabriek_kubernetes.cluster.gateway import PermissionCheck

    state = State()
    gateway = _gateway(state)
    results = gateway.check_permissions([
        PermissionCheck("create", "", "pods", namespace="fabriek")])
    assert results[0].allowed is True
    attributes = state.access_reviews[0].spec.resource_attributes
    assert attributes.namespace == "fabriek"
    assert attributes.verb == "create"
    assert attributes.resource == "pods"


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


def _pod(phase="Running", *, running=False, terminated=None):
    state = types.SimpleNamespace(running=types.SimpleNamespace() if running
                                  else None, terminated=terminated)
    return types.SimpleNamespace(
        metadata=types.SimpleNamespace(name="pod", namespace="fabriek"),
        status=types.SimpleNamespace(
            phase=phase,
            container_statuses=[types.SimpleNamespace(
                name="transfer", state=state)]))


def test_pod_state_maps_running_to_container_status():
    gateway = _gateway(State())
    state = gateway._pod_state(_pod(running=True))
    assert state.container_statuses[0].running is True
    state = gateway._pod_state(_pod(phase="Pending"))
    assert state.container_statuses[0].running is False


def test_read_pod_log_uses_the_byte_stream_and_frames_text_lines():
    stub = State()
    encoded = "third \u00e9".encode("utf-8")
    stub.pod_log_chunks = [
        b"part", b"ial", b" line\nsecond", b" line\n",
        encoded[:1], encoded[1:], b"\n",
    ]
    gateway = _gateway(stub)
    lines = list(gateway.read_pod_log("pod", "fabriek"))
    assert lines == ["partial line", "second line", "third \u00e9"]
    assert stub.pod_log_kwargs.get("_preload_content") is False
    assert "decode_unicode" not in stub.pod_log_stream_kwargs
    assert stub.pod_log_closed is True


def test_read_pod_log_yields_a_final_line_without_a_newline():
    stub = State()
    stub.pod_log_chunks = [b"no newline at end"]
    gateway = _gateway(stub)
    assert list(gateway.read_pod_log("pod", "fabriek")) == [
        "no newline at end"]


def _manifest_settings():
    from fabriek.plugin import PluginConfig
    from fabriek_kubernetes.settings import SettingsResolver

    image = "registry.example/step@sha256:" + "a" * 64
    return SettingsResolver().resolve(PluginConfig({
        "kubeconfig_content": "clusters: []", "namespace": "fabriek",
        "storage_class": "standard", "image": image,
        "transfer_image": image, "proxy_image": image}))


def _manifest_identity():
    from fabriek_kubernetes.identity import ResourceIdentity
    return ResourceIdentity(run="run", session="sess", entry="run",
                            namespace="fabriek")


def _manifest_profile():
    from fabriek_kubernetes.egress.profiles import (EgressProfile,
                                                    EgressTarget)
    return EgressProfile(name="work",
                         targets=(EgressTarget("example.com", 443),),
                         proxy_image="registry.example/proxy@sha256:"
                         + "b" * 64,
                         proxy_port=8080, digest="abc")


def _assert_plain(value):
    from collections.abc import Mapping

    assert not isinstance(value, Mapping) or type(value) is dict, (
        f"a non-dict mapping reached the client: {type(value)!r}")
    if type(value) is dict:
        for item in value.values():
            _assert_plain(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _assert_plain(item)


def _rendered_manifest_calls():
    from fabriek_kubernetes.execution.jobs import JobSpec
    from fabriek_kubernetes.manifests import ManifestRenderer

    renderer = ManifestRenderer()
    settings = _manifest_settings()
    identity = _manifest_identity()
    profile = _manifest_profile()
    return [
        ("create_pvc",
         renderer.pvc(identity, settings, "1Gi"), "create_pvc"),
        ("create_job",
         renderer.job(identity, settings, JobSpec(
             role="step", command="true", step="dev", execution=1)),
         "create_job"),
        ("create_pod",
         renderer.pod(identity, settings, identity.name("pod"), "step"),
         "create_pod"),
        ("create_secret",
         renderer.step_secret(identity, settings, 1, {"TOKEN": "value"}),
         "create_secret"),
        ("apply_config_map",
         renderer.proxy_config_map(profile, settings, identity),
         "create_config_map"),
        ("apply_deployment",
         renderer.proxy_deployment(profile, settings, identity),
         "create_deployment"),
        ("apply_service",
         renderer.proxy_service(profile, settings, identity),
         "create_service"),
        ("apply_network_policy",
         renderer.proxy_network_policy(profile, settings, identity),
         "create_network_policy"),
    ]


@pytest.mark.parametrize("method,manifest,captured", _rendered_manifest_calls())
def test_outgoing_manifests_are_plain_dicts(method, manifest, captured):
    state = State()
    gateway = _gateway(state)
    getattr(gateway, method)(manifest)
    bodies = state.sent_bodies[captured]
    assert bodies, "the client method was not reached"
    _assert_plain(bodies[-1])


def test_patch_config_map_converts_nested_mapping_proxies():
    from types import MappingProxyType

    state = State()
    state.config_maps["cm"] = config_map_object(name="cm")
    gateway = _gateway(state)
    patch = MappingProxyType({
        "data": MappingProxyType({"state": "active"}),
        "metadata": MappingProxyType({"labels": MappingProxyType(
            {"fabriek.io/role": "run-reference"})}),
    })
    gateway.patch_config_map("cm", "fabriek", patch, "2")
    body = state.patch_bodies[-1][1]
    _assert_plain(body)
    assert body["data"]["state"] == "active"


def test_wait_for_container_started_returns_on_running():
    stub = State()
    stub.pods["pod"] = _pod(running=True)
    _gateway(stub).wait_for_container_started(
        "pod", "fabriek", container="transfer", timeout=1.0)


def test_wait_for_container_started_times_out_on_pending():
    from fabriek.plugin import BackendTimeoutError
    stub = State()
    stub.pods["pod"] = _pod(phase="Pending")
    with pytest.raises(BackendTimeoutError):
        _gateway(stub).wait_for_container_started(
            "pod", "fabriek", container="transfer", timeout=0.05)


def test_wait_for_container_started_raises_on_terminated():
    stub = State()
    stub.pods["pod"] = _pod(
        running=False,
        terminated=types.SimpleNamespace(exit_code=1, reason="Error"))
    with pytest.raises(BackendExecutionError):
        _gateway(stub).wait_for_container_started(
            "pod", "fabriek", container="transfer", timeout=1.0)


def test_wait_for_container_started_raises_on_failed_pod():
    stub = State()
    stub.pods["pod"] = _pod(phase="Failed")
    with pytest.raises(BackendExecutionError):
        _gateway(stub).wait_for_container_started(
            "pod", "fabriek", container="transfer", timeout=1.0)


class _Resp:
    def __init__(self, *, subprotocol="v5.channel.k8s.io", chunks=(),
                 stderr="", rc=0):
        self.subprotocol = subprotocol
        self._chunks = list(chunks)
        self._stderr = stderr
        self._rc = rc
        self._open = True
        self.closed_channel = None
        self.written = b""
        self.read_calls = 0

    def write_stdin(self, data):
        self.written += data

    def close_channel(self, channel):
        self.closed_channel = channel

    def is_open(self):
        return self._open

    def update(self, timeout=1):
        if not self._chunks:
            self._open = False

    def read_stdout(self):
        if self._chunks:
            return self._chunks.pop(0)
        return b""

    def read_stderr(self):
        text = self._stderr
        self._stderr = ""
        return text

    @property
    def returncode(self):
        if isinstance(self._rc, BaseException):
            raise self._rc
        return self._rc

    def close(self):
        self._open = False


def _install_stream(monkeypatch, resp):
    import sys
    calls = {}

    def fake(*args, **kwargs):
        calls["args"] = args
        calls["kwargs"] = kwargs
        return resp

    package = types.ModuleType("kubernetes")
    package.__path__ = []
    stream_module = types.ModuleType("kubernetes.stream")
    stream_module.stream = fake
    package.stream = stream_module
    monkeypatch.setitem(sys.modules, "kubernetes", package)
    monkeypatch.setitem(sys.modules, "kubernetes.stream", stream_module)
    return calls


def test_exec_stream_is_binary_closes_stdin_and_preserves_bytes(monkeypatch):
    stub = State()
    stub.pods["pod"] = _pod(running=True)
    resp = _Resp(chunks=[b"\xff\x00"])
    calls = _install_stream(monkeypatch, resp)
    class _Sink:
        def __init__(self): self.data = b""
        def write(self, value): self.data += value
    out = _Sink()
    _gateway(stub).exec_stream(
        "pod", "fabriek", container="transfer", command=["tar"],
        stdin=io.BytesIO(b"seed"), stdout=out,
        timeout=5)
    assert calls["kwargs"]["binary"] is True
    assert resp.closed_channel == 0
    assert out.data == b"\xff\x00"


@pytest.mark.parametrize("protocol", ["v4.channel.k8s.io", None])
def test_exec_stream_rejects_non_v5_before_stdin(monkeypatch, protocol):
    from fabriek.plugin import BackendCapabilityError
    stub = State()
    resp = _Resp(subprotocol=protocol)
    _install_stream(monkeypatch, resp)

    class _Stdin:
        def read(self, size):
            raise AssertionError("stdin must not be read before the check")

    with pytest.raises(BackendCapabilityError):
        _gateway(stub).exec_stream(
            "pod", "fabriek", container="transfer", command=["tar"],
            stdin=_Stdin(), timeout=5)


def test_exec_stream_non_zero_return_code_includes_stderr(monkeypatch):
    stub = State()
    resp = _Resp(stderr="tar: boom", rc=2)
    _install_stream(monkeypatch, resp)
    with pytest.raises(BackendExecutionError) as exc:
        _gateway(stub).exec_stream(
            "pod", "fabriek", container="transfer", command=["tar"],
            timeout=5)
    assert "tar: boom" in str(exc.value)


def test_exec_stream_missing_return_code_raises(monkeypatch):
    stub = State()

    class _NoCode(_Resp):
        @property
        def returncode(self):
            raise AttributeError("returncode")

    _install_stream(monkeypatch, _NoCode())
    with pytest.raises(BackendExecutionError):
        _gateway(stub).exec_stream(
            "pod", "fabriek", container="transfer", command=["tar"],
            timeout=5)


def test_exec_stream_none_return_code_raises(monkeypatch):
    stub = State()
    _install_stream(monkeypatch, _Resp(rc=None))
    with pytest.raises(BackendExecutionError):
        _gateway(stub).exec_stream(
            "pod", "fabriek", container="transfer", command=["tar"],
            timeout=5)

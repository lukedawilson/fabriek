"""Pure manifest rendering and restricted security contexts."""

from __future__ import annotations

from fabriek.plugin import PluginConfig
from fabriek_kubernetes.execution.jobs import JobSpec
from fabriek_kubernetes.identity import ResourceIdentity
from fabriek_kubernetes.manifests import ManifestRenderer
from fabriek_kubernetes.settings import SettingsResolver
from fabriek_kubernetes.workspace.policy import MountDeclaration

_IMAGE = "registry.example/step@sha256:" + "a" * 64


def _settings():
    return SettingsResolver().resolve(PluginConfig({
        "kubeconfig_content": "clusters: []", "namespace": "fabriek",
        "storage_class": "standard", "image": _IMAGE,
        "transfer_image": _IMAGE}))


def _identity():
    return ResourceIdentity(run="run", session="sess", entry="run",
                            namespace="fabriek")


def test_pvc_is_rwo_filesystem():
    pvc = ManifestRenderer().pvc(_identity(), _settings(), "5Gi")
    spec = pvc["spec"]
    assert spec["accessModes"] == ["ReadWriteOnce"]
    assert spec["volumeMode"] == "Filesystem"
    assert spec["storageClassName"] == "standard"
    assert spec["resources"]["requests"]["storage"] == "5Gi"


def test_job_has_zero_retries_and_bounded_deadline():
    spec = JobSpec(role="step", command="printf hi", step="dev",
                   execution=1, mounts=(MountDeclaration(".", "rw"),),
                   timeout_seconds=42)
    job = ManifestRenderer().job(_identity(), _settings(), spec)
    jspec = job["spec"]
    assert jspec["backoffLimit"] == 0
    assert jspec["completions"] == 1
    assert jspec["parallelism"] == 1
    assert jspec["activeDeadlineSeconds"] == 42
    assert jspec["template"]["spec"]["restartPolicy"] == "Never"


def test_job_sets_working_dir_and_defaults_deadline():
    spec = JobSpec(role="step", command="true", step="dev", execution=1,
                   cwd="/workspace/src")
    job = ManifestRenderer().job(_identity(), _settings(), spec)
    container = job["spec"]["template"]["spec"]["containers"][0]
    assert container["workingDir"] == "/workspace/src"
    assert job["spec"]["activeDeadlineSeconds"] > 0


def test_job_command_in_args_and_env_via_secret():
    spec = JobSpec(role="step", command="echo secretish", step="dev",
                   execution=1, env={"TOKEN": "super-secret"})
    job = ManifestRenderer().job(_identity(), _settings(), spec)
    container = job["spec"]["template"]["spec"]["containers"][0]
    assert container["args"][-1] == "echo secretish"
    assert "super-secret" not in str(job)
    assert container["envFrom"][0]["secretRef"]["name"]


def test_job_security_context_is_restricted():
    spec = JobSpec(role="step", command="true", step="dev", execution=1)
    job = ManifestRenderer().job(_identity(), _settings(), spec)
    pod = job["spec"]["template"]["spec"]
    container = pod["containers"][0]
    assert pod["automountServiceAccountToken"] is False
    assert pod["securityContext"]["runAsNonRoot"] is True
    assert pod["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"
    assert container["securityContext"]["allowPrivilegeEscalation"] is False
    assert container["securityContext"]["capabilities"]["drop"] == ["ALL"]


def test_mounts_are_only_declared_paths():
    spec = JobSpec(role="step", command="true", step="dev", execution=1,
                   mounts=(MountDeclaration("src", "ro"),
                           MountDeclaration("out", "rw")))
    job = ManifestRenderer().job(_identity(), _settings(), spec)
    mounts = job["spec"]["template"]["spec"]["containers"][0]["volumeMounts"]
    by_path = {m["mountPath"]: m for m in mounts}
    assert by_path["/workspace/src"]["readOnly"] is True
    assert by_path["/workspace/src"]["subPath"] == "src"
    assert by_path["/workspace/out"]["readOnly"] is False


def test_no_mounts_means_no_volume_mounts():
    spec = JobSpec(role="step", command="true", step="dev", execution=1)
    job = ManifestRenderer().job(_identity(), _settings(), spec)
    assert job["spec"]["template"]["spec"]["containers"][0]["volumeMounts"] == []


def test_transfer_pod_has_no_token_and_transfer_image():
    pod = ManifestRenderer().transfer_pod(_identity(), _settings(), "seed")
    spec = pod["spec"]
    assert spec["automountServiceAccountToken"] is False
    assert spec["containers"][0]["image"] == _IMAGE


def _settings_with(**overrides):
    data = {
        "kubeconfig_content": "clusters: []", "namespace": "fabriek",
        "storage_class": "standard", "image": _IMAGE,
        "transfer_image": _IMAGE,
    }
    data.update(overrides)
    return SettingsResolver().resolve(PluginConfig(data))


def test_job_renders_configured_resources():
    settings = _settings_with(
        cpu_request="750m", cpu_limit="1500m",
        memory_request="2Gi", memory_limit="3Gi",
        ephemeral_storage_request="1Gi", ephemeral_storage_limit="2Gi")
    spec = JobSpec(role="step", command="true", step="dev", execution=1)
    job = ManifestRenderer().job(_identity(), settings, spec)
    container = job["spec"]["template"]["spec"]["containers"][0]
    assert container["resources"]["requests"] == {
        "cpu": "750m", "memory": "2Gi", "ephemeral-storage": "1Gi"}
    assert container["resources"]["limits"] == {
        "cpu": "1500m", "memory": "3Gi", "ephemeral-storage": "2Gi"}


def test_transfer_and_proxy_containers_declare_resources():
    settings = _settings_with()
    renderer = ManifestRenderer()
    transfer = renderer.transfer_pod(_identity(), settings, "seed")
    transfer_container = transfer["spec"]["containers"][0]
    assert transfer_container["resources"]["requests"]["cpu"]
    assert transfer_container["resources"]["requests"]["memory"]
    profile = _profile()
    deployment = renderer.proxy_deployment(profile, settings, _identity())
    proxy_container = deployment["spec"]["template"]["spec"]["containers"][0]
    assert proxy_container["resources"]["requests"]["cpu"]
    assert proxy_container["resources"]["requests"]["memory"]


def test_operator_labels_apply_to_every_resource():
    settings = _settings_with(labels={"team": "platform"})
    renderer = ManifestRenderer()
    identity = _identity()
    job = renderer.job(identity, settings, JobSpec(
        role="step", command="true", step="dev", execution=1))
    assert job["metadata"]["labels"]["team"] == "platform"
    assert job["spec"]["template"]["metadata"]["labels"]["team"] == "platform"
    pvc = renderer.pvc(identity, settings, "1Gi")
    assert pvc["metadata"]["labels"]["team"] == "platform"
    transfer = renderer.transfer_pod(identity, settings, "seed")
    assert transfer["metadata"]["labels"]["team"] == "platform"
    netpol = renderer.network_policy(identity, settings, _profile())
    assert netpol["metadata"]["labels"]["team"] == "platform"
    deployment = renderer.proxy_deployment(_profile(), settings, identity)
    assert deployment["metadata"]["labels"]["team"] == "platform"


def _profile():
    from fabriek_kubernetes.egress.profiles import EgressProfile, EgressTarget
    return EgressProfile(name="work",
                         targets=(EgressTarget("example.com", 443),),
                         proxy_image=_IMAGE, proxy_port=8080, digest="abc")


def _container(job):
    return job["spec"]["template"]["spec"]["containers"][0]


def test_step_job_injects_the_proxy_environment():
    spec = JobSpec(role="step", command="true", step="dev", execution=1,
                   egress_profile=_profile(), inject_proxy=True)
    container = _container(ManifestRenderer().job(
        _identity(), _settings(), spec))
    env = {item["name"]: item["value"] for item in container["env"]}
    url = "http://fk-proxy-abc.fabriek.svc:8080"
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        assert env[key] == url
    for key in ("NO_PROXY", "no_proxy"):
        assert env[key] == "localhost,127.0.0.1,::1,.svc,.cluster.local"


def test_provision_job_injects_proxy_and_keeps_the_profile_label():
    spec = JobSpec(role="provision", command="true", execution=1,
                   egress_profile=_profile(), inject_proxy=True,
                   labels={"fabriek.io/profile": "work"})
    job = ManifestRenderer().job(_identity(), _settings(), spec)
    env = {item["name"]: item["value"]
           for item in _container(job)["env"]}
    assert "HTTP_PROXY" in env
    assert job["metadata"]["labels"]["fabriek.io/profile"] == "work"


def test_deny_job_has_no_proxy_env_but_keeps_the_run_profile_label():
    from fabriek_kubernetes.egress.profiles import EgressProfile
    deny = EgressProfile(name="deny", targets=(), proxy_image=None,
                         proxy_port=8080, digest="")
    spec = JobSpec(role="step", command="true", step="dev", execution=1,
                   egress_profile=deny, inject_proxy=False,
                   labels={"fabriek.io/profile": "work"})
    job = ManifestRenderer().job(_identity(), _settings(), spec)
    container = _container(job)
    assert "env" not in container
    assert job["metadata"]["labels"]["fabriek.io/profile"] == "work"


def test_no_target_profile_adds_no_proxy_egress_rule():
    from fabriek_kubernetes.egress.profiles import EgressProfile
    deny = EgressProfile(name="deny", targets=(), proxy_image=None,
                         proxy_port=8080, digest="")
    policy = ManifestRenderer().network_policy(
        _identity(), _settings(), deny)
    ports = [port for rule in policy["spec"]["egress"]
             for port in rule.get("ports", [])]
    assert {"protocol": "TCP", "port": 8080} not in ports


def test_transfer_and_proxy_pods_apply_pull_secrets():
    settings = _settings_with(image_pull_secrets=["regcred"])
    renderer = ManifestRenderer()
    transfer = renderer.transfer_pod(_identity(), settings, "seed")
    assert transfer["spec"]["imagePullSecrets"] == [{"name": "regcred"}]
    deployment = renderer.proxy_deployment(_profile(), settings, _identity())
    assert deployment["spec"]["template"]["spec"]["imagePullSecrets"] == [
        {"name": "regcred"}]

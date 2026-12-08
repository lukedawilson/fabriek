"""Unit-15: pure manifest rendering and restricted pod security."""

from __future__ import annotations

from fabriek.plugin import BackendOpenRequest

from fabriek_kubernetes.identity import ResourceIdentity
from fabriek_kubernetes.manifests import JobSpec, ManifestRenderer
from fabriek_kubernetes.settings import KubernetesSettings
from fabriek_kubernetes.workspace.policy import MountDeclaration

_IMAGE = "ghcr.io/example/step@sha256:" + "a" * 64
_TRANSFER = "ghcr.io/example/transfer@sha256:" + "b" * 64


def _settings(**overrides):
    base = dict(kubeconfig_path="/tmp/k", namespace="fabriek",
                service_account="runner", image=_IMAGE,
                transfer_image=_TRANSFER, storage_class="standard")
    base.update(overrides)
    return KubernetesSettings(**base)


def _identity(tmp_path):
    request = BackendOpenRequest(run_id="run-1", workspace=str(tmp_path),
                                 state_dir=str(tmp_path))
    return ResourceIdentity.create(request, _settings())


def test_pvc_is_read_write_once_filesystem(tmp_path):
    manifest = ManifestRenderer().pvc(_identity(tmp_path), _settings(), "2Gi")
    assert manifest["spec"]["accessModes"] == ["ReadWriteOnce"]
    assert manifest["spec"]["volumeMode"] == "Filesystem"
    assert manifest["spec"]["storageClassName"] == "standard"


def test_secret_holds_env_but_job_never_does(tmp_path):
    renderer = ManifestRenderer()
    identity = _identity(tmp_path)
    secret = renderer.step_secret(identity, _settings(), 1, {"TOKEN": "s3cret"})
    assert secret["stringData"] == {"TOKEN": "s3cret"}
    spec = JobSpec(command="echo hi", step="dev", execution=1, role="step",
                   env={"TOKEN": "s3cret"},
                   env_secret=secret["metadata"]["name"])
    job = renderer.job(identity, _settings(), spec)
    rendered = repr(job)
    assert "s3cret" not in rendered
    container = job["spec"]["template"]["spec"]["containers"][0]
    assert container["envFrom"] == [{"secretRef": {"name": secret["metadata"]["name"]}}]


def test_job_disables_retries_and_sets_a_deadline(tmp_path):
    spec = JobSpec(command="true", step="dev", execution=1, role="step",
                   timeout_seconds=30)
    job = ManifestRenderer().job(_identity(tmp_path), _settings(), spec)
    assert job["spec"]["backoffLimit"] == 0
    assert job["spec"]["completions"] == 1
    assert job["spec"]["parallelism"] == 1
    assert job["spec"]["activeDeadlineSeconds"] == 30


def test_no_declaration_job_mounts_nothing(tmp_path):
    spec = JobSpec(command="true", step="dev", execution=1, role="step")
    job = ManifestRenderer().job(_identity(tmp_path), _settings(), spec,
                                 "claim")
    pod = job["spec"]["template"]["spec"]
    container = pod["containers"][0]
    assert "volumeMounts" not in container
    assert "volumes" not in pod


def test_declared_read_only_mount_renders_read_only(tmp_path):
    spec = JobSpec(command="true", step="review", execution=1, role="step",
                   mounts=(MountDeclaration(path="src", mode="ro"),))
    job = ManifestRenderer().job(_identity(tmp_path), _settings(), spec, "claim")
    mount = job["spec"]["template"]["spec"]["containers"][0]["volumeMounts"][0]
    assert mount["subPath"] == "src"
    assert mount["readOnly"] is True


def test_pods_are_hardened(tmp_path):
    spec = JobSpec(command="true", step="dev", execution=1, role="step")
    job = ManifestRenderer().job(_identity(tmp_path), _settings(), spec)
    pod = job["spec"]["template"]["spec"]
    assert pod["automountServiceAccountToken"] is False
    assert pod["securityContext"]["runAsNonRoot"] is True
    assert pod["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"
    container = pod["containers"][0]
    assert container["securityContext"]["allowPrivilegeEscalation"] is False
    assert container["securityContext"]["capabilities"]["drop"] == ["ALL"]


def test_transfer_pod_mounts_the_claim_and_carries_no_token(tmp_path):
    pod = ManifestRenderer().transfer_pod(_identity(tmp_path), _settings(), "claim")
    assert pod["spec"]["automountServiceAccountToken"] is False
    volumes = pod["spec"]["volumes"]
    assert volumes[0]["persistentVolumeClaim"]["claimName"] == "claim"


def test_transfer_pod_carries_image_pull_secrets(tmp_path):
    settings = _settings(image_pull_secrets=("regcred",))
    pod = ManifestRenderer().transfer_pod(
        ResourceIdentity.create(
            BackendOpenRequest(run_id="run-1", workspace=str(tmp_path),
                               state_dir=str(tmp_path)), settings),
        settings, "claim")
    assert pod["spec"]["imagePullSecrets"] == [{"name": "regcred"}]


def _profile():
    from fabriek_kubernetes.egress.profiles import EgressProfile, profile_digest
    from fabriek_kubernetes.egress.profiles import EgressTarget
    targets = (EgressTarget(host="example.com", port=443),)
    return EgressProfile(name="internet", targets=targets,
                         digest=profile_digest("internet", targets),
                         proxy_image="p@sha256:" + "c" * 64, proxy_port=8443)


def test_step_and_provision_jobs_get_explicit_proxy_env_after_env_from(tmp_path):
    profile = _profile()
    for role in ("step", "provision"):
        spec = JobSpec(command="true", step="dev", execution=1, role=role,
                       env={"TOKEN": "x"}, env_secret="secret",
                       egress_profile=profile)
        job = ManifestRenderer().job(_identity(tmp_path), _settings(), spec)
        container = job["spec"]["template"]["spec"]["containers"][0]
        assert container["envFrom"] == [{"secretRef": {"name": "secret"}}]
        values = {item["name"]: item["value"] for item in container["env"]}
        url = f"http://fk-proxy-{profile.label_value[:12]}:8443"
        assert values["HTTP_PROXY"] == url
        assert values["HTTPS_PROXY"] == url
        assert values["http_proxy"] == url
        assert values["https_proxy"] == url
        assert values["NO_PROXY"] == "127.0.0.1,localhost,.svc,.cluster.local"
        assert values["no_proxy"] == values["NO_PROXY"]


def test_plugin_proxy_env_overrides_a_caller_supplied_key(tmp_path):
    profile = _profile()
    spec = JobSpec(
        command="true", step="dev", execution=1, role="step",
        env={"HTTP_PROXY": "http://caller:3128",
             "https_proxy": "http://caller:3128"},
        env_secret="secret", egress_profile=profile)
    job = ManifestRenderer().job(_identity(tmp_path), _settings(), spec)
    container = job["spec"]["template"]["spec"]["containers"][0]
    values = {item["name"]: item["value"] for item in container["env"]}
    url = f"http://fk-proxy-{profile.label_value[:12]}:8443"
    assert values["HTTP_PROXY"] == url
    assert values["https_proxy"] == url
    assert "http://caller:3128" not in values.values()


def test_no_profile_means_no_proxy_env(tmp_path):
    spec = JobSpec(command="true", step="dev", execution=1, role="step")
    job = ManifestRenderer().job(_identity(tmp_path), _settings(), spec)
    container = job["spec"]["template"]["spec"]["containers"][0]
    assert "env" not in container


def test_proxy_network_policy_excludes_internal_and_transition_ranges(tmp_path):
    profile = _profile()
    manifest = ManifestRenderer().proxy_network_policy(
        profile, _settings())
    egress = manifest["spec"]["egress"]
    assert egress[0]["ports"][0] == {"protocol": "UDP", "port": 53}
    ipv4 = egress[1]["to"][0]["ipBlock"]
    ipv6 = egress[2]["to"][0]["ipBlock"]
    assert ipv4["cidr"] == "0.0.0.0/0"
    for cidr in ("10.0.0.0/8", "127.0.0.0/8", "169.254.0.0/16",
                 "224.0.0.0/4", "240.0.0.0/4"):
        assert cidr in ipv4["except"]
    assert ipv6["cidr"] == "::/0"
    for cidr in ("::1/128", "64:ff9b::/96", "2002::/16", "fc00::/7",
                 "ff00::/8"):
        assert cidr in ipv6["except"]
    assert manifest["spec"]["podSelector"]["matchLabels"][
        "fabriek.io/profile"] == profile.label_value

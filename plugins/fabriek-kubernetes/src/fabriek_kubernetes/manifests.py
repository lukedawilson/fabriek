"""Pure Kubernetes manifest renderers.

Every renderer is a pure function of typed inputs: no clock reads, no
environment reads, no API calls. The same inputs always produce byte-identical
manifests. Job pods mount only the workspace paths their step declares; there
is no implicit PVC root mount. Operator-configured labels are applied to every
rendered resource, and container resources are always declared so a pod never
runs without a request or limit.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from types import MappingProxyType

from fabriek.plugin import BackendConfigurationError

from .identity import ResourceIdentity, normalize
from .security import container_security_context, pod_security_context
from .settings import KubernetesSettings

_API_VERSION = "batch/v1"
_PROXY_POLICY_PATH = "/etc/fabriek-proxy/policy.json"
_PROXY_EVENTS_PATH = "/var/run/fabriek-proxy/events.jsonl"
_PROXY_COMMAND = ("python3", "-m", "fabriek.core.execution.egress_proxy")
_NO_PROXY = "localhost,127.0.0.1,::1,.svc,.cluster.local"

def _small_resources() -> dict:
    """Short-lived transfer pods and proxies keep a smaller fixed footprint."""
    return {
        "requests": {"cpu": "100m", "memory": "128Mi"},
        "limits": {"cpu": "500m", "memory": "256Mi"},
    }


def _merge_labels(identity: ResourceIdentity, role: str,
                  settings: KubernetesSettings, *, step: str = "",
                  execution: int = 0,
                  extra: Mapping[str, str] | None = None
                  ) -> Mapping[str, str]:
    labels = dict(identity.labels(role, step=step, execution=execution))
    for source in (settings.labels or {}, extra or {}):
        for key, value in source.items():
            if key in labels:
                continue
            labels[key] = normalize(str(value))
    return MappingProxyType(labels)


def _meta(identity: ResourceIdentity, settings: KubernetesSettings, name: str,
          role: str, *, step: str = "", execution: int = 0,
          extra: Mapping[str, str] | None = None) -> Mapping[str, object]:
    return {
        "name": name,
        "namespace": identity.namespace,
        "labels": dict(_merge_labels(identity, role, settings, step=step,
                                     execution=execution, extra=extra)),
    }


def _container_resources(settings: KubernetesSettings) -> Mapping[str, object]:
    resources = settings.resources
    requests = {"cpu": resources.cpu_request,
                "memory": resources.memory_request}
    limits = {"cpu": resources.cpu_limit, "memory": resources.memory_limit}
    if resources.ephemeral_storage_request:
        requests["ephemeral-storage"] = resources.ephemeral_storage_request
    if resources.ephemeral_storage_limit:
        limits["ephemeral-storage"] = resources.ephemeral_storage_limit
    return MappingProxyType({"requests": requests, "limits": limits})


def _volume_mounts(spec, settings: KubernetesSettings) -> list[dict]:
    mounts: list[dict] = []
    for declaration in getattr(spec, "mounts", ()) or ():
        rel = declaration.path.strip("/")
        target = f"{settings.workspace_mount_path.rstrip('/')}/{rel}" \
            if rel not in ("", ".") else settings.workspace_mount_path
        mount = {"name": "workspace", "mountPath": target,
                 "readOnly": declaration.mode != "rw"}
        if rel not in ("", "."):
            mount["subPath"] = rel
        mounts.append(mount)
    return mounts


class ManifestRenderer:
    def pvc(self, identity: ResourceIdentity, settings: KubernetesSettings,
            size: str) -> Mapping[str, object]:
        return MappingProxyType({
            "apiVersion": "v1",
            "kind": "PersistentVolumeClaim",
            "metadata": dict(_meta(identity, settings, identity.name("pvc"),
                                   "pvc")),
            "spec": {
                "accessModes": ["ReadWriteOnce"],
                "volumeMode": "Filesystem",
                "storageClassName": settings.storage_class,
                "resources": {"requests": {"storage": size}},
            },
        })

    def step_secret(self, identity: ResourceIdentity,
                    settings: KubernetesSettings, execution: int,
                    env: Mapping[str, str]) -> Mapping[str, object]:
        import base64
        data = {
            key: base64.b64encode(str(value).encode("utf-8")).decode("ascii")
            for key, value in env.items()
        }
        return MappingProxyType({
            "apiVersion": "v1",
            "kind": "Secret",
            "type": "Opaque",
            "metadata": dict(_meta(
                identity, settings, identity.name("secret", execution=execution),
                "secret", execution=execution)),
            "data": data,
        })

    def pod(self, identity: ResourceIdentity, settings: KubernetesSettings,
            name: str, role: str, *, command: list[str] | None = None,
            mounts=(), env_secret: str | None = None,
            restart_policy: str = "Never",
            service_account: str | None = None,
            labels: Mapping[str, str] | None = None) -> Mapping[str, object]:
        container: dict[str, object] = {
            "name": "step",
            "image": settings.image,
            "imagePullPolicy": "IfNotPresent",
            "securityContext": dict(container_security_context()),
            "resources": dict(_container_resources(settings)),
            "volumeMounts": _volume_mounts(
                type("S", (), {"mounts": mounts})(), settings),
        }
        if command is not None:
            container["command"] = command
        if env_secret:
            container["envFrom"] = [{"secretRef": {"name": env_secret}}]
        pod_spec: dict[str, object] = {
            "restartPolicy": restart_policy,
            "securityContext": dict(pod_security_context()),
            "automountServiceAccountToken": False,
            "serviceAccountName": service_account or settings.service_account,
            "containers": [container],
            "volumes": [{
                "name": "workspace",
                "persistentVolumeClaim": {
                    "claimName": identity.name("pvc")},
            }],
        }
        if settings.image_pull_secrets:
            pod_spec["imagePullSecrets"] = [
                {"name": name} for name in settings.image_pull_secrets]
        return MappingProxyType({
            "apiVersion": "v1",
            "kind": "Pod",
            "metadata": dict(_meta(identity, settings, name, role,
                                   extra=labels)),
            "spec": pod_spec,
        })

    def job(self, identity: ResourceIdentity, settings: KubernetesSettings,
            spec) -> Mapping[str, object]:
        name = identity.name(spec.role, step=spec.step or "",
                             execution=spec.execution)
        role = spec.role
        container: dict[str, object] = {
            "name": "step",
            "image": settings.image,
            "imagePullPolicy": "IfNotPresent",
            "securityContext": dict(container_security_context()),
            "resources": dict(_container_resources(settings)),
            "command": ["/bin/sh"],
            "args": ["-c", spec.command],
            "volumeMounts": _volume_mounts(spec, settings),
        }
        if spec.env:
            container["envFrom"] = [{"secretRef": {
                "name": identity.name("secret", execution=spec.execution)}}]
        profile = spec.egress_profile
        if getattr(spec, "inject_proxy", False) and profile is not None:
            url = (f"http://fk-proxy-{profile.digest}."
                   f"{identity.namespace}.svc:{profile.proxy_port}")
            container["env"] = [
                {"name": name, "value": value}
                for name, value in (
                    ("HTTP_PROXY", url), ("HTTPS_PROXY", url),
                    ("http_proxy", url), ("https_proxy", url),
                    ("NO_PROXY", _NO_PROXY), ("no_proxy", _NO_PROXY))
            ]
        if getattr(spec, "cwd", ""):
            container["workingDir"] = spec.cwd
        active_deadline = int(spec.timeout_seconds
                              or settings.timeouts.job_seconds)
        pod_spec: dict[str, object] = {
            "restartPolicy": "Never",
            "securityContext": dict(pod_security_context()),
            "automountServiceAccountToken": False,
            "serviceAccountName": settings.service_account,
            "containers": [container],
        }
        if container.get("volumeMounts"):
            pod_spec["volumes"] = [{
                "name": "workspace",
                "persistentVolumeClaim": {
                    "claimName": identity.name("pvc")},
            }]
        if settings.image_pull_secrets:
            pod_spec["imagePullSecrets"] = [
                {"name": name} for name in settings.image_pull_secrets]
        extra = dict(spec.labels or {})
        template_labels = dict(_merge_labels(
            identity, role, settings, step=spec.step or "",
            execution=spec.execution, extra=extra))
        job_spec: dict[str, object] = {
            "backoffLimit": 0,
            "completions": 1,
            "parallelism": 1,
            "template": {
                "metadata": {"labels": template_labels},
                "spec": pod_spec,
            },
        }
        job_spec["activeDeadlineSeconds"] = max(1, active_deadline)
        return MappingProxyType({
            "apiVersion": _API_VERSION,
            "kind": "Job",
            "metadata": {
                "name": name,
                "namespace": identity.namespace,
                "labels": dict(_merge_labels(
                    identity, role, settings, step=spec.step or "",
                    execution=spec.execution, extra=extra)),
            },
            "spec": job_spec,
        })

    def transfer_pod(self, identity: ResourceIdentity,
                     settings: KubernetesSettings,
                     operation: str) -> Mapping[str, object]:
        name = identity.name("transfer", step=operation)
        return MappingProxyType({
            "apiVersion": "v1",
            "kind": "Pod",
            "metadata": dict(_meta(identity, settings, name, "transfer",
                                   step=operation)),
            "spec": {
                "restartPolicy": "Never",
                "securityContext": dict(pod_security_context()),
                "automountServiceAccountToken": False,
                "serviceAccountName": settings.service_account,
                "containers": [{
                    "name": "transfer",
                    "image": settings.transfer_image,
                    "imagePullPolicy": "IfNotPresent",
                    "command": ["sh", "-c",
                                "trap 'exit 0' TERM; sleep 3600 & wait"],
                    "securityContext": dict(container_security_context()),
                    "resources": _small_resources(),
                    "volumeMounts": [{
                        "name": "workspace",
                        "mountPath": settings.workspace_mount_path,
                    }],
                }],
                "volumes": [{
                    "name": "workspace",
                    "persistentVolumeClaim": {
                        "claimName": identity.name("pvc")},
                }],
                **({"imagePullSecrets": [
                    {"name": name} for name in settings.image_pull_secrets]}
                   if settings.image_pull_secrets else {}),
            },
        })

    def network_policy(self, identity: ResourceIdentity,
                       settings: KubernetesSettings, profile) -> Mapping[str, object]:
        egress: list[dict] = [
            {
                "to": [{
                    "namespaceSelector": {
                        "matchLabels": {
                            "kubernetes.io/metadata.name": "kube-system"}},
                }],
                "ports": [
                    {"protocol": "UDP", "port": 53},
                    {"protocol": "TCP", "port": 53},
                ],
            },
        ]
        if profile is not None and profile.requires_proxy:
            egress.append({
                "to": [{"podSelector": {"matchLabels": {
                    "fabriek.io/role": "egress-proxy",
                    "fabriek.io/profile": profile.digest}}}],
                "ports": [{"protocol": "TCP", "port": profile.proxy_port}],
            })
        return MappingProxyType({
            "apiVersion": "networking.k8s.io/v1",
            "kind": "NetworkPolicy",
            "metadata": dict(_meta(identity, settings,
                                   identity.name("netpol"),
                                   "network-policy")),
            "spec": {
                "podSelector": {"matchLabels": {
                    "fabriek.io/run": identity.labels("x")["fabriek.io/run"],
                    "fabriek.io/session":
                        identity.labels("x")["fabriek.io/session"],
                }},
                "policyTypes": ["Ingress", "Egress"],
                "ingress": [],
                "egress": egress,
            },
        })

    def _profile_labels(self, profile, settings: KubernetesSettings,
                        extra: Mapping[str, str] | None = None
                        ) -> Mapping[str, str]:
        labels = {
            "fabriek.io/role": "egress-proxy",
            "fabriek.io/profile": profile.digest,
            "fabriek.io/profile-name": profile.name,
        }
        for source in (settings.labels or {}, extra or {}):
            for key, value in source.items():
                if key in labels:
                    continue
                labels[key] = normalize(str(value))
        return MappingProxyType(labels)

    def proxy_deployment(self, profile, settings: KubernetesSettings,
                         identity: ResourceIdentity) -> Mapping[str, object]:
        name = f"fk-proxy-{profile.digest}"
        if not profile.proxy_image:
            raise BackendConfigurationError(
                f"egress profile {profile.name!r} has no 'proxy_image'")
        selector = {"fabriek.io/role": "egress-proxy",
                    "fabriek.io/profile": profile.digest}
        pod_spec: dict[str, object] = {
            "securityContext": dict(pod_security_context()),
            "automountServiceAccountToken": False,
            "containers": [{
                "name": "proxy",
                "image": profile.proxy_image,
                "imagePullPolicy": "IfNotPresent",
                "command": list(_PROXY_COMMAND),
                "args": [
                    "--policy-file", _PROXY_POLICY_PATH,
                    "--events", _PROXY_EVENTS_PATH,
                    "--host", "0.0.0.0",
                    "--port", str(profile.proxy_port),
                ],
                "securityContext": dict(container_security_context()),
                "resources": _small_resources(),
                "ports": [{"containerPort": profile.proxy_port}],
                "volumeMounts": [
                    {"name": "proxy-policy",
                     "mountPath": "/etc/fabriek-proxy", "readOnly": True},
                    {"name": "proxy-events",
                     "mountPath": "/var/run/fabriek-proxy"},
                ],
                "readinessProbe": {
                    "tcpSocket": {"port": profile.proxy_port}},
            }],
            "volumes": [
                {"name": "proxy-policy",
                 "configMap": {"name": name}},
                {"name": "proxy-events", "emptyDir": {}},
            ],
        }
        if settings.image_pull_secrets:
            pod_spec["imagePullSecrets"] = [
                {"name": name} for name in settings.image_pull_secrets]
        return MappingProxyType({
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": {
                "name": name,
                "namespace": identity.namespace,
                "labels": dict(self._profile_labels(profile, settings)),
            },
            "spec": {
                "replicas": 1,
                "selector": {"matchLabels": selector},
                "template": {
                    "metadata": {"labels": dict(self._profile_labels(
                        profile, settings))},
                    "spec": pod_spec,
                },
            },
        })

    def proxy_network_policy(self, profile, settings: KubernetesSettings,
                             identity: ResourceIdentity
                             ) -> Mapping[str, object]:
        name = f"fk-proxy-{profile.digest}"
        selector = {"fabriek.io/role": "egress-proxy",
                    "fabriek.io/profile": profile.digest}
        return MappingProxyType({
            "apiVersion": "networking.k8s.io/v1",
            "kind": "NetworkPolicy",
            "metadata": {
                "name": name,
                "namespace": identity.namespace,
                "labels": dict(self._profile_labels(profile, settings)),
            },
            "spec": {
                "podSelector": {"matchLabels": selector},
                "policyTypes": ["Ingress"],
                "ingress": [{
                    "from": [{
                        "namespaceSelector": {"matchLabels": {
                            "kubernetes.io/metadata.name":
                                identity.namespace}},
                    }],
                    "ports": [{"protocol": "TCP",
                               "port": profile.proxy_port}],
                }],
            },
        })

    def proxy_service(self, profile, settings: KubernetesSettings,
                      identity: ResourceIdentity):
        name = f"fk-proxy-{profile.digest}"
        return MappingProxyType({
            "apiVersion": "v1",
            "kind": "Service",
            "metadata": {
                "name": name,
                "namespace": identity.namespace,
                "labels": dict(self._profile_labels(profile, settings)),
            },
            "spec": {
                "selector": {"fabriek.io/role": "egress-proxy",
                             "fabriek.io/profile": profile.digest},
                "ports": [{"port": profile.proxy_port,
                           "targetPort": profile.proxy_port}],
            },
        })

    def proxy_config_map(self, profile, settings: KubernetesSettings,
                         identity: ResourceIdentity):
        name = f"fk-proxy-{profile.digest}"
        return MappingProxyType({
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {
                "name": name,
                "namespace": identity.namespace,
                "labels": dict(self._profile_labels(profile, settings)),
            },
            "data": {
                "policy.json": json.dumps(profile.render_policy(),
                                          sort_keys=True),
            },
        })

"""Pure Kubernetes manifest renderers.

Every renderer maps typed inputs to a plain manifest; the same inputs produce a
byte-identical result. No renderer reads the clock, the environment, or a
cluster. Only declared workspace mounts are rendered: there is no implicit PVC
root mount, and a step with no declaration mounts nothing.
"""

from __future__ import annotations

import json
import posixpath
from collections.abc import Mapping
from dataclasses import dataclass, field

from .egress.profiles import EgressProfile
from .identity import ResourceIdentity
from .security import container_security_context, pod_security_context
from .settings import KubernetesSettings
from .workspace.policy import MountDeclaration

#: The proxy reads its policy from the mounted ConfigMap key.
POLICY_KEY = "policy.json"
POLICY_MOUNT_PATH = "/etc/fabriek-egress"
EVENTS_DIR = "/var/run/fabriek"
NO_PROXY_HOSTS = "127.0.0.1,localhost,.svc,.cluster.local"

_IPV4_INTERNAL = (
    "0.0.0.0/8",
    "10.0.0.0/8",
    "100.64.0.0/10",
    "127.0.0.0/8",
    "169.254.0.0/16",
    "172.16.0.0/12",
    "192.0.0.0/24",
    "192.88.99.0/24",
    "192.168.0.0/16",
    "224.0.0.0/4",
    "240.0.0.0/4",
)
_IPV6_INTERNAL = (
    "::/128",
    "::1/128",
    "::ffff:0:0/96",
    "64:ff9b::/96",
    "100::/64",
    "2001::/32",
    "2002::/16",
    "fc00::/7",
    "fe80::/10",
    "ff00::/8",
)


@dataclass(frozen=True)
class JobSpec:
    command: str
    step: str | None
    execution: int
    role: str
    mounts: tuple[MountDeclaration, ...] = ()
    env: Mapping[str, str] = field(default_factory=dict)
    cwd: str | None = None
    timeout_seconds: float | None = None
    env_secret: str | None = None
    step_label: str = ""
    egress_profile: EgressProfile | None = None


def _labels(identity: ResourceIdentity, role: str, *, step: str = "",
            execution: int = 0,
            extra: Mapping[str, str] | None = None) -> dict[str, str]:
    labels = identity.labels(role, step=step, execution=execution)
    if extra:
        labels.update(extra)
    return labels


def _workspace_volume(name: str, pvc_name: str) -> dict[str, object]:
    return {
        "name": name,
        "persistentVolumeClaim": {"claimName": pvc_name},
    }


def _image_pull_secrets(settings: KubernetesSettings) -> list[dict[str, str]]:
    return [{"name": name} for name in settings.image_pull_secrets]


def _resources(settings: KubernetesSettings) -> dict[str, object]:
    resources = settings.resources
    return {
        "requests": {"cpu": resources.cpu_request,
                     "memory": resources.memory_request},
        "limits": {"cpu": resources.cpu_limit,
                   "memory": resources.memory_limit},
    }


def _proxy_name(profile: EgressProfile) -> str:
    return f"fk-proxy-{profile.label_value[:12]}"


def _proxy_value(profile: EgressProfile) -> str:
    return f"http://{_proxy_name(profile)}:{profile.proxy_port}"


def proxy_env(profile: EgressProfile) -> list[dict[str, str]]:
    """Explicit proxy env for a step container; overrides any secret keys."""
    url = _proxy_value(profile)
    return [
        {"name": "HTTP_PROXY", "value": url},
        {"name": "HTTPS_PROXY", "value": url},
        {"name": "http_proxy", "value": url},
        {"name": "https_proxy", "value": url},
        {"name": "NO_PROXY", "value": NO_PROXY_HOSTS},
        {"name": "no_proxy", "value": NO_PROXY_HOSTS},
    ]


def _proxy_policy(profile: EgressProfile) -> dict[str, object]:
    return {
        "class": "allowlist",
        "targets": [{"host": target.host,
                     "port": target.port if target.port is not None else 443}
                    for target in profile.targets],
    }


def _internal_egress() -> list[dict[str, object]]:
    return [
        {"to": [{"ipBlock": {
            "cidr": "0.0.0.0/0", "except": list(_IPV4_INTERNAL)}}]},
        {"to": [{"ipBlock": {
            "cidr": "::/0", "except": list(_IPV6_INTERNAL)}}]},
    ]


class ManifestRenderer:
    """Render every resource family the plugin creates."""

    def pvc(self, identity: ResourceIdentity, settings: KubernetesSettings,
            size: str) -> Mapping[str, object]:
        return {
            "apiVersion": "v1",
            "kind": "PersistentVolumeClaim",
            "metadata": {
                "name": identity.name("pvc"),
                "namespace": settings.namespace,
                "labels": _labels(identity, "pvc", extra=settings.labels),
            },
            "spec": {
                "accessModes": ["ReadWriteOnce"],
                "volumeMode": "Filesystem",
                "storageClassName": settings.storage_class,
                "resources": {"requests": {"storage": size}},
            },
        }

    def step_secret(self, identity: ResourceIdentity,
                    settings: KubernetesSettings, execution: int,
                    env: Mapping[str, str]) -> Mapping[str, object]:
        return {
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": {
                "name": identity.name("secret", execution=execution),
                "namespace": settings.namespace,
                "labels": _labels(identity, "secret", execution=execution,
                                   extra=settings.labels),
            },
            "type": "Opaque",
            "stringData": dict(env),
        }

    def _volume_mounts(
            self, settings: KubernetesSettings,
            mounts: tuple[MountDeclaration, ...]) -> list[dict[str, object]]:
        rendered: list[dict[str, object]] = []
        for mount in mounts:
            if mount.path in ("", "."):
                rendered.append({
                    "name": "workspace",
                    "mountPath": settings.workspace_mount_path,
                    "readOnly": mount.mode == "ro",
                })
                continue
            rendered.append({
                "name": "workspace",
                "mountPath": posixpath.join(
                    settings.workspace_mount_path, mount.path),
                "subPath": mount.path,
                "readOnly": mount.mode == "ro",
            })
        return rendered

    def job(self, identity: ResourceIdentity,
            settings: KubernetesSettings, spec: JobSpec,
            pvc_name: str | None = None) -> Mapping[str, object]:
        labels = _labels(identity, spec.role, step=spec.step_label,
                         execution=spec.execution, extra=settings.labels)
        container: dict[str, object] = {
            "name": spec.role,
            "image": settings.image,
            "imagePullPolicy": "IfNotPresent",
            "command": ["/bin/sh", "-c"],
            "args": [spec.command],
            "securityContext": container_security_context(),
            "resources": _resources(settings),
        }
        if spec.env_secret:
            container["envFrom"] = [{"secretRef": {"name": spec.env_secret}}]
        if spec.egress_profile is not None:
            container["env"] = proxy_env(spec.egress_profile)
        if spec.cwd:
            container["workingDir"] = spec.cwd
        volume_mounts = self._volume_mounts(settings, spec.mounts)
        if volume_mounts:
            container["volumeMounts"] = volume_mounts
        pod_spec: dict[str, object] = {
            "restartPolicy": "Never",
            "serviceAccountName": settings.service_account,
            "automountServiceAccountToken": False,
            "securityContext": pod_security_context(),
            "containers": [container],
        }
        if settings.image_pull_secrets:
            pod_spec["imagePullSecrets"] = _image_pull_secrets(settings)
        if volume_mounts and pvc_name:
            pod_spec["volumes"] = [_workspace_volume("workspace", pvc_name)]
        if spec.timeout_seconds is not None:
            deadline = max(1, int(spec.timeout_seconds))
        else:
            deadline = max(1, int(settings.timeouts.job_seconds))
        return {
            "apiVersion": "batch/v1",
            "kind": "Job",
            "metadata": {
                "name": identity.name(spec.role, step=spec.step_label,
                                      execution=spec.execution),
                "namespace": settings.namespace,
                "labels": labels,
            },
            "spec": {
                "backoffLimit": 0,
                "completions": 1,
                "parallelism": 1,
                "activeDeadlineSeconds": deadline,
                "template": {
                    "metadata": {"labels": labels},
                    "spec": pod_spec,
                },
            },
        }

    def transfer_pod(self, identity: ResourceIdentity,
                     settings: KubernetesSettings, pvc_name: str,
                     name: str | None = None) -> Mapping[str, object]:
        labels = _labels(identity, "transfer", extra=settings.labels)
        spec: dict[str, object] = {
            "restartPolicy": "Never",
            "serviceAccountName": settings.service_account,
            "automountServiceAccountToken": False,
            "securityContext": pod_security_context(),
            "containers": [{
                "name": "transfer",
                "image": settings.transfer_image,
                "imagePullPolicy": "IfNotPresent",
                "command": ["/bin/sh", "-c"],
                "args": ["sleep 3600"],
                "securityContext": container_security_context(),
                "volumeMounts": [{
                    "name": "workspace",
                    "mountPath": settings.workspace_mount_path,
                }],
            }],
            "volumes": [_workspace_volume("workspace", pvc_name)],
        }
        if settings.image_pull_secrets:
            spec["imagePullSecrets"] = _image_pull_secrets(settings)
        return {
            "apiVersion": "v1",
            "kind": "Pod",
            "metadata": {
                "name": name or identity.name("transfer"),
                "namespace": settings.namespace,
                "labels": labels,
            },
            "spec": spec,
        }

    def network_policy(self, identity: ResourceIdentity,
                       settings: KubernetesSettings,
                       profile: EgressProfile | None) -> Mapping[str, object]:
        egress: list[dict[str, object]] = [{
            "to": [{
                "namespaceSelector": {
                    "matchLabels": {"kubernetes.io/metadata.name": "kube-system"}
                },
                "podSelector": {"matchLabels": {"k8s-app": "kube-dns"}},
            }],
            "ports": [
                {"protocol": "UDP", "port": 53},
                {"protocol": "TCP", "port": 53},
            ],
        }]
        if profile is not None and profile.name != "deny":
            egress.append({
                "to": [{
                    "podSelector": {
                        "matchLabels": {
                            "fabriek.io/role": "egress-proxy",
                            "fabriek.io/profile": profile.label_value,
                        }
                    }
                }],
                "ports": [{"protocol": "TCP", "port": profile.proxy_port}],
            })
        return {
            "apiVersion": "networking.k8s.io/v1",
            "kind": "NetworkPolicy",
            "metadata": {
                "name": identity.name("netpol"),
                "namespace": settings.namespace,
                "labels": _labels(identity, "network-policy",
                                   extra=settings.labels),
            },
            "spec": {
                "podSelector": {"matchLabels": {
                    "fabriek.io/run": identity.run,
                    "fabriek.io/session": identity.session,
                }},
                "policyTypes": ["Ingress", "Egress"],
                "ingress": [],
                "egress": egress,
            },
        }

    def proxy_config_map(self, profile: EgressProfile,
                         settings: KubernetesSettings) -> Mapping[str, object]:
        return {
            "apiVersion": "v1",
            "kind": "ConfigMap",
            "metadata": {
                "name": _proxy_name(profile),
                "namespace": settings.namespace,
                "labels": {"fabriek.io/role": "egress-proxy",
                           "fabriek.io/profile": profile.label_value},
            },
            "data": {
                POLICY_KEY: json.dumps(_proxy_policy(profile), sort_keys=True),
                "profile": profile.name,
            },
        }

    def proxy_service(self, profile: EgressProfile,
                      settings: KubernetesSettings) -> Mapping[str, object]:
        return {
            "apiVersion": "v1",
            "kind": "Service",
            "metadata": {
                "name": _proxy_name(profile),
                "namespace": settings.namespace,
                "labels": {"fabriek.io/role": "egress-proxy",
                           "fabriek.io/profile": profile.label_value},
            },
            "spec": {
                "selector": {"fabriek.io/role": "egress-proxy",
                             "fabriek.io/profile": profile.label_value},
                "ports": [{"port": profile.proxy_port,
                           "targetPort": profile.proxy_port}],
            },
        }

    def proxy_deployment(self, profile: EgressProfile,
                         settings: KubernetesSettings) -> Mapping[str, object]:
        labels = {"fabriek.io/role": "egress-proxy",
                  "fabriek.io/profile": profile.label_value}
        config_map = _proxy_name(profile)
        image = profile.proxy_image
        container: dict[str, object] = {
            "name": "proxy",
            "image": image,
            "imagePullPolicy": "IfNotPresent",
            "command": ["/bin/sh", "-c"],
            "args": [
                "exec python3 -m fabriek.core.execution.egress_proxy "
                '--policy "$FABRIEK_EGRESS_POLICY" '
                f"--events {EVENTS_DIR}/events.jsonl "
                '--host 0.0.0.0 --port "$PROXY_PORT"'
            ],
            "securityContext": container_security_context(),
            "ports": [{"containerPort": profile.proxy_port}],
            "env": [
                {"name": "FABRIEK_EGRESS_POLICY",
                 "valueFrom": {"configMapKeyRef": {
                     "name": config_map, "key": POLICY_KEY}}},
                {"name": "PROXY_PORT", "value": str(profile.proxy_port)},
            ],
            "volumeMounts": [
                {"name": "policy", "mountPath": POLICY_MOUNT_PATH,
                 "readOnly": True},
                {"name": "runtime", "mountPath": EVENTS_DIR},
            ],
            "readinessProbe": {
                "tcpSocket": {"port": profile.proxy_port},
                "periodSeconds": 5,
                "failureThreshold": 3,
            },
        }
        pod_spec: dict[str, object] = {
            "automountServiceAccountToken": False,
            "securityContext": pod_security_context(),
            "containers": [container],
            "volumes": [
                {"name": "policy", "configMap": {"name": config_map}},
                {"name": "runtime", "emptyDir": {}},
            ],
        }
        if settings.image_pull_secrets:
            pod_spec["imagePullSecrets"] = _image_pull_secrets(settings)
        return {
            "apiVersion": "apps/v1",
            "kind": "Deployment",
            "metadata": {
                "name": config_map,
                "namespace": settings.namespace,
                "labels": labels,
            },
            "spec": {
                "replicas": 1,
                "selector": {"matchLabels": labels},
                "template": {
                    "metadata": {"labels": labels},
                    "spec": pod_spec,
                },
            },
        }

    def proxy_network_policy(self, profile: EgressProfile,
                             settings: KubernetesSettings) -> Mapping[str, object]:
        labels = {"fabriek.io/role": "egress-proxy",
                  "fabriek.io/profile": profile.label_value}
        egress: list[dict[str, object]] = [{
            "to": [{
                "namespaceSelector": {
                    "matchLabels": {"kubernetes.io/metadata.name": "kube-system"}
                },
                "podSelector": {"matchLabels": {"k8s-app": "kube-dns"}},
            }],
            "ports": [
                {"protocol": "UDP", "port": 53},
                {"protocol": "TCP", "port": 53},
            ],
        }]
        egress.extend(_internal_egress())
        return {
            "apiVersion": "networking.k8s.io/v1",
            "kind": "NetworkPolicy",
            "metadata": {
                "name": _proxy_name(profile),
                "namespace": settings.namespace,
                "labels": labels,
            },
            "spec": {
                "podSelector": {"matchLabels": labels},
                "policyTypes": ["Egress"],
                "egress": egress,
            },
        }

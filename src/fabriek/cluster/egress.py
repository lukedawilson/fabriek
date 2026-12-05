"""Cluster egress trust boundary (084).

Two responsibilities share this module because they are one contract:

* the operator profile file and the generated, trusted per-profile proxy
  stack that enforces a hostname allowlist; and
* ``RunEgress``, the API-owned per-run NetworkPolicy that scopes a run's
  step pods to its selected profile proxy (or isolates a no-profile run).

A cluster submission never supplies raw egress authority (CIDRs, IPs, raw
hostnames, ports, classes, presets, or target lists); it selects one named
operator profile and the API owns the policy object.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import re
from dataclasses import dataclass
from typing import Any, Iterable

import yaml

EGRESS_NAMESPACE = "fabriek-egress"
SYSTEM_NAMESPACE = "fabriek-system"
SANDBOX_NAMESPACE = "fabriek-sandbox"
PROXY_PORT = 3128
PROXY_SERVICE_ACCOUNT = "fabriek-egress"
PROXY_CONTAINER_NAME = "proxy"

PROXY_NAME_LABEL = "app.kubernetes.io/name"
PROXY_NAME = "fabriek-egress-proxy"
WORKER_PROXY_NAME = "fabriek-worker-egress-proxy"
WORKER_APP_NAME = "fabriek-workers"
WORKER_EGRESS_POLICY_NAME = "fabriek-worker-egress"
PROFILE_LABEL = "fabriek.io/egress-profile"
RUN_LABEL = "fabriek.io/run-id"
STEP_LABEL = "fabriek.io/step"
MANAGED_BY_LABEL = "app.kubernetes.io/managed-by"
API_MANAGER = "fabriek-api"
TARGETS_ANNOTATION = "fabriek.io/egress-targets"
PROFILE_SET_ANNOTATION = "fabriek.io/egress-profile-set"
COMPONENT_LABEL = "app.kubernetes.io/component"
PART_OF_LABEL = "app.kubernetes.io/part-of"
PART_OF = "fabriek"
EGRESS_CONFIG_NAME = "fabriek-egress-config"
WORKER_EGRESS_SERVICE = "fabriek-worker-egress"
SUBMISSION_API_SERVICE = "fabriek-submission-api"
SUBMISSION_API_PORT = 8080
KUBERNETES_API_PORT = 443

# Kernel-level hardening shared by both proxies.
_PROXY_SECURITY_CONTEXT = {
    "runAsNonRoot": True,
    "runAsUser": 1000,
    "runAsGroup": 1000,
    "allowPrivilegeEscalation": False,
    "readOnlyRootFilesystem": True,
    "capabilities": {"drop": ["ALL"]},
    "seccompProfile": {"type": "RuntimeDefault"},
}
_POD_SECURITY_CONTEXT = {
    "runAsNonRoot": True,
    "runAsUser": 1000,
    "runAsGroup": 1000,
    "seccompProfile": {"type": "RuntimeDefault"},
}

_DNS_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_HOST_RE = re.compile(
    r"^(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$")

# The private, loopback, link-local, metadata, and shared ranges the proxy's
# own L4 NetworkPolicy excludes; the proxy address filter is authoritative for
# hostnames, this is defence in depth.
_EXCEPT_V4 = (
    "0.0.0.0/8",
    "10.0.0.0/8",
    "100.64.0.0/10",
    "127.0.0.0/8",
    "169.254.0.0/16",
    "172.16.0.0/12",
    "192.0.0.0/24",
    "192.0.2.0/24",
    "192.168.0.0/16",
    "198.18.0.0/15",
    "198.51.100.0/24",
    "203.0.113.0/24",
    "224.0.0.0/4",
    "240.0.0.0/4",
)
_EXCEPT_V6 = (
    "::1/128",
    "64:ff9b::/96",
    "2001::/32",
    "2001:db8::/32",
    "2002::/16",
    "fc00::/7",
    "fe80::/10",
    "ff00::/8",
)


class EgressProfileError(ValueError):
    """An operator egress profile file is malformed."""


@dataclass(frozen=True)
class EgressProfile:
    """One operator-published profile: a name and ordered host:port targets."""

    name: str
    targets: tuple[str, ...]

    def document(self) -> dict[str, Any]:
        return {"name": self.name, "targets": list(self.targets)}

    def canonical(self) -> str:
        return json.dumps(self.document(), sort_keys=True, separators=(",", ":"))


def _validate_name(value: Any) -> str:
    if not isinstance(value, str) or not _DNS_LABEL_RE.fullmatch(value):
        raise EgressProfileError(
            f"egress profile name must be a lowercase DNS label, got {value!r}")
    return value


def _validate_target(value: Any) -> str:
    if not isinstance(value, str) or not value:
        raise EgressProfileError(
            f"egress target must be a non-empty string, got {value!r}")
    raw = value
    if "://" in raw:
        raise EgressProfileError(
            f"egress target {raw!r} must not carry a scheme")
    if "/" in raw:
        raise EgressProfileError(
            f"egress target {raw!r} must not carry a path, wildcard, or CIDR")
    if "@" in raw:
        raise EgressProfileError(
            f"egress target {raw!r} must not carry userinfo")
    if "*" in raw or "?" in raw:
        raise EgressProfileError(
            f"egress target {raw!r} must be an exact host, not a wildcard")
    if raw.count(":") != 1:
        raise EgressProfileError(
            f"egress target {raw!r} must be host:port with an explicit port")
    host, port_text = raw.rsplit(":", 1)
    if not host or not port_text.isdigit():
        raise EgressProfileError(
            f"egress target {raw!r} must be host:port with a decimal port")
    port = int(port_text)
    if not 1 <= port <= 65535:
        raise EgressProfileError(
            f"egress target {raw!r} port {port} is out of range (1-65535)")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise EgressProfileError(
            f"egress target {raw!r} is an IP literal; use a hostname")
    if not _HOST_RE.fullmatch(host):
        raise EgressProfileError(
            f"egress target {raw!r} host must be a lowercase DNS name")
    return f"{host}:{port}"


def parse_profile_document(data: Any, *, require_nonempty: bool = True
                           ) -> tuple[EgressProfile, ...]:
    """Parse the operator list-format document into profiles.

    The list shape makes duplicate names detectable instead of silently
    collapsed by a mapping. Unknown keys, empty target lists, malformed
    targets, and duplicates all fail loud.
    """
    if not isinstance(data, dict):
        raise EgressProfileError("egress profile file must be a mapping")
    unknown = set(data) - {"profiles"}
    if unknown:
        raise EgressProfileError(
            f"unknown egress profile file key(s): {sorted(unknown)}")
    raw_profiles = data.get("profiles")
    if not isinstance(raw_profiles, list):
        raise EgressProfileError("egress profile file needs a 'profiles' list")
    if not raw_profiles and require_nonempty:
        raise EgressProfileError("egress profile file must declare at least one profile")
    profiles: list[EgressProfile] = []
    seen: set[str] = set()
    for entry in raw_profiles:
        if not isinstance(entry, dict):
            raise EgressProfileError(
                f"each profile must be a mapping, got {entry!r}")
        unknown = set(entry) - {"name", "targets"}
        if unknown:
            raise EgressProfileError(
                f"unknown profile key(s): {sorted(unknown)}")
        name = _validate_name(entry.get("name"))
        if name in seen:
            raise EgressProfileError(f"duplicate egress profile name {name!r}")
        seen.add(name)
        raw_targets = entry.get("targets")
        if not isinstance(raw_targets, list) or not raw_targets:
            raise EgressProfileError(
                f"profile {name!r} must declare a non-empty target list")
        targets = tuple(_validate_target(target) for target in raw_targets)
        profiles.append(EgressProfile(name=name, targets=targets))
    return tuple(profiles)


def parse_profile_text(text: str, *, require_nonempty: bool = True
                       ) -> tuple[EgressProfile, ...]:
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise EgressProfileError(f"invalid egress profile YAML: {exc}") from exc
    return parse_profile_document(data, require_nonempty=require_nonempty)


def load_profile_file(path: str | Any, *, require_nonempty: bool = True
                      ) -> tuple[EgressProfile, ...]:
    from pathlib import Path

    return parse_profile_text(Path(path).read_text(encoding="utf-8"),
                              require_nonempty=require_nonempty)


def profile_names(profiles: Iterable[EgressProfile]) -> tuple[str, ...]:
    return tuple(profile.name for profile in profiles)


def canonical_profile_set(profiles: Iterable[EgressProfile]) -> str:
    return json.dumps([profile.document() for profile in profiles],
                      sort_keys=True, separators=(",", ":"))


def profile_set_hash(profiles: Iterable[EgressProfile]) -> str:
    return hashlib.sha256(
        canonical_profile_set(profiles).encode("utf-8")).hexdigest()


def profile_targets_hash(profile: EgressProfile) -> str:
    return hashlib.sha256(
        json.dumps(list(profile.targets), separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def run_policy_name(run_id: str) -> str:
    digest = hashlib.sha256(str(run_id).encode("utf-8")).hexdigest()[:16]
    return f"fabriek-run-{digest}"


# ---------------------------------------------------------------------------
# NetworkPolicy helpers
# ---------------------------------------------------------------------------


def dns_egress_rule() -> dict[str, Any]:
    """DNS to CoreDNS needs UDP and TCP 53."""
    return {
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
    }


def _public_egress_rule() -> dict[str, Any]:
    return {
        "to": [
            {"ipBlock": {"cidr": "0.0.0.0/0",
                         "except": list(_EXCEPT_V4)}},
            {"ipBlock": {"cidr": "::/0", "except": list(_EXCEPT_V6)}},
        ],
    }


def _labels(**extra: str) -> dict[str, str]:
    labels = {PART_OF_LABEL: PART_OF}
    labels.update(extra)
    return labels


def build_egress_config(profiles: Iterable[EgressProfile], *,
                        namespace: str = SYSTEM_NAMESPACE) -> dict[str, Any]:
    """The names-only config the API and worker read (in fabriek-system)."""
    profiles = tuple(profiles)
    return {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {
            "name": EGRESS_CONFIG_NAME,
            "namespace": namespace,
            "labels": _labels(**{"app.kubernetes.io/name": "fabriek-egress-config"}),
            "annotations": {
                PROFILE_SET_ANNOTATION: canonical_profile_set(profiles),
            },
        },
        "data": {
            "profiles": ",".join(profile_names(profiles)),
            "namespace": EGRESS_NAMESPACE,
            "hash": profile_set_hash(profiles),
        },
    }


def build_profile_configmap(profile: EgressProfile) -> dict[str, Any]:
    return {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {
            "name": f"fabriek-egress-policy-{profile.name}",
            "namespace": EGRESS_NAMESPACE,
            "labels": _labels(**{PROFILE_LABEL: profile.name}),
            "annotations": {
                TARGETS_ANNOTATION: json.dumps(
                    list(profile.targets), separators=(",", ":")),
            },
        },
        "data": {
            "policy.json": json.dumps(profile.document(),
                                     sort_keys=True, separators=(",", ":")),
        },
    }


def _proxy_container(image: str, args: list[str], *,
                     policy_mount: bool) -> dict[str, Any]:
    container: dict[str, Any] = {
        "name": PROXY_CONTAINER_NAME,
        "image": image,
        "args": args,
        "ports": [{"containerPort": PROXY_PORT, "name": "proxy"}],
        "securityContext": dict(_PROXY_SECURITY_CONTEXT),
        "resources": {"requests": {"cpu": "50m", "memory": "64Mi"},
                      "limits": {"cpu": "500m", "memory": "256Mi"}},
        "readinessProbe": {
            "exec": {"command": [
                "python", "-c",
                ("import socket; socket.create_connection("
                 "('127.0.0.1', 3128), 2).close()"),
            ]},
            "initialDelaySeconds": 1,
            "periodSeconds": 5,
            "failureThreshold": 12,
        },
    }
    if policy_mount:
        container["volumeMounts"] = [{
            "name": "policy",
            "mountPath": "/etc/fabriek",
            "readOnly": True,
        }]
    return container


def _proxy_deployment(*, name: str, namespace: str, image: str,
                      labels: dict[str, str], args: list[str],
                      annotations: dict[str, str],
                      policy_configmap: str | None) -> dict[str, Any]:
    pod_spec: dict[str, Any] = {
        "serviceAccountName": PROXY_SERVICE_ACCOUNT,
        "automountServiceAccountToken": False,
        "securityContext": dict(_POD_SECURITY_CONTEXT),
        "containers": [_proxy_container(
            image, args, policy_mount=policy_configmap is not None)],
    }
    if policy_configmap is not None:
        pod_spec["volumes"] = [{
            "name": "policy",
            "configMap": {"name": policy_configmap},
        }]
    return {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": {"name": name, "namespace": namespace, "labels": labels},
        "spec": {
            "replicas": 1,
            # Recreate, never RollingUpdate: a profile change must never leave
            # two policy versions serving the same Service.
            "strategy": {"type": "Recreate"},
            "selector": {"matchLabels": dict(labels)},
            "template": {
                "metadata": {
                    "labels": dict(labels),
                    "annotations": dict(annotations),
                },
                "spec": pod_spec,
            },
        },
    }


def build_proxy_deployment(profile: EgressProfile, image: str) -> dict[str, Any]:
    labels = _labels(**{PROXY_NAME_LABEL: PROXY_NAME,
                        PROFILE_LABEL: profile.name,
                        COMPONENT_LABEL: "egress-proxy"})
    return _proxy_deployment(
        name=f"fabriek-egress-{profile.name}", namespace=EGRESS_NAMESPACE,
        image=image, labels=labels,
        args=["python", "-m", "fabriek.engine.egress_proxy",
              "--policy-file", "/etc/fabriek/policy.json",
              "--events", "-", "--host", "0.0.0.0", "--port", str(PROXY_PORT)],
        annotations={
            TARGETS_ANNOTATION: json.dumps(
                list(profile.targets), separators=(",", ":")),
            "fabriek.io/egress-targets-hash": profile_targets_hash(profile),
        },
        policy_configmap=f"fabriek-egress-policy-{profile.name}")


def build_proxy_service(profile: EgressProfile) -> dict[str, Any]:
    labels = _labels(**{PROXY_NAME_LABEL: PROXY_NAME,
                        PROFILE_LABEL: profile.name})
    return {
        "apiVersion": "v1",
        "kind": "Service",
        "metadata": {"name": f"fabriek-egress-{profile.name}",
                     "namespace": EGRESS_NAMESPACE, "labels": labels},
        "spec": {
            "clusterIP": "None",
            "selector": dict(labels),
            "ports": [{"name": "proxy", "port": PROXY_PORT,
                       "targetPort": PROXY_PORT, "protocol": "TCP"}],
        },
    }


def build_proxy_network_policy(profile: EgressProfile) -> dict[str, Any]:
    return {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "NetworkPolicy",
        "metadata": {"name": f"fabriek-egress-{profile.name}",
                     "namespace": EGRESS_NAMESPACE,
                     "labels": _labels(**{PROFILE_LABEL: profile.name})},
        "spec": {
            "podSelector": {"matchLabels": {PROXY_NAME_LABEL: PROXY_NAME,
                                            PROFILE_LABEL: profile.name}},
            "policyTypes": ["Ingress", "Egress"],
            "ingress": [{
                "from": [{
                    "namespaceSelector": {"matchLabels": {
                        "kubernetes.io/metadata.name": SANDBOX_NAMESPACE}},
                }],
                "ports": [{"protocol": "TCP", "port": PROXY_PORT}],
            }],
            "egress": [dns_egress_rule(), _public_egress_rule()],
        },
    }


def build_worker_proxy_deployment(image: str) -> dict[str, Any]:
    labels = _labels(**{PROXY_NAME_LABEL: WORKER_PROXY_NAME,
                        COMPONENT_LABEL: "worker-egress-proxy"})
    return _proxy_deployment(
        name=WORKER_EGRESS_SERVICE, namespace=EGRESS_NAMESPACE, image=image,
        labels=labels,
        args=["python", "-m", "fabriek.engine.egress_proxy",
              "--allow-public", "--events", "-",
              "--host", "0.0.0.0", "--port", str(PROXY_PORT)],
        annotations={"fabriek.io/worker-egress": "true"},
        policy_configmap=None)


def build_worker_proxy_service() -> dict[str, Any]:
    labels = _labels(**{PROXY_NAME_LABEL: WORKER_PROXY_NAME})
    return {
        "apiVersion": "v1",
        "kind": "Service",
        "metadata": {"name": WORKER_EGRESS_SERVICE,
                     "namespace": EGRESS_NAMESPACE, "labels": labels},
        "spec": {
            "clusterIP": "None",
            "selector": dict(labels),
            "ports": [{"name": "proxy", "port": PROXY_PORT,
                       "targetPort": PROXY_PORT, "protocol": "TCP"}],
        },
    }


def build_worker_proxy_network_policy() -> dict[str, Any]:
    return {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "NetworkPolicy",
        "metadata": {"name": WORKER_EGRESS_SERVICE,
                     "namespace": EGRESS_NAMESPACE,
                     "labels": _labels(**{COMPONENT_LABEL: "worker-egress"})},
        "spec": {
            "podSelector": {"matchLabels": {PROXY_NAME_LABEL: WORKER_PROXY_NAME}},
            "policyTypes": ["Ingress", "Egress"],
            "ingress": [{
                "from": [{
                    "namespaceSelector": {"matchLabels": {
                        "kubernetes.io/metadata.name": SYSTEM_NAMESPACE}},
                    "podSelector": {"matchLabels": {
                        PROXY_NAME_LABEL: WORKER_APP_NAME}},
                }],
                "ports": [{"protocol": "TCP", "port": PROXY_PORT}],
            }],
            "egress": [dns_egress_rule(), _public_egress_rule()],
        },
    }


def build_worker_egress_network_policy(
        *, submission_api_ip: str, kubernetes_api_ip: str,
        kubernetes_endpoint_ip: str = "",
        submission_api_port: int = SUBMISSION_API_PORT,
        kubernetes_api_port: int = KUBERNETES_API_PORT) -> dict[str, Any]:
    """The fail-closed worker policy: only DNS, the two control-plane
    Services, and the worker proxy are reachable; every other egress
    (RFC1918, cluster Services, link-local, metadata) is denied."""
    egress: list[dict[str, Any]] = [dns_egress_rule()]
    # Service ClusterIP egress is not reliable on every CNI: the policy may be
    # evaluated after DNAT. Allow the API pod directly as well as its Service.
    egress.append({
        "to": [{
            "podSelector": {"matchLabels": {"app": "fabriek-submission-api"}}
        }],
        "ports": [{"protocol": "TCP", "port": submission_api_port}],
    })
    for address, port in ((submission_api_ip, submission_api_port),
                          (kubernetes_api_ip, kubernetes_api_port)):
        if not address:
            continue
        cidr = address if "/" in address else f"{address}/32"
        egress.append({
            "to": [{"ipBlock": {"cidr": cidr}}],
            "ports": [{"protocol": "TCP", "port": port}],
        })
    if kubernetes_endpoint_ip and kubernetes_endpoint_ip != kubernetes_api_ip:
        egress.append({
            "to": [{"ipBlock": {
                "cidr": f"{kubernetes_endpoint_ip}/32"}}],
            "ports": [{"protocol": "TCP", "port": kubernetes_api_port}],
        })
    egress.append({
        "to": [{
            "namespaceSelector": {"matchLabels": {
                "kubernetes.io/metadata.name": EGRESS_NAMESPACE}},
            "podSelector": {"matchLabels": {PROXY_NAME_LABEL: WORKER_PROXY_NAME}},
        }],
        "ports": [{"protocol": "TCP", "port": PROXY_PORT}],
    })
    return {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "NetworkPolicy",
        "metadata": {"name": WORKER_EGRESS_POLICY_NAME,
                     "namespace": SYSTEM_NAMESPACE,
                     "labels": _labels(**{COMPONENT_LABEL: "worker-egress"})},
        "spec": {
            "podSelector": {"matchLabels": {PROXY_NAME_LABEL: WORKER_APP_NAME}},
            "policyTypes": ["Egress"],
            "egress": egress,
        },
    }


def build_run_network_policy(run_id: str, profile: str | None, *,
                             namespace: str = SANDBOX_NAMESPACE,
                             egress_namespace: str = EGRESS_NAMESPACE
                             ) -> dict[str, Any]:
    """One API-owned policy per run.

    With a profile, egress allows DNS and TCP 3128 to exactly that profile's
    proxy pods. Without a profile, ingress and egress are empty, so the run is
    isolated even though it has no step proxy.
    """
    egress: list[dict[str, Any]] = []
    if profile is not None:
        egress = [
            dns_egress_rule(),
            {
                "to": [{
                    "namespaceSelector": {"matchLabels": {
                        "kubernetes.io/metadata.name": egress_namespace}},
                    "podSelector": {"matchLabels": {
                        PROXY_NAME_LABEL: PROXY_NAME,
                        PROFILE_LABEL: profile}},
                }],
                "ports": [{"protocol": "TCP", "port": PROXY_PORT}],
            },
        ]
    return {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "NetworkPolicy",
        "metadata": {
            "name": run_policy_name(run_id),
            "namespace": namespace,
            "labels": {RUN_LABEL: run_id, MANAGED_BY_LABEL: API_MANAGER},
        },
        "spec": {
            "podSelector": {"matchLabels": {RUN_LABEL: run_id}},
            "policyTypes": ["Ingress", "Egress"],
            "ingress": [],
            "egress": egress,
        },
    }


def render_egress_documents(
        profiles: Iterable[EgressProfile], *, engine_image: str,
        submission_api_ip: str = "",
        kubernetes_api_ip: str = "",
        kubernetes_endpoint_ip: str = "") -> list[dict[str, Any]]:
    """Every generated object the apply path adds to the static manifests."""
    profiles = tuple(profiles)
    documents: list[dict[str, Any]] = [build_egress_config(profiles)]
    for profile in profiles:
        documents.extend([
            build_profile_configmap(profile),
            build_proxy_deployment(profile, engine_image),
            build_proxy_service(profile),
            build_proxy_network_policy(profile),
        ])
    documents.extend([
        build_worker_proxy_deployment(engine_image),
        build_worker_proxy_service(),
        build_worker_proxy_network_policy(),
        build_worker_egress_network_policy(
            submission_api_ip=submission_api_ip,
            kubernetes_api_ip=kubernetes_api_ip,
            kubernetes_endpoint_ip=kubernetes_endpoint_ip),
    ])
    return documents


# ---------------------------------------------------------------------------
# API-owned per-run policy lifecycle
# ---------------------------------------------------------------------------


def _status(exc: BaseException) -> int | None:
    return getattr(exc, "status", None)


class RunEgress:
    """Own policy creation/deletion through the Kubernetes API.

    The API process holds this object. ``client`` is injectable so tests run
    without a cluster; production loads the in-cluster client lazily.
    """

    def __init__(self, *, client: Any | None = None,
                 namespace: str = SANDBOX_NAMESPACE,
                 egress_namespace: str = EGRESS_NAMESPACE,
                 kubeconfig: dict[str, Any] | None = None):
        self._client = client
        self._namespace = namespace
        self._egress_namespace = egress_namespace
        self._kubeconfig = kubeconfig

    def _networking(self) -> Any:
        if self._client is not None:
            return self._client
        from kubernetes import client as k8s_client
        from kubernetes import config as k8s_config

        if self._kubeconfig is not None:
            k8s_config.load_kube_config_from_dict(self._kubeconfig)
        else:
            try:
                k8s_config.load_incluster_config()
            except Exception:  # noqa: BLE001 - outside a cluster use kubeconfig
                k8s_config.load_kube_config()
        self._client = k8s_client.NetworkingV1Api()
        return self._client

    @property
    def namespace(self) -> str:
        return self._namespace

    def ensure_run(self, run_id: str, profile: str | None) -> str:
        """Create the run's single policy before the store row is written."""
        manifest = build_run_network_policy(
            run_id, profile, namespace=self._namespace,
            egress_namespace=self._egress_namespace)
        name = manifest["metadata"]["name"]
        networking = self._networking()
        # The API Role deliberately has no NetworkPolicy update verb. Create
        # first; a same-name object can only be an idempotent retry for this
        # server-generated run id, so 409 is treated as already present.
        try:
            networking.create_namespaced_network_policy(
                self._namespace, manifest)
        except Exception as exc:  # noqa: BLE001 - 409 is idempotent
            if _status(exc) != 409:
                raise
        return name

    def delete_run(self, run_id: str) -> bool:
        """Delete the run's policy. A missing object is success."""
        name = run_policy_name(run_id)
        networking = self._networking()
        try:
            networking.delete_namespaced_network_policy(name, self._namespace)
        except Exception as exc:  # noqa: BLE001 - classified below
            if _status(exc) == 404:
                return True
            raise
        return True

    def managed_policies(self) -> list[dict[str, str]]:
        networking = self._networking()
        response = networking.list_namespaced_network_policy(
            self._namespace,
            label_selector=f"{MANAGED_BY_LABEL}={API_MANAGER}")
        result: list[dict[str, str]] = []
        for item in getattr(response, "items", []) or []:
            labels = getattr(getattr(item, "metadata", None), "labels", {}) or {}
            name = getattr(getattr(item, "metadata", None), "name", "")
            result.append({"name": name,
                           "run_id": labels.get(RUN_LABEL, "")})
        return result

    def reconcile(self, run_ids: Iterable[str]) -> list[str]:
        """Delete managed policies whose run row no longer exists.

        Startup calls this to heal a crash between policy create and submit.
        """
        known = {str(run_id) for run_id in run_ids}
        removed: list[str] = []
        for entry in self.managed_policies():
            if entry["run_id"] and entry["run_id"] in known:
                continue
            self.delete_run(entry["run_id"] or entry["name"])
            removed.append(entry["name"])
        return removed

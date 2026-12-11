"""Restricted Pod Security contexts and RBAC values.

All values are pure and static so the renderers stay deterministic and
property-testable. Execution pods run non-root, cannot escalate privileges,
drop all capabilities, use the runtime default seccomp profile, and carry no
service-account token.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

RUN_AS_USER = 65532
RUN_AS_GROUP = 65532

# Namespace-scoped permissions the plugin's kubeconfig identity needs.
RBAC_RULES: tuple[Mapping[str, object], ...] = (
    {
        "apiGroups": [""],
        "resources": ["pods", "pods/log", "pods/exec", "persistentvolumeclaims",
                      "services", "configmaps", "secrets"],
        "verbs": ["get", "list", "watch", "create", "update", "patch",
                  "delete"],
    },
    {
        "apiGroups": ["batch"],
        "resources": ["jobs"],
        "verbs": ["get", "list", "watch", "create", "delete"],
    },
    {
        "apiGroups": ["networking.k8s.io"],
        "resources": ["networkpolicies"],
        "verbs": ["get", "list", "watch", "create", "update", "delete"],
    },
    {
        "apiGroups": ["apps"],
        "resources": ["deployments"],
        "verbs": ["get", "list", "watch", "create", "update", "patch",
                  "delete"],
    },
    {
        "apiGroups": ["coordination.k8s.io"],
        "resources": ["leases"],
        "verbs": ["get", "list", "watch", "create", "update", "patch",
                  "delete"],
    },
)


def pod_security_context() -> Mapping[str, object]:
    return MappingProxyType({
        "runAsNonRoot": True,
        "runAsUser": RUN_AS_USER,
        "runAsGroup": RUN_AS_GROUP,
        "fsGroup": RUN_AS_GROUP,
        "seccompProfile": {"type": "RuntimeDefault"},
    })


def container_security_context() -> Mapping[str, object]:
    return MappingProxyType({
        "runAsNonRoot": True,
        "runAsUser": RUN_AS_USER,
        "runAsGroup": RUN_AS_GROUP,
        "allowPrivilegeEscalation": False,
        "privileged": False,
        "readOnlyRootFilesystem": True,
        "capabilities": {"drop": ["ALL"]},
    })


def pod_spec_security() -> Mapping[str, object]:
    return MappingProxyType({
        "securityContext": pod_security_context(),
        "automountServiceAccountToken": False,
    })

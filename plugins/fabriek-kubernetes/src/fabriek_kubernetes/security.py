"""Restricted Pod Security Standard values for every plugin pod.

Pure functions only: the same settings produce the same security context, which
keeps manifests deterministic and property-testable.
"""

from __future__ import annotations

from collections.abc import Mapping


def pod_security_context() -> Mapping[str, object]:
    return {
        "runAsNonRoot": True,
        "runAsUser": 65532,
        "runAsGroup": 65532,
        "fsGroup": 65532,
        "seccompProfile": {"type": "RuntimeDefault"},
    }


def container_security_context() -> Mapping[str, object]:
    return {
        "runAsNonRoot": True,
        "runAsUser": 65532,
        "runAsGroup": 65532,
        "allowPrivilegeEscalation": False,
        "privileged": False,
        "readOnlyRootFilesystem": True,
        "capabilities": {"drop": ["ALL"]},
    }


def permission_matrix() -> tuple[object, ...]:
    """The exact preflight verbs every backend operation needs."""
    from .cluster.gateway import PermissionCheck

    checks = [
        PermissionCheck("get", "", "secrets"),
        PermissionCheck("list", "", "secrets"),
        PermissionCheck("create", "", "secrets"),
        PermissionCheck("delete", "", "secrets"),
        PermissionCheck("get", "networking.k8s.io", "networkpolicies"),
        PermissionCheck("list", "networking.k8s.io", "networkpolicies"),
        PermissionCheck("create", "networking.k8s.io", "networkpolicies"),
        PermissionCheck("patch", "networking.k8s.io", "networkpolicies"),
        PermissionCheck("delete", "networking.k8s.io", "networkpolicies"),
        PermissionCheck("get", "batch", "jobs"),
        PermissionCheck("list", "batch", "jobs"),
        PermissionCheck("create", "batch", "jobs"),
        PermissionCheck("delete", "batch", "jobs"),
        PermissionCheck("get", "", "pods"),
        PermissionCheck("list", "", "pods"),
        PermissionCheck("create", "", "pods"),
        PermissionCheck("delete", "", "pods"),
        PermissionCheck("get", "", "pods/exec"),
        PermissionCheck("get", "", "pods/log"),
        PermissionCheck("get", "", "persistentvolumeclaims"),
        PermissionCheck("create", "", "persistentvolumeclaims"),
        PermissionCheck("patch", "", "persistentvolumeclaims"),
        PermissionCheck("delete", "", "persistentvolumeclaims"),
        PermissionCheck("get", "apps", "deployments"),
        PermissionCheck("list", "apps", "deployments"),
        PermissionCheck("create", "apps", "deployments"),
        PermissionCheck("patch", "apps", "deployments"),
        PermissionCheck("delete", "apps", "deployments"),
        PermissionCheck("get", "", "services"),
        PermissionCheck("list", "", "services"),
        PermissionCheck("create", "", "services"),
        PermissionCheck("patch", "", "services"),
        PermissionCheck("delete", "", "services"),
        PermissionCheck("get", "", "configmaps"),
        PermissionCheck("list", "", "configmaps"),
        PermissionCheck("create", "", "configmaps"),
        PermissionCheck("patch", "", "configmaps"),
        PermissionCheck("delete", "", "configmaps"),
    ]
    return tuple(checks)

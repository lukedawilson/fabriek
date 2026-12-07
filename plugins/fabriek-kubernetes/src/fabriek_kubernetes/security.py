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

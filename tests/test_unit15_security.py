"""RBAC rules cover the verbs the egress proxy path uses."""

from __future__ import annotations

from fabriek_kubernetes.security import RBAC_RULES


def _rule(group: str, resource: str) -> dict:
    for rule in RBAC_RULES:
        if rule["apiGroups"] == [group] and resource in rule["resources"]:
            return dict(rule)
    raise AssertionError(f"missing RBAC rule for {group}/{resource}")


def test_network_policy_update_is_allowed():
    rule = _rule("networking.k8s.io", "networkpolicies")
    assert "create" in rule["verbs"]
    assert "update" in rule["verbs"]


def test_deployment_delete_is_allowed():
    rule = _rule("apps", "deployments")
    for verb in ("create", "update", "delete"):
        assert verb in rule["verbs"]

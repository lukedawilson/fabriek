"""Mint a scoped token kubeconfig for the loop (unit 6, FR-6.8).

Host-side, run once with an az-authenticated kubeconfig: the command creates
the test namespace, service account, namespaced Role and RoleBinding, asks the
TokenRequest API for a token, and writes a single-line base64 kubeconfig to
stdout for ``FABRIEK_KUBECONFIG_B64``. The loop then needs no Azure binaries.
Tokens expire (one hour by default), so re-run before each verification run.
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
import time
from typing import Any

# Mirrors the sandbox Role the worker writes (build_worker_role): pods, jobs,
# PVCs, ConfigMaps, logs, and exec for workspace transfer. No Secrets.
ROLE_RULES = [
    {"apiGroups": [""],
     "resources": ["pods", "persistentvolumeclaims", "configmaps"],
     "verbs": ["create", "get", "list", "watch", "delete"]},
    {"apiGroups": [""], "resources": ["pods/log"], "verbs": ["get"]},
    {"apiGroups": [""], "resources": ["pods/exec"], "verbs": ["create"]},
    {"apiGroups": ["batch"], "resources": ["jobs"],
     "verbs": ["create", "get", "list", "watch", "delete"]},
]


def build_kubeconfig(*, server: str, token: str, ca_data: str,
                     namespace: str, cluster_name: str = "fabriek-sandbox",
                     user_name: str = "fabriek-worker") -> dict[str, Any]:
    """Render a minimal kubeconfig bound to one namespace."""
    return {
        "apiVersion": "v1",
        "kind": "Config",
        "clusters": [{
            "name": cluster_name,
            "cluster": {"server": server, "certificate-authority-data": ca_data},
        }],
        "users": [{
            "name": user_name,
            "user": {"token": token},
        }],
        "contexts": [{
            "name": f"{cluster_name}-context",
            "context": {"cluster": cluster_name, "user": user_name,
                        "namespace": namespace},
        }],
        "current-context": f"{cluster_name}-context",
    }


def encode_kubeconfig(config: dict[str, Any]) -> str:
    """One line: the env-file parser forbids multiline values."""
    raw = json.dumps(config, separators=(",", ":")).encode("utf-8")
    return base64.b64encode(raw).decode("ascii")


def role_manifest(*, namespace: str, name: str = "fabriek-worker") -> dict[str, Any]:
    return {
        "apiVersion": "rbac.authorization.k8s.io/v1",
        "kind": "Role",
        "metadata": {"name": name, "namespace": namespace},
        "rules": ROLE_RULES,
    }


def role_binding_manifest(*, namespace: str, service_account: str,
                          role_name: str = "fabriek-worker"
                          ) -> dict[str, Any]:
    return {
        "apiVersion": "rbac.authorization.k8s.io/v1",
        "kind": "RoleBinding",
        "metadata": {"name": role_name, "namespace": namespace},
        "subjects": [{"kind": "ServiceAccount", "name": service_account,
                      "namespace": namespace}],
        "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role",
                    "name": role_name},
    }


def service_account_manifest(*, namespace: str, name: str) -> dict[str, Any]:
    return {"apiVersion": "v1", "kind": "ServiceAccount",
            "metadata": {"name": name, "namespace": namespace}}


def namespace_manifest(*, namespace: str) -> dict[str, Any]:
    return {
        "apiVersion": "v1",
        "kind": "Namespace",
        "metadata": {
            "name": namespace,
            "labels": {"pod-security.kubernetes.io/enforce": "restricted"},
        },
    }


def token_request_body(expiration_seconds: int = 3600) -> dict[str, Any]:
    """The TokenRequest body.

    ``audiences`` is deliberately omitted: hardcoding one value yields a token
    the API server rejects on any cluster whose audience differs. Without the
    field the API server defaults to its own configured audiences, which is
    the audience a kubeconfig client presents.
    """
    return {
        "apiVersion": "authentication.k8s.io/v1",
        "kind": "TokenRequest",
        "spec": {"expirationSeconds": expiration_seconds},
    }


def mint_token(api: Any, *, namespace: str, service_account: str,
               expiration_seconds: int = 3600) -> str:
    """Request a bound service-account token (TokenRequest API)."""
    response = api.create_namespaced_service_account_token(
        service_account, namespace, token_request_body(expiration_seconds))
    return response.status.token


def _cluster_server(api: Any) -> str:
    configuration = api.api_client.configuration
    return str(configuration.host)


def _ca_data(api: Any) -> str:
    configuration = api.api_client.configuration
    ca_file = getattr(configuration, "ssl_ca_cert", None)
    if ca_file:
        with open(ca_file, "rb") as handle:
            return base64.b64encode(handle.read()).decode("ascii")
    ca_data = getattr(configuration, "cert_file", None)
    if ca_data:
        with open(ca_data, "rb") as handle:
            return base64.b64encode(handle.read()).decode("ascii")
    raise RuntimeError(
        "cannot read the cluster CA from the kubeconfig; pass --ca-file")


def run_test_auth(argv: list[str]) -> int:
    parser = _test_auth_parser()
    args = parser.parse_args(argv)
    try:
        from kubernetes import client as k8s_client
        from kubernetes import config as k8s_config
        from kubernetes import utils as k8s_utils
    except ImportError:
        print("fabriek: the kubernetes client is not installed - install "
              "fabriek with the [cloud] extra", file=sys.stderr)
        return 1
    k8s_config.load_kube_config()
    core = k8s_client.CoreV1Api()
    rbac = k8s_client.RbacAuthorizationV1Api()
    api_client = k8s_client.ApiClient()
    manifests = [namespace_manifest(namespace=args.namespace),
                 service_account_manifest(namespace=args.namespace,
                                          name=args.service_account),
                 role_manifest(namespace=args.namespace),
                 role_binding_manifest(namespace=args.namespace,
                                       service_account=args.service_account)]
    for manifest in manifests:
        try:
            k8s_utils.create_from_dict(api_client, manifest, verbose=False)
        except Exception as exc:  # noqa: BLE001 - already-exists is fine
            if "AlreadyExists" not in type(exc).__name__:
                print(f"fabriek: {exc}", file=sys.stderr)
                return 1
    token = mint_token(core, namespace=args.namespace,
                       service_account=args.service_account,
                       expiration_seconds=args.expiration_seconds)
    config = build_kubeconfig(
        server=args.server or _cluster_server(core),
        token=token,
        ca_data=args.ca_data or _ca_data(core),
        namespace=args.namespace)
    print(encode_kubeconfig(config))
    if args.expires_at:
        print(f"expires at epoch {int(time.time()) + args.expiration_seconds}",
              file=sys.stderr)
    return 0


def _test_auth_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fabriek cluster test-auth",
        description="Create a scoped sandbox identity and emit a base64 "
                    "kubeconfig for FABRIEK_KUBECONFIG_B64.")
    parser.add_argument("--namespace", default="fabriek-test-auth")
    parser.add_argument("--service-account", default="fabriek-worker")
    parser.add_argument("--expiration-seconds", type=int, default=3600)
    parser.add_argument("--server", default=None,
                        help="override the API server URL in the kubeconfig")
    parser.add_argument("--ca-data", default=None,
                        help="base64 cluster CA (default: read from the "
                             "current kubeconfig)")
    parser.add_argument("--expires-at", action="store_true",
                        help="print the token expiry to stderr")
    return parser


def _test_auth_parser_for_tests() -> argparse.ArgumentParser:
    return _test_auth_parser()

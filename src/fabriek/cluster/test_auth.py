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

# The test-only identity. It is deliberately NOT the sandbox identity
# (fabriek-worker): a backend test replaces the sandbox Role in the namespace,
# which would strip this identity's grants for the rest of the run. This Role
# is the full set the in-namespace test process needs, including the RBAC and
# Secret grants the sandbox Role must never carry (FR-6.10).
TEST_AUTH_SERVICE_ACCOUNT = "fabriek-test-auth"
TEST_AUTH_ROLE = "fabriek-test-auth-role"
TEST_AUTH_BINDING = "fabriek-test-auth-binding"

ROLE_RULES = [
    {"apiGroups": [""],
     "resources": ["pods", "persistentvolumeclaims", "configmaps",
                   "serviceaccounts"],
     "verbs": ["create", "get", "list", "watch", "update", "patch",
               "delete"]},
    {"apiGroups": [""], "resources": ["pods/log"], "verbs": ["get"]},
    {"apiGroups": [""], "resources": ["pods/exec"], "verbs": ["create"]},
    {"apiGroups": [""], "resources": ["secrets"],
     "verbs": ["create", "get", "list", "watch", "delete"]},
    {"apiGroups": ["batch"], "resources": ["jobs"],
     "verbs": ["create", "get", "list", "watch", "delete"]},
    {"apiGroups": ["rbac.authorization.k8s.io"],
     "resources": ["roles", "rolebindings"],
     "verbs": ["create", "get", "list", "watch", "update", "patch",
               "delete"]},
    {"apiGroups": ["networking.k8s.io"], "resources": ["networkpolicies"],
     "verbs": ["create", "get", "list", "watch", "update", "patch",
               "delete"]},
]


def build_kubeconfig(*, server: str, token: str, ca_data: str,
                     namespace: str, cluster_name: str = "fabriek-sandbox",
                     user_name: str = TEST_AUTH_SERVICE_ACCOUNT
                     ) -> dict[str, Any]:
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


def role_manifest(*, namespace: str, name: str = TEST_AUTH_ROLE
                  ) -> dict[str, Any]:
    return {
        "apiVersion": "rbac.authorization.k8s.io/v1",
        "kind": "Role",
        "metadata": {"name": name, "namespace": namespace},
        "rules": ROLE_RULES,
    }


def role_binding_manifest(*, namespace: str, service_account: str,
                          name: str = TEST_AUTH_BINDING,
                          role_name: str = TEST_AUTH_ROLE
                          ) -> dict[str, Any]:
    return {
        "apiVersion": "rbac.authorization.k8s.io/v1",
        "kind": "RoleBinding",
        "metadata": {"name": name, "namespace": namespace},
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
    """The cluster CA from the kubeconfig (or --ca-data on the CLI).

    A client certificate (``cert_file``) is never a CA bundle.
    """
    configuration = api.api_client.configuration
    ca_file = getattr(configuration, "ssl_ca_cert", None)
    if ca_file:
        with open(ca_file, "rb") as handle:
            return base64.b64encode(handle.read()).decode("ascii")
    raise RuntimeError(
        "cannot read the cluster CA from the kubeconfig; pass --ca-data")


def _all_already_exists(exc: BaseException) -> bool:
    """A create conflict is tolerable only when every failure is a 409.

    ``kubernetes.utils`` raises ``FailToCreateError`` whose class name does
    not contain "AlreadyExists"; its ``api_exceptions`` list carries the real
    statuses. A mixed failure (403 + 409) must re-raise loudly.
    """
    api_exceptions = getattr(exc, "api_exceptions", None)
    if api_exceptions is not None:
        return bool(api_exceptions) and all(
            getattr(item, "status", None) == 409 for item in api_exceptions)
    return "AlreadyExists" in type(exc).__name__


def create_or_tolerate(api_client: Any, manifests: list[dict[str, Any]],
                       create: Any) -> None:
    """Create each manifest, reusing an existing object only on a 409."""
    for manifest in manifests:
        try:
            create(api_client, manifest, verbose=False)
        except Exception as exc:  # noqa: BLE001 - classified below
            if not _all_already_exists(exc):
                raise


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
    try:
        create_or_tolerate(api_client, manifests, k8s_utils.create_from_dict)
    except Exception as exc:  # noqa: BLE001 - any other failure is loud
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
    parser.add_argument("--service-account",
                        default=TEST_AUTH_SERVICE_ACCOUNT)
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

"""`fabriek cluster` subcommands (unit 6, FR-6.8, NFR-6.1).

Additive to the existing CLI: apply the control-plane manifests, mint a
scoped test-auth kubeconfig, and serve the central viz over a run store.
"""

from __future__ import annotations

import argparse
import sys

from .deploy import run_cluster_apply
from .test_auth import run_test_auth

COMMANDS = ("apply", "test-auth", "viz")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fabriek cluster",
        description="Operate the cluster-mode control plane.")
    parser.add_argument("command", nargs="?", choices=COMMANDS)
    return parser


def run_cluster(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        _parser().print_help()
        return 0
    command, rest = argv[0], argv[1:]
    if command == "apply":
        return run_cluster_apply(rest)
    if command == "test-auth":
        return run_test_auth(rest)
    if command == "viz":
        return _run_viz(rest)
    print(f"fabriek: unknown cluster command {command!r}", file=sys.stderr)
    return 2


def _run_viz(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="fabriek cluster viz",
        description="Serve the central cluster viz over a run store.")
    parser.add_argument("--store", required=True,
                        help="path to the run-store SQLite database")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    from fabriek.cluster.auth import viewer_token_map_from_env
    from fabriek.viz.cluster_views import serve_cluster_viz_at

    tokens = viewer_token_map_from_env()
    httpd, _thread = serve_cluster_viz_at(args.store, args.port,
                                          token_map=tokens)
    print(f"Cluster viz: http://127.0.0.1:{httpd.server_address[1]}/")
    try:
        import threading
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.shutdown()
    return 0

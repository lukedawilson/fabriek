"""Central viz entry point for the control-plane Deployment."""

from __future__ import annotations

import os

from fabriek.cluster.auth import viewer_token_map_from_env
from fabriek.viz.cluster_views import serve_cluster_viz_at


def main() -> int:
    store = os.environ.get("FABRIEK_RUN_STORE")
    if not store:
        raise SystemExit("FABRIEK_RUN_STORE is not set")
    tokens = viewer_token_map_from_env()
    port = int(os.environ.get("FABRIEK_VIZ_PORT", "8000"))
    host = os.environ.get("FABRIEK_BIND_HOST", "0.0.0.0")
    httpd, _thread = serve_cluster_viz_at(store, port, host=host,
                                          token_map=tokens)
    print(f"central viz on {host}:{httpd.server_address[1]}")
    try:
        import threading
        threading.Event().wait()
    except KeyboardInterrupt:
        httpd.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Central viz entry point for the control-plane Deployment.

The deployed viz reads through the submission API (074's token and owner
checks live there) and reads logs/audit from its read-only run-data mount. The
local ``fabriek cluster viz --store`` path keeps using the SQLite store
directly.
"""

from __future__ import annotations

import os

from fabriek.cluster.auth import viewer_token_map_from_env
from fabriek.viz.cluster_views import serve_cluster_viz, serve_cluster_viz_at


def main() -> int:
    port = int(os.environ.get("FABRIEK_VIZ_PORT", "8000"))
    host = os.environ.get("FABRIEK_BIND_HOST", "0.0.0.0")
    api_url = os.environ.get("FABRIEK_API_URL")
    if api_url:
        from .api_client import ApiClient, RunApiStore

        store = RunApiStore(ApiClient(
            api_url, token=os.environ.get("FABRIEK_API_TOKEN")))
        tokens = viewer_token_map_from_env()
        httpd, _thread = serve_cluster_viz(store, port, host=host,
                                           token_map=tokens)
    else:
        path = os.environ.get("FABRIEK_RUN_STORE")
        if not path:
            raise SystemExit(
                "set FABRIEK_API_URL (deployed) or FABRIEK_RUN_STORE (local)")
        tokens = viewer_token_map_from_env()
        httpd, _thread = serve_cluster_viz_at(path, port, host=host,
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

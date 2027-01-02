# Egress Boundary (Policy + Proxy)

**Files:** `src/fabriek/core/execution/egress_policy.py`,
`src/fabriek/core/execution/egress_proxy.py`, `src/fabriek/core/execution/presets.py`,
proxy wiring in `src/fabriek/backends/docker/backend.py`
(`docker_proxy_payload`, `_start_proxy_container`)

**Criticality:** CRITICAL - the only sanctioned route out of the sandbox for
network-on steps.

## Role

`assemble_egress_policy` resolves a step's `egress:` declaration. `None` =
strict empty allowlist (deny all). `class: browser` = explicit broad-but-logged
class with no filtering (every connection logged). Otherwise presets expand then
explicit targets, deterministically.

`match_target` (`egress_policy.py:114`) is deny-by-default exact-hostname
matching; a port-less entry matches **any port** on that host; exact string
compare, no wildcards, no suffix/substring matching.

`EgressProxy` (`egress_proxy.py:151` `_handle_connect`, `_handle_forward`) is a
stdlib asyncio CONNECT/absolute-URI forward proxy. Denied hostnames get
`403` and an `allowed: false` enforcement event; allowed connections are
tunnelled and an `allowed: true` event is logged. Events land in a 0600 host
JSONL bind-mounted into the proxy and are merged into the audit log at `close()`.

## Deployment posture

- One proxy container **per policy**, on the host-access default bridge with
  `--add-host host.docker.internal:host-gateway`, then attached to the per-run
  `--internal` network at a pinned IP (`_allocate_proxy_ip`); it binds only that
  internal address, so the host-access attachment carries no listener.
- Proxy container: `--read-only`, `--cap-drop ALL`, `--user uid:gid`,
  `--memory 64m`, `--cpus 0.5`; the two engine modules are bind-mounted ro.
- Sandbox containers get `HTTP_PROXY`/`HTTPS_PROXY` pointing at the proxy and
  `NO_PROXY=localhost,127.0.0.1`.
- Fail closed: no proxy container, or a dead one, raises `AE-SBX-018`.

## Gaps to keep in mind

- The proxy is the *only* control for network-on steps: a container on the
  internal network still reaches any other container/proxy on that network, and
  the proxy's event file is written by the enforcement point itself.
- `dial_rewrites` maps an allowlisted hostname to a different dial address
  (used for `host.docker.internal`); the allowlist is still matched against the
  original hostname.
- The **provision** container does not use any of this (plain `bridge`).

## Related

- [Sandbox Backend (Docker)](entities/sandbox_backend_docker.md)
- [CWE-918](vulnerabilities/CWE-918.md) - [CWE-200](vulnerabilities/CWE-200.md)

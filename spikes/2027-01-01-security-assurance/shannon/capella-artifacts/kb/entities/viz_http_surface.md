# Localhost HTTP Surfaces (viz, history, OAuth callback)

**Files:** `src/fabriek/viz/server.py`, `src/fabriek/viz/runs_view.py`,
`src/fabriek/viz/layout.py`, `src/fabriek/viz/page.py`,
`src/fabriek/viz/assets/{page,runs,fanout,pipeline-layout}.js`,
`src/fabriek/reporting/{render,sources,metrics}.py`,
`src/fabriek/engine/claude_auth.py` (`_CallbackServer`)

**Criticality:** LOW_CRITICALITY (no auth, no mutation) - but it is a network
listener, so it must be judged as one.

## Role

`serve_viz` / `serve_history` bind `ThreadingHTTPServer` on **127.0.0.1** only
(`_ReuseSafeServer`, `allow_reuse_address` disabled on Windows). Routes:
`/`, `/topology`, `/events` (SSE), `/history`, `/history/data`,
`/history/<run>/data`, `/stats/data`, `/fanout/<id>[/data]`, `/vendor/<file>`.

Controls present:
- Only `do_GET` is implemented; `POST/PUT/PATCH/DELETE/HEAD/OPTIONS` return 405.
- `/vendor/` is restricted to manifest-pinned flat names
  (`_VENDOR_NAME_RE`, no `/`) - no traversal.
- `/history/<run>/data` validates the run id against `_RUN_ID_RE` before use.
- `_header_safe` strips CR/LF from `Location`; `viz_home_url` is
  `html.escape`d before being substituted into page markup.
- The console capture caps each line at `MAX_LINE` and the SSE state event ships
  only a whitelist (`attempt`, `step_verdicts`, `outcome`, `failed`).
- Client-side, `runs.js` escapes interpolated values with `esc()` before
  `innerHTML`; `page.js`/`fanout.js` mostly use `textContent`.

## What is missing

- **No authentication and no `Host`/`Origin` validation.** Any process on the
  host (or a browser doing DNS rebinding against `127.0.0.1`) can read run
  history, artifacts and console output from `/history/data`,
  `/history/<id>/data` and `/events`.
- No CSP / `X-Content-Type-Options` / framing headers on the served pages.
- `reporting/render.py` writes markdown reports from run records; the content
  includes agent-produced prose.

## Related

- [Run State and Audit](entities/run_state_and_audit.md)
- [CWE-1385](vulnerabilities/CWE-1385.md) - [CWE-200](vulnerabilities/CWE-200.md)

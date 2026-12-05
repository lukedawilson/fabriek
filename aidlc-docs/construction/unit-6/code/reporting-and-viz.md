# Unit 6 code: reporting and central viz

Files: `src/fabriek/cluster/report.py`, `github_client.py`, `notify.py`,
`api_client.py`, `src/fabriek/viz/cluster_views.py`, tests `test_report.py`,
`test_github_client.py`, `test_notify.py`, `test_cluster_views.py`.

- `render_report` is pure markdown from the run record, step verdicts, QA
  outcomes, outstanding items, and audit events; `render_from_store` wires
  it to the run store.
- `GitHubClient.open_or_comment` looks up an existing PR for the branch and
  appends a comment; only an absent PR creates one. Missing pull-request
  scope is a loud error.
- `TeamsNotifier` renders a message card for run completed, run failed, and
  gate waiting for review; delivery failure returns `delivered=False` without
  changing the run outcome. Failure logs never include the exception text (a
  malformed webhook URL or a delivery error can carry the secret): the
  notifier logs the run id, event type, and exception class and returns the
  constant detail `delivery failed`; the worker's setup catch logs the run id,
  event type, safe ref key, and class, and its delivery catch logs the run id,
  event type, and class.
- `ClusterViewData` is the single read path: every method takes the
  token-derived identity and filters on tenant id and owner id.
- The HTTP surface authenticates a `fabriek_session` HttpOnly SameSite=Strict
  cookie set by `/login`; `/login` and `/vendor/*` are unauthenticated. No
  header or query parameter declares a viewer. The cookie holds only an opaque
  server-generated session id; the bearer token never enters the cookie and is
  kept server-side in an in-memory `SessionMap` (12-hour absolute TTL, eight
  sessions per identity, oldest-of-that-identity eviction only). `/logout`
  deletes the session and clears the cookie.
- The deployed viz swaps the source, not the transport: `RunApiStore` over the
  token-aware `ApiClient` exposes the same read surface as a local `RunStore`,
  so the API (and 074's owner/tenant checks) is the read path. Logs and audit
  JSONL come from the read-only run-data mount.
- Landing, per-run (timeline, log pane, gate panel, sync-back panel,
  re-adopt notice), and reporting (window filter, repo cards, drill-down)
  views carry `data-testid` hooks and reuse the Carbon conventions.
- The per-run page opens `/runs/<id>/events`: an SSE feed whose first frame is a
  full snapshot, followed by changed frames, a `:hb` heartbeat every 15s, and a
  terminal frame that the page uses to close the stream. `do_GET` resolves the
  session before any SSE header; each poll revalidates it, so a logout or an
  expired session terminalizes the live stream with `state: None` instead of
  serving another snapshot.

"""Central viz for cluster mode: login, live run, and reporting.

A bearer token is the identity. ``/login`` exchanges it for an opaque,
server-generated session id stored in an in-memory :class:`SessionMap`; the
browser keeps only that id in an HttpOnly ``fabriek_session`` cookie. Every
other route resolves the cookie to the stored identity and derives the tenant
and owner from it. The bearer token never enters the cookie, so a raw token in
browser storage is impossible. No request header or query parameter declares a
viewer.

The per-run page renders its first paint from the store, then opens an SSE
feed at ``/runs/<id>/events`` that replays a full snapshot and streams changed
frames until the run reaches a terminal state.

The markup reuses the existing Carbon conventions (``cds-*`` elements and
``--cds-*`` tokens). Interactive elements carry ``data-testid`` attributes so
automation can drive the views.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Iterable, Protocol
from urllib.parse import parse_qs, quote, urlsplit

from fabriek.cluster.auth import (Identity, SessionMap, TokenMap,
                                  viewer_token_map_from_env)
from fabriek.cluster.run_store import (TERMINAL_STATES, Run, RunState,
                                      RunStore, StepRecord)

from fabriek.viz.server import (_VENDOR_DIR, _vendor_files, flat_asset_path)

CARBON_SCRIPTS = ("ui-shell", "notification", "tile", "tag", "button",
                  "data-table", "checkbox", "link")

# The login input is a small local custom element, not a Carbon bundle: the
# Carbon text-input build is not vendored, so it is served from assets/ and
# never appears in the Carbon manifest.
_ASSET_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
_LOCAL_SCRIPTS = ("text-input.js",)

SESSION_COOKIE = "fabriek_session"
WINDOWS = (7, 30, 90)
DEFAULT_POLL_INTERVAL = 1.0
DEFAULT_HEARTBEAT_INTERVAL = 15.0

logger = logging.getLogger("fabriek.viz.cluster_views")


class ViewSource(Protocol):
    """The view-data seam: SSE reads snapshots, never the store directly."""

    def run_snapshot(self, identity: Identity,
                     run_id: str) -> dict[str, Any] | None: ...


def _esc(value: Any) -> str:
    text = "" if value is None else str(value)
    return (text.replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def lease_held(run: Run) -> bool:
    """A run is leased only while a worker holds it and it is non-terminal."""
    return run.worker_id is not None and run.state not in TERMINAL_STATES


def age(created_at: str, *, now: datetime | None = None) -> str:
    current = now or datetime.now(timezone.utc)
    try:
        created = datetime.fromisoformat(created_at)
    except ValueError:
        return "unknown"
    delta = current - created
    seconds = max(0, int(delta.total_seconds()))
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    if seconds < 86400:
        return f"{seconds // 3600}h"
    return f"{seconds // 86400}d"


@dataclass(frozen=True)
class RepoAggregate:
    repo: str
    runs: int
    succeeded: int
    total_seconds: float

    @property
    def success_rate(self) -> float:
        return (self.succeeded / self.runs) if self.runs else 0.0


class ClusterViewData:
    """The only read path: tenant and owner come from the token identity.

    A plain store serves local SQLite reads unchanged. The deployed viz passes
    a ``store_factory`` that builds an API client from the authenticated
    viewer's own bearer token, so every list/get/steps/events call forwards
    the same identity that logged the browser in rather than a shared service
    credential.
    """

    def __init__(self, store: RunStore | None = None, *,
                 store_factory: "Callable[[Identity | None], RunStore] | None"
                 = None):
        if store is None and store_factory is None:
            raise ValueError("ClusterViewData needs a store or a store_factory")
        self._store = store
        self._store_factory = store_factory

    def _store_for(self, identity: Identity | None) -> RunStore:
        if self._store_factory is not None:
            return self._store_factory(identity)
        return self._store

    @property
    def store(self) -> RunStore:
        return self._store_for(None)

    def runs_for(self, identity: Identity) -> list[Run]:
        if not identity or not identity.owner_id:
            return []
        return self._store_for(identity).list_runs(
            tenant_id=identity.tenant_id, owner_id=identity.owner_id)

    def run_for(self, identity: Identity, run_id: str
                ) -> tuple[Run, list[StepRecord]] | None:
        if not identity:
            return None
        store = self._store_for(identity)
        run = store.get_run(run_id)
        if run is None:
            return None
        if (run.tenant_id != identity.tenant_id
                or run.owner_id != identity.owner_id):
            return None
        return run, store.steps_for_run(run_id)

    def run_events(self, run: Run,
                   identity: Identity | None = None) -> list[dict[str, Any]]:
        return self._store_for(identity).events_for_run(run.run_id)

    def audit_events(self, run: Run) -> list[dict[str, Any]]:
        from fabriek.cluster.git_ops import contained_run_path, run_audit_path
        from fabriek.cluster.report import read_audit

        explicit = (run.overrides or {}).get("audit_path")
        if explicit:
            try:
                return read_audit(contained_run_path(run.run_id, explicit))
            except ValueError as exc:
                logger.warning(
                    "ignoring audit_path outside the run workspace: %s", exc)
                return []
        return read_audit(run_audit_path(run.run_id))

    def gate_verdicts(self, steps: Iterable[StepRecord]) -> dict[str, str]:
        return {step.step_name: step.gate_verdict for step in steps
                if step.gate_verdict}

    def feedback(self, run: Run,
                 identity: Identity | None = None) -> list[str]:
        return [str(event.get("detail"))
                for event in self.run_events(run, identity)
                if event.get("detail")
                and "re-adopt" in str(event.get("detail")).lower()]

    def run_logs(self, run: Run, steps: Iterable[StepRecord],
                 identity: Identity | None = None) -> list[str]:
        """Step logs from their recorded refs, else the pod audit trail."""
        from fabriek.cluster.git_ops import contained_run_path

        lines: list[str] = []
        warned = False
        for step in steps:
            if not step.log_ref:
                continue
            try:
                path = contained_run_path(run.run_id, step.log_ref)
            except ValueError as exc:
                if not warned:
                    logger.warning(
                        "ignoring log_ref outside the run workspace: %s", exc)
                    warned = True
                continue
            if path.is_file():
                lines.extend(path.read_text(encoding="utf-8",
                                            errors="replace").splitlines())
        if lines:
            return lines
        for event in self.audit_events(run):
            if event.get("event") != "step_pod":
                continue
            lines.append(
                f"{event.get('pod', '?')} {event.get('step', '?')}: "
                f"{event.get('state', '?')}")
        return lines

    def run_snapshot(self, identity: Identity,
                     run_id: str) -> dict[str, Any] | None:
        found = self.run_for(identity, run_id)
        if found is None:
            return None
        run, steps = found
        return snapshot_payload(
            run, steps, self.run_logs(run, steps, identity),
            self.feedback(run, identity), self.gate_verdicts(steps))

    def windowed_runs(self, identity: Identity, *, days: int = 30,
                      now: datetime | None = None) -> list[Run]:
        """The runs inside the reporting window, the single filtered set the
        cards and the drilldown both derive from."""
        if not identity or not identity.owner_id:
            return []
        current = now or datetime.now(timezone.utc)
        cutoff = current - timedelta(days=days)
        runs: list[Run] = []
        for run in self._store_for(identity).list_runs(
                tenant_id=identity.tenant_id, owner_id=identity.owner_id):
            try:
                created = datetime.fromisoformat(run.created_at)
            except ValueError:
                continue
            if created < cutoff:
                continue
            runs.append(run)
        return runs

    def reporting_rows(self, identity: Identity, *, days: int = 30,
                       now: datetime | None = None,
                       runs: Iterable[Run] | None = None
                       ) -> list[RepoAggregate]:
        """Aggregate a windowed run set; ``runs`` lets the route pass the one
        set it also builds the drilldown from, so the halves cannot drift."""
        windowed = (list(runs) if runs is not None
                    else self.windowed_runs(identity, days=days, now=now))
        rows: dict[str, list[Run]] = {}
        for run in windowed:
            rows.setdefault(run.repo_url, []).append(run)
        aggregates: list[RepoAggregate] = []
        for repo, runs in sorted(rows.items()):
            succeeded = sum(1 for run in runs
                            if run.state is RunState.COMPLETED)
            total = 0.0
            for run in runs:
                if not run.completed_at:
                    continue
                try:
                    delta = (datetime.fromisoformat(run.completed_at)
                             - datetime.fromisoformat(run.created_at))
                except ValueError:
                    continue
                total += max(0.0, delta.total_seconds())
            aggregates.append(RepoAggregate(repo=repo, runs=len(runs),
                                            succeeded=succeeded,
                                            total_seconds=total))
        return aggregates


def snapshot_payload(run: Run, steps: Iterable[StepRecord],
                     logs: Iterable[str], feedback: Iterable[str],
                     gate_verdicts: dict[str, str] | None = None
                     ) -> dict[str, Any]:
    """The full SSE frame: state, timeline, gates, logs, sync-back, lease."""
    commit_sha = (getattr(run, "commit_sha", None)
                  or (run.overrides or {}).get("commit_sha"))
    return {
        "run_id": run.run_id,
        "state": run.state.value,
        "terminal": run.state in TERMINAL_STATES,
        "timeline": [
            {"step_name": step.step_name, "state": step.state.value,
             "attempt": step.attempt, "exit_code": step.exit_code,
             "started_at": step.started_at, "finished_at": step.finished_at,
             "gate_verdict": step.gate_verdict}
            for step in steps
        ],
        "gate_verdicts": dict(gate_verdicts or {}),
        "logs": list(logs),
        "feedback": list(feedback),
        "re_adopted": bool(feedback),
        "branch": run.branch,
        "commit_sha": commit_sha,
        "lease": {"held": lease_held(run),
                  "worker_id": run.worker_id if lease_held(run) else None},
    }


def _state_chip(state: RunState) -> str:
    return (f'<cds-tag type="{"green" if state is RunState.COMPLETED else "gray"}" '
            f'data-testid="state-chip">{_esc(state.value)}</cds-tag>')


_THEMES_CSS: str | None = None
_VIZ_CSS: str | None = None


def _themes_css() -> str:
    global _THEMES_CSS
    if _THEMES_CSS is None:
        with open(os.path.join(_VENDOR_DIR, "themes.css"),
                  encoding="ascii") as handle:
            _THEMES_CSS = handle.read()
    return _THEMES_CSS


def _viz_css() -> str:
    global _VIZ_CSS
    if _VIZ_CSS is None:
        with open(os.path.join(_ASSET_DIR, "styles.css"),
                  encoding="ascii") as handle:
            _VIZ_CSS = handle.read()
    return _VIZ_CSS


def _page(title: str, body: str, viewer_id: str) -> str:
    scripts = "".join(
        f'<script type="module" src="/vendor/{name}.min.js"></script>'
        for name in CARBON_SCRIPTS)
    local = "".join(
        f'<script type="module" src="/assets/{name}"></script>'
        for name in _LOCAL_SCRIPTS)
    return f"""<!doctype html>
<html lang="en" data-theme="dark" class="cds-theme-zone-g100">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(title)}</title>
<style>{_themes_css()}{_viz_css()}</style>
{scripts}
{local}
</head>
<body class="cds-theme-zone-g100">
<header class="hdr" data-testid="viz-header">
<span data-testid="viewer-identity">{_esc(viewer_id or "anonymous viewer")}</span>
<div class="hdr-right">
<a class="hdr-link" href="/reporting" data-testid="reporting-link">Reporting</a>
<form method="post" action="/logout"><button class="hdr-link" type="submit" data-testid="logout-button">Sign out</button></form>
<cds-button data-testid="theme-toggle" kind="ghost" size="sm">Theme</cds-button>
</div>
</header>
<main class="runs-shell">{body}</main>
<script>
(function () {{
  var button = document.querySelector('[data-testid="theme-toggle"]');
  var stored = null;
  try {{ stored = localStorage.getItem('adl-theme'); }} catch (err) {{}}
  if (stored === 'light') {{ document.documentElement.classList.remove('cds-theme-zone-g100'); document.documentElement.classList.add('cds-theme-zone-white'); }}
  if (button) button.addEventListener('click', function () {{
    var light = document.documentElement.classList.toggle('cds-theme-zone-white');
    document.documentElement.classList.toggle('cds-theme-zone-g100', !light);
    try {{ localStorage.setItem('adl-theme', light ? 'light' : 'dark'); }} catch (err) {{}}
  }});
}})();
</script>
</body>
</html>"""


def render_login(*, error: str = "") -> str:
    message = (f'<p data-testid="login-error" role="alert">{_esc(error)}</p>'
               if error else "")
    body = f"""<section class="panel login-panel" data-testid="login-panel">
<div class="panel-h"><h1>Sign in</h1></div>
<div class="aggregate-body">
<form class="login-form" method="post" action="/login" data-testid="login-form">
<cds-text-input data-testid="token-input" name="token" type="password"
 label="Access token" required></cds-text-input>
<button type="submit" data-testid="login-submit">Sign in</button>
</form>
{message}
</div>
</section>"""
    return _page("fabriek sign in", body, "")


def render_run_card(run: Run) -> str:
    progress = "completed" if run.state is RunState.COMPLETED else "in progress"
    return f"""<article class="panel run-card" data-testid="run-card">
<div class="panel-h" data-testid="run-repo">{_esc(run.repo_url)}</div>
<div class="aggregate-body">
<div data-testid="run-ref">{_esc(run.git_ref)}</div>
{_state_chip(run.state)}
<div data-testid="run-age">{_esc(age(run.created_at))}</div>
<div data-testid="run-progress">{progress}</div>
<a class="hdr-link" href="/runs/{quote(run.run_id)}" data-testid="run-link">Open run</a>
</div>
</article>"""


def render_landing(viewer_id: str, runs: Iterable[Run]) -> str:
    cards = "".join(render_run_card(run) for run in runs)
    body = f"""<h1>Runs</h1>
<section class="run-list" data-testid="run-list">{cards or '<p>No runs yet.</p>'}</section>
<aside class="panel aggregate-body" data-testid="submit-hint"><code>fabriek &lt;pipeline.yaml&gt; --cluster</code></aside>"""
    return _page("fabriek runs", body, viewer_id)


def _step_row(step: StepRecord) -> str:
    retry = (f'<span data-testid="retry-badge">attempt {step.attempt}</span>'
             if step.attempt else "")
    return f"""<tr data-testid="step-row">
<td data-testid="step-name">{_esc(step.step_name)}</td>
<td data-testid="step-state">{_esc(step.state.value)}</td>
<td>{_esc(step.exit_code if step.exit_code is not None else "-")}</td>
<td>{retry}</td>
</tr>"""


def _live_script(run_id: str) -> str:
    return f"""<script>
(function () {{
  var runId = {json.dumps(run_id)};
  var source = new EventSource('/runs/' + encodeURIComponent(runId) + '/events');
  function q(id) {{ return document.querySelector('[data-testid="' + id + '"]'); }}
  function render(frame) {{
    var chip = q('state-chip'); if (chip && frame.state) {{ chip.textContent = frame.state; }}
    var body = q('step-body');
    if (body && frame.timeline) {{
      while (body.firstChild) {{ body.removeChild(body.firstChild); }}
      frame.timeline.forEach(function (step) {{
        var tr = document.createElement('tr');
        tr.setAttribute('data-testid', 'step-row');
        [step.step_name, step.state,
         (step.exit_code === null || step.exit_code === undefined ? '-' : String(step.exit_code)),
         (step.attempt ? 'attempt ' + step.attempt : '')].forEach(function (value) {{
          var td = document.createElement('td');
          td.textContent = value;
          tr.appendChild(td);
        }});
        body.appendChild(tr);
      }});
    }}
    var pre = document.querySelector('[data-testid="log-pane"] pre');
    if (pre && frame.logs) {{ pre.textContent = frame.logs.join('\\n'); }}
    var gateList = document.querySelector('[data-testid="gate-panel"] ul');
    if (gateList && frame.gate_verdicts) {{
      gateList.textContent = '';
      Object.keys(frame.gate_verdicts).sort().forEach(function (name) {{
        var li = document.createElement('li');
        li.setAttribute('data-testid', 'gate-row');
        li.textContent = name + ': ' + frame.gate_verdicts[name];
        gateList.appendChild(li);
      }});
    }}
    var lease = q('lease-state');
    if (lease) {{ lease.textContent = (frame.lease && frame.lease.held) ? 'live' : 'idle'; }}
    var branch = q('sync-branch');
    if (branch) {{ branch.textContent = frame.branch || 'not pushed'; }}
    var commit = q('sync-commit');
    if (commit) {{ commit.textContent = frame.commit_sha || ''; }}
  }}
  source.onmessage = function (event) {{
    var frame;
    try {{ frame = JSON.parse(event.data); }} catch (err) {{ return; }}
    render(frame);
    if (frame.type === 'terminal') {{ source.close(); }}
  }};
}})();
</script>"""


def render_per_run(*, viewer_id: str, run: Run, steps: Iterable[StepRecord],
                   logs: Iterable[str] = (), feedback: Iterable[str] = (),
                   gate_verdicts: dict[str, str] | None = None,
                   lease_held: bool = False,
                   re_adopted: bool = False,
                   commit_sha: str | None = None) -> str:
    rows = "".join(_step_row(step) for step in steps)
    log_text = "\n".join(logs)
    gates = "".join(
        f'<li data-testid="gate-row">{_esc(name)}: {_esc(verdict)}</li>'
        for name, verdict in sorted((gate_verdicts or {}).items()))
    notes = "".join(f'<li data-testid="re-adopt-note">{_esc(note)}</li>'
                    for note in feedback)
    body = f"""<h1 data-testid="run-title">{_esc(run.run_id)}</h1>
<p>{_state_chip(run.state)} <span data-testid="run-branch">{_esc(run.branch or 'not pushed')}</span></p>
{'<p data-testid="re-adopt-notice">This run was re-adopted by another worker.</p>' if re_adopted else ''}
<section data-testid="step-timeline"><table><tbody data-testid="step-body">{rows}</tbody></table></section>
<section data-testid="log-pane"><pre>{_esc(log_text)}</pre>
<span data-testid="lease-state">{'live' if lease_held else 'idle'}</span></section>
<section data-testid="gate-panel"><ul>{gates or '<li>No gates.</li>'}</ul></section>
<section data-testid="sync-back-panel"><span data-testid="sync-branch">{_esc(run.branch or 'not pushed')}</span>
<span data-testid="sync-commit">{_esc(commit_sha or '')}</span></section>
<ul data-testid="feedback-list">{notes}</ul>
{_live_script(run.run_id)}"""
    return _page(f"fabriek run {run.run_id}", body, viewer_id)


def render_reporting(*, viewer_id: str, aggregates: Iterable[RepoAggregate],
                     window_days: int = 30, runs_by_repo: dict[str, list[Run]] | None = None
                     ) -> str:
    cards: list[str] = []
    drill: list[str] = []
    for row in aggregates:
        cards.append(f"""<article class="repo-aggregate" data-testid="repo-aggregate-card">
<div data-testid="repo-name">{_esc(row.repo)}</div>
<div>runs: {row.runs}</div>
<div>success rate: {row.success_rate:.0%}</div>
<div>wall time: {int(row.total_seconds)}s</div>
</article>""")
        for run in (runs_by_repo or {}).get(row.repo, []):
            drill.append(f'<tr data-testid="drilldown-row"><td>{_esc(run.run_id)}</td>'
                         f'<td>{_esc(run.state.value)}</td>'
                         f'<td><a href="/runs/{quote(run.run_id)}">open</a></td></tr>')
    options = "".join(
        f'<option value="{days}"{" selected" if days == window_days else ""}>last {days} days</option>'
        for days in WINDOWS)
    body = f"""<h1>Reporting</h1>
<form method="get" action="/reporting" data-testid="window-form">
<select name="window" data-testid="time-window-filter">{options}</select>
<button type="submit" data-testid="window-apply">Apply</button>
</form>
<section data-testid="repo-aggregates">{''.join(cards) or '<p>No runs in this window.</p>'}</section>
<section data-testid="run-drilldown"><table><tbody>{''.join(drill)}</tbody></table></section>"""
    return _page("fabriek reporting", body, viewer_id)


def _json(payload: Any) -> bytes:
    return json.dumps(payload).encode("utf-8")


def aggregate_payload(rows: Iterable[RepoAggregate]) -> list[dict[str, Any]]:
    return [{"repo": row.repo, "runs": row.runs,
             "success_rate": row.success_rate,
             "total_seconds": row.total_seconds} for row in rows]


def state_counts(runs: Iterable[Run]) -> dict[str, int]:
    return dict(Counter(run.state.value for run in runs))


def _session_id(header: str | None) -> str:
    if not header:
        return ""
    jar = SimpleCookie()
    try:
        jar.load(header)
    except Exception:  # noqa: BLE001 - a malformed cookie is just no cookie
        return ""
    morsel = jar.get(SESSION_COOKIE)
    return morsel.value if morsel else ""


def _fingerprint(snapshot: dict[str, Any]) -> str:
    return json.dumps(snapshot, sort_keys=True)


def _handler_class(
        store: RunStore | None, token_map: TokenMap, *,
        sessions: SessionMap,
        source: ViewSource | None = None,
        store_factory: "Callable[[Identity | None], RunStore] | None" = None,
        poll_interval: float = DEFAULT_POLL_INTERVAL,
        heartbeat_interval: float = DEFAULT_HEARTBEAT_INTERVAL
) -> type[BaseHTTPRequestHandler]:
    data = (ClusterViewData(store, store_factory=store_factory)
            if store is not None or store_factory is not None else None)
    view_source: ViewSource = source if source is not None else data

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_args) -> None:
            pass

        def _identity(self) -> Identity | None:
            return sessions.identity(_session_id(self.headers.get("Cookie")))

        def _send(self, status: int, body: bytes, content_type: str,
                  headers: dict[str, str] | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def _redirect(self, location: str) -> None:
            self.send_response(HTTPStatus.SEE_OTHER)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _unauthorized(self) -> None:
            self._send(HTTPStatus.UNAUTHORIZED, _json({"error": "login required"}),
                       "application/json")

        def _vendor_file(self, name: str) -> None:
            try:
                files = _vendor_files()
            except OSError:
                self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")
                return
            path = flat_asset_path(
                _VENDOR_DIR, name, suffixes=(".js", ".css"),
                allowed=set(files))
            if path is None:
                self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")
                return
            with open(path, encoding="ascii") as fh:
                body = fh.read().encode("ascii")
            mime = ("text/javascript" if name.endswith(".js")
                    else "text/css")
            self._send(HTTPStatus.OK, body, mime)

        def _local_asset(self, name: str) -> None:
            path = flat_asset_path(_ASSET_DIR, name, suffixes=(".js",))
            if path is None:
                self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")
                return
            try:
                with open(path, encoding="ascii") as fh:
                    body = fh.read().encode("ascii")
            except OSError:
                self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")
                return
            self._send(HTTPStatus.OK, body, "text/javascript")

        def _login_page(self, error: str = "") -> None:
            self._send(HTTPStatus.OK if not error else HTTPStatus.UNAUTHORIZED,
                       render_login(error=error).encode("utf-8"),
                       "text/html; charset=utf-8")

        @staticmethod
        def _cookie_header(value: str, *, max_age: int | None = None) -> str:
            jar = SimpleCookie()
            jar[SESSION_COOKIE] = value
            morsel = jar[SESSION_COOKIE]
            morsel["httponly"] = True
            morsel["samesite"] = "Strict"
            morsel["path"] = "/"
            if max_age is not None:
                morsel["max-age"] = max_age
            return jar.output(header="").strip()

        def _login(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length).decode("utf-8", "replace") if length else ""
            form = parse_qs(raw)
            token = (form.get("token") or [""])[0]
            identity = token_map.identity_for_token(token)
            if identity is None:
                self._login_page("Invalid access token.")
                return
            session_id = sessions.create(identity)
            self.send_response(HTTPStatus.SEE_OTHER)
            self.send_header("Location", "/")
            self.send_header("Set-Cookie", self._cookie_header(session_id))
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _logout(self) -> None:
            sessions.delete(_session_id(self.headers.get("Cookie")))
            self.send_response(HTTPStatus.SEE_OTHER)
            self.send_header("Location", "/login")
            self.send_header("Set-Cookie",
                             self._cookie_header("", max_age=0))
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self) -> None:
            parsed = urlsplit(self.path)
            path = parsed.path.rstrip("/") or "/"
            query = parse_qs(parsed.query)
            if path.startswith("/assets/"):
                self._local_asset(path[len("/assets/"):])
                return
            if path.startswith("/vendor/"):
                self._vendor_file(path[len("/vendor/"):])
                return
            if path == "/login":
                self._login_page()
                return
            session_id = _session_id(self.headers.get("Cookie"))
            identity = sessions.identity(session_id)
            is_stream = path.startswith("/runs/") and path.endswith("/events")
            is_data = path in ("/runs/data", "/reporting/data") or is_stream
            if identity is None:
                if is_data:
                    self._unauthorized()
                else:
                    self._redirect("/login")
                return
            if path == "/":
                self._send(HTTPStatus.OK,
                           render_landing(identity.owner_id,
                                          data.runs_for(identity)).encode("utf-8"),
                           "text/html; charset=utf-8")
                return
            if path == "/runs/data":
                runs = data.runs_for(identity)
                self._send(HTTPStatus.OK,
                           _json({"runs": state_counts(runs)}),
                           "application/json")
                return
            if path == "/reporting":
                days = _window(query)
                windowed = data.windowed_runs(identity, days=days)
                rows = data.reporting_rows(identity, days=days,
                                           runs=windowed)
                by_repo: dict[str, list[Run]] = {}
                for run in windowed:
                    by_repo.setdefault(run.repo_url, []).append(run)
                self._send(HTTPStatus.OK,
                           render_reporting(viewer_id=identity.owner_id,
                                            aggregates=rows,
                                            window_days=days,
                                            runs_by_repo=by_repo).encode("utf-8"),
                           "text/html; charset=utf-8")
                return
            if path == "/reporting/data":
                days = _window(query)
                rows = data.reporting_rows(identity, days=days)
                self._send(HTTPStatus.OK,
                           _json({"aggregates": aggregate_payload(rows)}),
                           "application/json")
                return
            if is_stream:
                run_id = path[len("/runs/"):-len("/events")]
                self._stream(identity, run_id, session_id)
                return
            if path.startswith("/runs/"):
                run_id = path[len("/runs/"):]
                found = data.run_for(identity, run_id)
                if found is None:
                    self._send(HTTPStatus.NOT_FOUND,
                               _json({"error": "unknown run"}),
                               "application/json")
                    return
                run, steps = found
                feedback = data.feedback(run, identity)
                commit_sha = (getattr(run, "commit_sha", None)
                              or (run.overrides or {}).get("commit_sha"))
                self._send(HTTPStatus.OK, render_per_run(
                    viewer_id=identity.owner_id, run=run, steps=steps,
                    logs=data.run_logs(run, steps, identity),
                    feedback=feedback,
                    gate_verdicts=data.gate_verdicts(steps),
                    lease_held=lease_held(run),
                    re_adopted=bool(feedback),
                    commit_sha=commit_sha,
                ).encode("utf-8"), "text/html; charset=utf-8")
                return
            self._send(HTTPStatus.NOT_FOUND, _json({"error": "not found"}),
                       "application/json")

        def _write_frame(self, event_type: str,
                         payload: dict[str, Any]) -> None:
            frame = dict(payload)
            frame["type"] = event_type
            self.wfile.write(
                f"data: {json.dumps(frame)}\n\n".encode("utf-8"))
            self.wfile.flush()

        def _stream(self, identity: Identity, run_id: str,
                    session_id: str) -> None:
            snapshot = view_source.run_snapshot(identity, run_id)
            if snapshot is None:
                self._send(HTTPStatus.NOT_FOUND,
                           _json({"error": "unknown run"}),
                           "application/json")
                return
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            try:
                self._write_frame("snapshot", snapshot)
                last = _fingerprint(snapshot)
                if snapshot.get("terminal"):
                    self._write_frame("terminal", snapshot)
                    return
                next_heartbeat = time.monotonic() + heartbeat_interval
                while True:
                    time.sleep(poll_interval)
                    if sessions.identity(session_id) is None:
                        self._write_frame(
                            "terminal",
                            {"run_id": run_id, "state": None,
                             "terminal": True})
                        return
                    current = view_source.run_snapshot(identity, run_id)
                    if current is None:
                        self._write_frame(
                            "terminal",
                            {"run_id": run_id, "state": None,
                             "terminal": True})
                        return
                    fingerprint = _fingerprint(current)
                    now = time.monotonic()
                    if fingerprint != last:
                        self._write_frame("change", current)
                        last = fingerprint
                        if current.get("terminal"):
                            self._write_frame("terminal", current)
                            return
                    elif now >= next_heartbeat:
                        self.wfile.write(b":hb\n\n")
                        self.wfile.flush()
                        next_heartbeat = now + heartbeat_interval
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass

        def do_POST(self) -> None:
            path = (urlsplit(self.path).path.rstrip("/") or "/")
            if path == "/login":
                self._login()
                return
            if path == "/logout":
                self._logout()
                return
            self._send(HTTPStatus.NOT_FOUND, _json({"error": "not found"}),
                       "application/json")

    return Handler


def _window(query: dict[str, list[str]]) -> int:
    raw = (query.get("window") or ["30"])[0]
    try:
        value = int(raw)
    except ValueError:
        return 30
    return value if value in WINDOWS else 30


class _ReuseSafeServer(ThreadingHTTPServer):
    allow_reuse_address = True


def serve_cluster_viz(store: RunStore | None, port: int = 0,
                      host: str = "127.0.0.1", *,
                      token_map: TokenMap | None = None,
                      session_map: SessionMap | None = None,
                      source: ViewSource | None = None,
                      store_factory: "Callable[[Identity | None], RunStore] | None"
                      = None,
                      poll_interval: float = DEFAULT_POLL_INTERVAL,
                      heartbeat_interval: float = DEFAULT_HEARTBEAT_INTERVAL
                      ) -> tuple[_ReuseSafeServer, threading.Thread]:
    tokens = (token_map if token_map is not None
              else viewer_token_map_from_env())
    sessions = session_map if session_map is not None else SessionMap()
    httpd = _ReuseSafeServer(
        (host, port),
        _handler_class(store, tokens, sessions=sessions, source=source,
                       store_factory=store_factory,
                       poll_interval=poll_interval,
                       heartbeat_interval=heartbeat_interval))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, thread


def serve_cluster_viz_at(path: str | Path, port: int = 8000,
                         host: str = "127.0.0.1", *,
                         token_map: TokenMap | None = None
                         ) -> tuple[_ReuseSafeServer, threading.Thread]:
    store = RunStore(path, read_only=True)
    return serve_cluster_viz(store, port, host=host, token_map=token_map)


def serve_cluster_viz_api(api_url: str, port: int = 8000,
                          host: str = "127.0.0.1", *,
                          token_map: TokenMap | None = None
                          ) -> tuple[_ReuseSafeServer, threading.Thread]:
    """Serve the deployed viz, forwarding each viewer's own bearer token.

    ``RunApiStore`` is built per request from the authenticated identity so a
    viewer can only ever read its own tenant/owner scope; no shared service
    token is used and unauthenticated routes never build a client.
    """
    from fabriek.cluster.api_client import RunApiStore
    from fabriek.cluster.workers import ApiClient

    def factory(identity: Identity | None) -> RunStore:
        token = identity.token if identity is not None else None
        return RunApiStore(ApiClient(api_url, token=token))

    return serve_cluster_viz(None, port, host=host, token_map=token_map,
                             store_factory=factory)

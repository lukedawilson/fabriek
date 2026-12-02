"""Central viz for cluster mode: landing, live run, and reporting.

Every read goes through :class:`ClusterViewData`, which takes the viewer id
and filters on owner id. The first slice self-declares the viewer at the
network boundary (``X-Fabriek-Viewer``); a later Entra ingress overwrites the
same value and nothing downstream changes (FD-6, NFR-6.2).

The markup reuses the existing Carbon conventions (``cds-*`` elements and
``--cds-*`` tokens). Interactive elements carry ``data-testid`` attributes so
automation can drive the views.
"""

from __future__ import annotations

import json
import os
import threading
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import parse_qs, quote, urlsplit

from fabriek.cluster.run_store import Run, RunState, RunStore, StepRecord
from fabriek.viz.server import (_VENDOR_DIR, _VENDOR_NAME_RE, _vendor_files)

CARBON_SCRIPTS = ("ui-shell", "notification", "tile", "tag", "button",
                  "data-table", "checkbox", "link")

VIEWER_HEADER = "X-Fabriek-Viewer"
WINDOWS = (7, 30, 90)


def viewer_from(*, headers: Any = None, query: dict[str, list[str]] | None = None
                ) -> str:
    """Resolve the self-declared viewer id at the network boundary."""
    if headers is not None:
        value = headers.get(VIEWER_HEADER) or headers.get(VIEWER_HEADER.lower())
        if value:
            return value.strip()
    if query and query.get("viewer"):
        return query["viewer"][0].strip()
    return ""


def _esc(value: Any) -> str:
    text = "" if value is None else str(value)
    return (text.replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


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
    """The only read path: every method takes viewer_id and filters on owner."""

    def __init__(self, store: RunStore):
        self.store = store

    def runs_for(self, viewer_id: str) -> list[Run]:
        if not viewer_id:
            return []
        return self.store.list_runs(owner_id=viewer_id)

    def run_for(self, viewer_id: str, run_id: str
                ) -> tuple[Run, list[StepRecord]] | None:
        if not viewer_id:
            return None
        run = self.store.get_run(run_id)
        if run is None or run.owner_id != viewer_id:
            return None
        return run, self.store.steps_for_run(run_id)

    def run_events(self, run: Run) -> list[dict[str, Any]]:
        return self.store.events_for_run(run.run_id)

    def audit_events(self, run: Run) -> list[dict[str, Any]]:
        from fabriek.cluster.git_ops import run_audit_path
        from fabriek.cluster.report import read_audit

        explicit = (run.overrides or {}).get("audit_path")
        return read_audit(explicit or run_audit_path(run.run_id))

    def gate_verdicts(self, steps: Iterable[StepRecord]) -> dict[str, str]:
        return {step.step_name: step.gate_verdict for step in steps
                if step.gate_verdict}

    def feedback(self, run: Run) -> list[str]:
        return [str(event.get("detail"))
                for event in self.run_events(run)
                if event.get("detail")
                and "re-adopt" in str(event.get("detail")).lower()]

    def run_logs(self, run: Run, steps: Iterable[StepRecord]) -> list[str]:
        """Step logs from their recorded refs, else the pod audit trail."""
        lines: list[str] = []
        for step in steps:
            if not step.log_ref:
                continue
            path = Path(step.log_ref)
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

    def reporting_rows(self, viewer_id: str, *, days: int = 30,
                       now: datetime | None = None) -> list[RepoAggregate]:
        if not viewer_id:
            return []
        current = now or datetime.now(timezone.utc)
        cutoff = current - timedelta(days=days)
        rows: dict[str, list[Run]] = {}
        for run in self.store.list_runs(owner_id=viewer_id):
            try:
                created = datetime.fromisoformat(run.created_at)
            except ValueError:
                continue
            if created < cutoff:
                continue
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


def _state_chip(state: RunState) -> str:
    return (f'<cds-tag type="{"green" if state is RunState.COMPLETED else "gray"}" '
            f'data-testid="state-chip">{_esc(state.value)}</cds-tag>')


_THEMES_CSS: str | None = None


def _themes_css() -> str:
    global _THEMES_CSS
    if _THEMES_CSS is None:
        with open(os.path.join(_VENDOR_DIR, "themes.css"),
                  encoding="ascii") as handle:
            _THEMES_CSS = handle.read()
    return _THEMES_CSS


def _page(title: str, body: str, viewer_id: str) -> str:
    scripts = "".join(
        f'<script type="module" src="/vendor/{name}.min.js"></script>'
        for name in CARBON_SCRIPTS)
    return f"""<!doctype html>
<html lang="en" data-theme="dark" class="cds-theme-zone-g100">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(title)}</title>
<style>{_themes_css()}</style>
{scripts}
</head>
<body class="cds-theme-zone-g100">
<header data-testid="viz-header">
<span data-testid="viewer-identity">{_esc(viewer_id or "anonymous viewer")}</span>
<a href="/reporting" data-testid="reporting-link">Reporting</a>
<cds-button data-testid="theme-toggle" kind="ghost" size="sm">Theme</cds-button>
</header>
<main>{body}</main>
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


def render_run_card(run: Run) -> str:
    progress = "completed" if run.state is RunState.COMPLETED else "in progress"
    return f"""<article class="run-card" data-testid="run-card">
<div data-testid="run-repo">{_esc(run.repo_url)}</div>
<div data-testid="run-ref">{_esc(run.git_ref)}</div>
{_state_chip(run.state)}
<div data-testid="run-age">{_esc(age(run.created_at))}</div>
<div data-testid="run-progress">{progress}</div>
<a href="/runs/{quote(run.run_id)}" data-testid="run-link">Open run</a>
</article>"""


def render_landing(viewer_id: str, runs: Iterable[Run]) -> str:
    cards = "".join(render_run_card(run) for run in runs)
    body = f"""<section data-testid="run-list">{cards or '<p>No runs yet.</p>'}</section>
<aside data-testid="submit-hint"><code>fabriek &lt;pipeline.yaml&gt; --cluster</code></aside>"""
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


def render_per_run(*, viewer_id: str, run: Run, steps: Iterable[StepRecord],
                   logs: Iterable[str] = (), feedback: Iterable[str] = (),
                   gate_verdicts: dict[str, str] | None = None,
                   lease_held: bool = False,
                   re_adopted: bool = False) -> str:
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
<section data-testid="step-timeline"><table><tbody>{rows}</tbody></table></section>
<section data-testid="log-pane"><pre>{_esc(log_text)}</pre>
<span data-testid="lease-state">{'live' if lease_held else 'idle'}</span></section>
<section data-testid="gate-panel"><ul>{gates or '<li>No gates.</li>'}</ul></section>
<section data-testid="sync-back-panel"><span data-testid="sync-branch">{_esc(run.branch or 'not pushed')}</span></section>
<ul data-testid="feedback-list">{notes}</ul>"""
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
<select data-testid="time-window-filter">{options}<option value="custom">custom</option></select>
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


def _handler_class(store: RunStore) -> type[BaseHTTPRequestHandler]:
    data = ClusterViewData(store)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_args) -> None:
            pass

        def _viewer(self, query: dict[str, list[str]]) -> str:
            return viewer_from(headers=self.headers, query=query)

        def _send(self, status: int, body: bytes,
                  content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _vendor_file(self, name: str) -> None:
            if not _VENDOR_NAME_RE.match(name) or "/" in name:
                self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")
                return
            try:
                files = _vendor_files()
            except OSError:
                self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")
                return
            if name not in files:
                self._send(HTTPStatus.NOT_FOUND, b"not found", "text/plain")
                return
            with open(os.path.join(_VENDOR_DIR, name), encoding="ascii") as fh:
                body = fh.read().encode("ascii")
            mime = ("text/javascript" if name.endswith(".js")
                    else "text/css")
            self._send(HTTPStatus.OK, body, mime)

        def do_GET(self) -> None:
            parsed = urlsplit(self.path)
            path = parsed.path.rstrip("/") or "/"
            query = parse_qs(parsed.query)
            if path.startswith("/vendor/"):
                self._vendor_file(path[len("/vendor/"):])
                return
            viewer = self._viewer(query)
            if path == "/":
                runs = data.runs_for(viewer)
                self._send(HTTPStatus.OK,
                           render_landing(viewer, runs).encode("utf-8"),
                           "text/html; charset=utf-8")
                return
            if path == "/runs/data":
                runs = data.runs_for(viewer)
                self._send(HTTPStatus.OK,
                           _json({"runs": state_counts(runs)}),
                           "application/json")
                return
            if path == "/reporting":
                days = _window(query)
                rows = data.reporting_rows(viewer, days=days)
                runs = data.runs_for(viewer)
                by_repo: dict[str, list[Run]] = {}
                for run in runs:
                    by_repo.setdefault(run.repo_url, []).append(run)
                self._send(HTTPStatus.OK,
                           render_reporting(viewer_id=viewer, aggregates=rows,
                                            window_days=days,
                                            runs_by_repo=by_repo).encode("utf-8"),
                           "text/html; charset=utf-8")
                return
            if path == "/reporting/data":
                days = _window(query)
                rows = data.reporting_rows(viewer, days=days)
                self._send(HTTPStatus.OK,
                           _json({"aggregates": aggregate_payload(rows)}),
                           "application/json")
                return
            if path.startswith("/runs/"):
                run_id = path[len("/runs/"):]
                found = data.run_for(viewer, run_id)
                if found is None:
                    self._send(HTTPStatus.NOT_FOUND,
                               b'{"error": "unknown run"}', "application/json")
                    return
                run, steps = found
                feedback = data.feedback(run)
                self._send(HTTPStatus.OK, render_per_run(
                    viewer_id=viewer, run=run, steps=steps,
                    logs=data.run_logs(run, steps),
                    feedback=feedback,
                    gate_verdicts=data.gate_verdicts(steps),
                    lease_held=run.worker_id is not None,
                    re_adopted=bool(feedback),
                ).encode("utf-8"), "text/html; charset=utf-8")
                return
            self._send(HTTPStatus.NOT_FOUND, b'{"error": "not found"}',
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


def serve_cluster_viz(store: RunStore, port: int = 0,
                      host: str = "127.0.0.1"
                      ) -> tuple[_ReuseSafeServer, threading.Thread]:
    httpd = _ReuseSafeServer((host, port), _handler_class(store))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, thread


def serve_cluster_viz_at(path: str | Path, port: int = 8000,
                         host: str = "127.0.0.1"
                         ) -> tuple[_ReuseSafeServer, threading.Thread]:
    store = RunStore(path, read_only=True)
    return serve_cluster_viz(store, port, host=host)

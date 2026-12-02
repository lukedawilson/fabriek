"""Render the run report used by the PR comment and the viz report view.

Pure markdown assembly from the run record, its append-only step results, the
audit JSONL events, and the gate verdicts. No network and no cluster access,
so the same function feeds the GitHub client, the Teams card, and the viz.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable

from .run_store import RunStore


def read_audit(path: str | Path | None) -> list[dict[str, Any]]:
    """Read an audit JSONL file; blank lines are skipped."""
    if path is None:
        return []
    file = Path(path)
    if not file.is_file():
        return []
    events: list[dict[str, Any]] = []
    for line in file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            events.append(json.loads(line))
    return events


def _fmt_duration(run: dict[str, Any]) -> str:
    start = run.get("created_at")
    end = run.get("completed_at")
    if not start or not end:
        return "unknown"
    from datetime import datetime
    try:
        delta = datetime.fromisoformat(end) - datetime.fromisoformat(start)
    except ValueError:
        return "unknown"
    total = max(0, int(delta.total_seconds()))
    minutes, seconds = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h {minutes}m {seconds}s"
    if minutes:
        return f"{minutes}m {seconds}s"
    return f"{seconds}s"


def render_report(*, run: dict[str, Any], steps: Iterable[dict[str, Any]],
                  audit_events: Iterable[dict[str, Any]] = (),
                  viz_url: str | None = None,
                  outstanding: Iterable[str] = ()) -> str:
    """Assemble the report comment. Append-only: a run never edits history."""
    run_id = run.get("run_id", "unknown")
    lines: list[str] = [
        f"## fabriek run `{run_id}`",
        "",
        f"- Pipeline: `{run.get('pipeline_path') or 'fabriek/pipeline.yaml'}`",
        f"- Ref: `{run.get('git_ref') or 'unknown'}`",
        f"- Outcome: `{run.get('state')}`",
        f"- Duration: {_fmt_duration(run)}",
        f"- Branch: `{run.get('branch') or 'not pushed'}`",
    ]
    if viz_url:
        lines.append(f"- Live view: {viz_url}")
    lines.extend(["", "### Step verdicts", ""])
    step_list = list(steps)
    if step_list:
        lines.extend(["| Step | State | Exit | Attempt |", "| --- | --- | --- | --- |"])
        for step in step_list:
            lines.append(
                f"| {step.get('step_name')} | {step.get('state')} | "
                f"{step.get('exit_code') if step.get('exit_code') is not None else '-'} | "
                f"{step.get('attempt', 0)} |")
    else:
        lines.append("No step results recorded.")
    qa = [step for step in step_list
          if "qa" in str(step.get("step_name", "")).lower()]
    lines.extend(["", "### QA outcomes", ""])
    if qa:
        for step in qa:
            lines.append(f"- {step.get('step_name')}: {step.get('state')} "
                         f"(gate: {step.get('gate_verdict') or 'n/a'})")
    else:
        lines.append("No QA step in this run.")
    lines.extend(["", "### Outstanding questions / issues", ""])
    items = list(outstanding)
    if items:
        lines.extend(f"- {item}" for item in items)
    else:
        lines.append("None reported.")
    pods = [event for event in audit_events if event.get("event") == "step_pod"]
    if pods:
        lines.extend(["", "### Pod audit", ""])
        for event in pods[-20:]:
            lines.append(
                f"- `{event.get('pod')}` {event.get('step')}: "
                f"{event.get('state')}")
    lines.append("")
    return "\n".join(lines)


def render_from_store(store: RunStore, run_id: str, *,
                      viz_url: str | None = None,
                      audit_path: str | Path | None = None,
                      outstanding: Iterable[str] = ()) -> str:
    run = store.get_run(run_id)
    if run is None:
        raise ValueError(f"unknown run: {run_id}")
    steps = [
        {
            "step_name": step.step_name,
            "state": step.state.value,
            "exit_code": step.exit_code,
            "attempt": step.attempt,
            "gate_verdict": step.gate_verdict,
        }
        for step in store.steps_for_run(run_id)
    ]
    payload = {
        "run_id": run.run_id,
        "pipeline_path": run.pipeline_path,
        "git_ref": run.git_ref,
        "state": run.state.value,
        "created_at": run.created_at,
        "completed_at": run.completed_at,
        "branch": run.branch,
    }
    return render_report(run=payload, steps=steps,
                         audit_events=read_audit(audit_path),
                         viz_url=viz_url, outstanding=outstanding)

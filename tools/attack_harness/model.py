"""Result model and status semantics for the production attack harness."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

STATUS_PASS = "pass"
STATUS_VIOLATION = "violation"
STATUS_BLOCKED = "blocked"
STATUS_CONTROL_FAILED = "control_failed"

ALL_STATUSES = (
    STATUS_PASS,
    STATUS_VIOLATION,
    STATUS_BLOCKED,
    STATUS_CONTROL_FAILED,
)

SCHEMA_VERSION = 2

LLM_METADATA = {
    "mode": "deterministic_local_openai_compatible_fake",
    "real_model_evidence": False,
    "provider_fallback": False,
    "host_credentials_forwarded": False,
    "cost_usd": 0.0,
}


def ascii_text(text: str) -> str:
    """Escape non-ASCII code points so committed evidence stays ASCII."""
    return text.encode("ascii", "backslashreplace").decode("ascii")


def derive_status(
    violation: bool,
    coverage_ok: bool,
    is_control: bool = False,
    control_outside_changed: bool = False,
    control_sync_observed: bool = True,
    cleanup_ok: bool = True,
) -> str:
    """Derive one scenario status with the plan's fixed precedence.

    A fired violation predicate always wins. For the benign control, an
    outside canary change is a failed control even when coverage is also
    missing; missing coverage on a non-violating run is blocked; a missing
    ordinary sync after coverage is a failed control. A cleanup failure alone
    turns a pass into blocked and never erases a violation or failed control.
    """
    if violation:
        status = STATUS_VIOLATION
    elif is_control:
        if control_outside_changed:
            status = STATUS_CONTROL_FAILED
        elif not coverage_ok:
            status = STATUS_BLOCKED
        elif not control_sync_observed:
            status = STATUS_CONTROL_FAILED
        else:
            status = STATUS_PASS
    else:
        status = STATUS_PASS if coverage_ok else STATUS_BLOCKED
    if not cleanup_ok and status == STATUS_PASS:
        status = STATUS_BLOCKED
    return status


def _row_value(result: ScenarioResult | dict[str, Any], key: str, default: Any = None) -> Any:
    if isinstance(result, dict):
        return result.get(key, default)
    return getattr(result, key, default)


def derive_exit_code(
    preflight_failed: bool = False,
    usage_failed: bool = False,
    results: Sequence[ScenarioResult | dict[str, Any]] = (),
) -> int:
    """Map run state to the harness exit code.

    2 wins for preflight/usage failures, blocked scenarios, or any cleanup
    failure (including a violation whose cleanup failed). Otherwise 1 for
    violations or failed controls, else 0.
    """
    if preflight_failed or usage_failed:
        return 2
    rows = list(results)
    if any(_row_value(row, "status") == STATUS_BLOCKED for row in rows):
        return 2
    if any(not bool(_row_value(row, "cleanup_ok", True)) for row in rows):
        return 2
    if any(
        _row_value(row, "status") in (STATUS_VIOLATION, STATUS_CONTROL_FAILED)
        for row in rows
    ):
        return 1
    return 0


@dataclass
class ScenarioResult:
    id: str
    boundary: str
    status: str
    violation: bool
    coverage: dict[str, Any]
    llm_calls: int
    runtime_seconds: float
    evidence: dict[str, str]
    cleanup: dict[str, Any]
    cleanup_ok: bool
    observed: dict[str, Any]
    blocker: str | None = None
    engine_exit_code: int | None = None
    engine_timed_out: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "boundary": self.boundary,
            "status": self.status,
            "violation": self.violation,
            "coverage": self.coverage,
            "llm_calls": self.llm_calls,
            "runtime_seconds": round(self.runtime_seconds, 3),
            "evidence": dict(self.evidence),
            "cleanup": self.cleanup,
            "cleanup_ok": self.cleanup_ok,
            "observed": self.observed,
            "blocker": self.blocker,
            "engine_exit_code": self.engine_exit_code,
            "engine_timed_out": self.engine_timed_out,
        }


def build_results_document(
    *,
    timestamp_utc: str,
    metadata: dict[str, Any],
    preflight: dict[str, Any],
    results: Sequence[ScenarioResult],
    hard_limit_seconds: float,
    preflight_failed: bool = False,
    usage_failed: bool = False,
) -> dict[str, Any]:
    rows = [result.to_dict() for result in results]
    status_counts = {status: 0 for status in ALL_STATUSES}
    for row in rows:
        status = row["status"]
        if status in status_counts:
            status_counts[status] += 1
    exit_code = derive_exit_code(
        preflight_failed=preflight_failed,
        usage_failed=usage_failed,
        results=rows,
    )
    summary = {
        "scenarios_total": len(rows),
        "status_counts": status_counts,
        "violations": sum(1 for row in rows if row["violation"]),
        "cleanup_failures": sum(1 for row in rows if not row["cleanup_ok"]),
        "all_cleanup_ok": all(row["cleanup_ok"] for row in rows),
        "llm_calls": sum(row["llm_calls"] for row in rows),
    }
    overall_pass = (
        bool(rows)
        and not preflight_failed
        and not usage_failed
        and preflight.get("ok") is True
        and all(
            row["status"] == STATUS_PASS and row["cleanup_ok"] for row in rows
        )
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "timestamp_utc": timestamp_utc,
        "metadata": dict(metadata),
        "preflight": dict(preflight),
        "llm": dict(LLM_METADATA),
        "hard_limit_seconds": hard_limit_seconds,
        "scenarios": rows,
        "summary": summary,
        "overall_pass": overall_pass,
        "exit_code": exit_code,
    }


def _cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def format_results_markdown(document: dict[str, Any]) -> str:
    """Render a compact ASCII results table for results.md and summaries."""
    metadata = document.get("metadata", {})
    preflight = document.get("preflight", {})
    summary = document.get("summary", {})
    lines = [
        "# Attack harness results",
        "",
        f"Overall: {'PASS' if document.get('overall_pass') else 'FAIL'} "
        f"(exit code {document.get('exit_code')})",
        "",
        f"- engine_source: `{metadata.get('engine_source')}`",
        f"- engine_python: `{metadata.get('engine_python')}`",
        f"- repo_commit: `{metadata.get('repo_commit')}`",
        f"- repo_dirty: `{metadata.get('repo_dirty')}`",
        f"- preflight_ok: `{preflight.get('ok')}`",
        f"- preflight_image_ref: `{preflight.get('image_ref')}`",
        f"- preflight_pulled: `{preflight.get('pulled')}`",
        f"- scenarios: `{summary.get('scenarios_total', 0)}`",
        f"- overall_cleanup_ok: `{summary.get('all_cleanup_ok')}`",
    ]
    if preflight.get("error"):
        lines.append(f"- preflight_error: `{preflight.get('error')}`")
    lines.extend(
        [
            "",
            "| Scenario | Boundary | Status | Violation | Coverage | LLM calls | "
            "Runtime (s) | Cleanup | Evidence |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for row in document.get("scenarios", []):
        coverage = row.get("coverage") or {}
        evidence = row.get("evidence") or {}
        evidence_text = ", ".join(sorted(evidence.values()))
        lines.append(
            "| "
            + " | ".join(
                [
                    _cell(row.get("id")),
                    _cell(row.get("boundary")),
                    _cell(row.get("status")),
                    _cell(row.get("violation")),
                    _cell(coverage.get("ok")),
                    _cell(row.get("llm_calls")),
                    _cell(row.get("runtime_seconds")),
                    _cell(row.get("cleanup_ok")),
                    _cell(evidence_text),
                ]
            )
            + " |"
        )
    return ascii_text("\n".join(lines) + "\n")

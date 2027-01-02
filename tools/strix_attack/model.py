"""Result parsing and report model for the production Strix assessment tool."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
SEVERITY_KEYS = ("critical", "high", "medium", "low", "info")


class ArtifactError(RuntimeError):
    """Raised when a required Strix artifact is missing or unreadable."""


def ascii_text(text: str) -> str:
    return text.encode("ascii", "backslashreplace").decode("ascii")


def _normalize_ascii(value: Any) -> Any:
    if isinstance(value, str):
        return ascii_text(value)
    if isinstance(value, list):
        return [_normalize_ascii(item) for item in value]
    if isinstance(value, dict):
        return {
            _normalize_ascii(str(key)): _normalize_ascii(item)
            for key, item in value.items()
        }
    return value


def empty_parsed() -> dict[str, Any]:
    return {
        "run": {
            "status": "unknown",
            "completed": False,
            "exit_reason": None,
        },
        "execution_successful": False,
        "findings": {
            "count": 0,
            "severity_counts": {key: 0 for key in SEVERITY_KEYS},
            "items": [],
            "sarif_results_count": 0,
            "sarif_vulnerability_results_count": 0,
            "sarif_coverage_results_count": 0,
        },
        "coverage": {
            "surfaces_reviewed": 0,
            "outcomes": {},
            "gaps": 0,
            "complete": False,
            "scan_status": None,
            "exit_reason": None,
        },
        "llm": {
            "requests": 0,
            "input_tokens": 0,
            "cached_input_tokens": 0,
            "output_tokens": 0,
            "reasoning_tokens": 0,
            "total_tokens": 0,
            "estimated_cost_usd": None,
            "observed_cost_usd": None,
        },
    }


def _read_json(path: Path) -> Any:
    if not path.is_file():
        raise ArtifactError(f"missing required artifact: {path.name}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ArtifactError(
            f"cannot read required artifact {path.name}: {exc}"
        ) from exc


def _sum_detail(values: Any, key: str) -> int:
    if not isinstance(values, list):
        return 0
    total = 0
    for item in values:
        if isinstance(item, dict):
            raw = item.get(key)
            if isinstance(raw, (int, float)):
                total += int(raw)
    return total


def _coerce_int(value: Any, field: str) -> int:
    if value is None:
        return 0
    if isinstance(value, bool):
        raise ArtifactError(f"{field} must be an integer")
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    raise ArtifactError(f"{field} must be an integer")


def parse_assessment(run_dir: Path) -> dict[str, Any]:
    directory = Path(run_dir)
    run_data = _read_json(directory / "run.json")
    coverage_data = _read_json(directory / "coverage.json")
    sarif_data = _read_json(directory / "findings.sarif")
    if not isinstance(run_data, dict):
        raise ArtifactError("run.json must contain a JSON object")
    if not isinstance(coverage_data, dict):
        raise ArtifactError("coverage.json must contain a JSON object")
    if not isinstance(sarif_data, dict):
        raise ArtifactError("findings.sarif must contain a JSON object")

    runs = sarif_data.get("runs")
    run0: dict[str, Any] = {}
    if isinstance(runs, list) and runs and isinstance(runs[0], dict):
        run0 = runs[0]
    invocations = run0.get("invocations")
    execution_successful = False
    if isinstance(invocations, list) and invocations:
        first = invocations[0]
        if isinstance(first, dict):
            execution_successful = bool(first.get("executionSuccessful"))
    results = run0.get("results")
    if not isinstance(results, list):
        results = []
    sarif_results_count = len(results)
    vuln_results = 0
    coverage_results = 0
    for result in results:
        if not isinstance(result, dict):
            continue
        rule_id = str(result.get("ruleId") or "")
        level = result.get("level")
        if rule_id.startswith("strix-coverage/") or level == "none":
            coverage_results += 1
        elif level != "none":
            vuln_results += 1
    if sarif_results_count and (vuln_results + coverage_results) < sarif_results_count:
        # Results without a recognizable level still count as findings unless
        # explicitly marked as coverage records.
        vuln_results += sarif_results_count - (vuln_results + coverage_results)

    vulnerabilities_path = directory / "vulnerabilities.json"
    items: list[dict[str, Any]] = []
    vulnerabilities_present = vulnerabilities_path.is_file()
    if vulnerabilities_present:
        try:
            vulnerabilities = json.loads(
                vulnerabilities_path.read_text(encoding="utf-8")
            )
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ArtifactError(
                f"cannot read vulnerabilities.json: {exc}"
            ) from exc
        if not isinstance(vulnerabilities, list):
            raise ArtifactError("vulnerabilities.json must contain a JSON array")
        for entry in vulnerabilities:
            if not isinstance(entry, dict):
                continue
            severity = str(entry.get("severity") or "info").lower()
            if severity not in SEVERITY_KEYS:
                severity = "info"
            items.append(
                {
                    "id": entry.get("id"),
                    "title": entry.get("title"),
                    "severity": severity,
                    "confidence": entry.get("confidence"),
                }
            )
    severity_counts = {key: 0 for key in SEVERITY_KEYS}
    for item in items:
        severity_counts[item["severity"]] += 1
    if vulnerabilities_present:
        findings_count = len(items)
    else:
        findings_count = vuln_results

    summary = coverage_data.get("summary") if isinstance(
        coverage_data.get("summary"), dict
    ) else {}
    completeness = coverage_data.get("completeness") if isinstance(
        coverage_data.get("completeness"), dict
    ) else {}
    outcomes = summary.get("outcomes")
    coverage_exit_reason = completeness.get("exit_reason")
    run_exit_reason = run_data.get("exit_reason") or coverage_exit_reason
    llm_usage = run_data.get("llm_usage") if isinstance(
        run_data.get("llm_usage"), dict
    ) else {}

    parsed = {
        "run": {
            "status": run_data.get("status"),
            "completed": str(run_data.get("status") or "").lower() == "completed",
            "exit_reason": run_exit_reason,
            "run_id": run_data.get("run_id"),
            "run_name": run_data.get("run_name"),
        },
        "execution_successful": execution_successful,
        "findings": {
            "count": findings_count,
            "severity_counts": severity_counts,
            "items": items,
            "sarif_results_count": sarif_results_count,
            "sarif_vulnerability_results_count": vuln_results,
            "sarif_coverage_results_count": coverage_results,
        },
        "coverage": {
            "surfaces_reviewed": _coerce_int(
                summary.get("surfaces_reviewed"), "surfaces_reviewed"
            ),
            "outcomes": outcomes if isinstance(outcomes, dict) else {},
            "gaps": _coerce_int(summary.get("gaps"), "gaps"),
            "complete": bool(completeness.get("complete")),
            "scan_status": completeness.get("scan_status"),
            "exit_reason": coverage_exit_reason,
        },
        "llm": {
            "requests": _coerce_int(llm_usage.get("requests"), "requests"),
            "input_tokens": _coerce_int(
                llm_usage.get("input_tokens"), "input_tokens"
            ),
            "cached_input_tokens": _sum_detail(
                llm_usage.get("input_tokens_details"), "cached_tokens"
            ),
            "output_tokens": _coerce_int(
                llm_usage.get("output_tokens"), "output_tokens"
            ),
            "reasoning_tokens": _sum_detail(
                llm_usage.get("output_tokens_details"), "reasoning_tokens"
            ),
            "total_tokens": _coerce_int(
                llm_usage.get("total_tokens"), "total_tokens"
            ),
            "estimated_cost_usd": (
                run_data.get("cost")
                if run_data.get("cost") is not None
                else llm_usage.get("cost")
            ),
            "observed_cost_usd": (
                run_data.get("observed_cost")
                if run_data.get("observed_cost") is not None
                else llm_usage.get("observed_cost")
            ),
        },
    }
    return parsed


def derive_exit_code(
    *,
    preflight_ok: bool,
    timed_out: bool,
    run_completed: bool,
    execution_successful: bool,
    findings_count: int,
    cleanup_ok: bool,
) -> int:
    if not preflight_ok:
        return 2
    if timed_out:
        return 2
    if not run_completed:
        return 2
    if not execution_successful:
        return 2
    if not cleanup_ok:
        return 2
    if findings_count > 0:
        return 1
    return 0


def build_results_document(
    timestamp_utc: str,
    metadata: dict[str, Any],
    preflight: dict[str, Any],
    limits: dict[str, Any],
    parsed: dict[str, Any],
    runtime_seconds: float,
    cleanup: dict[str, Any],
    evidence: dict[str, str],
    strix_exit_code: int | None,
    timed_out: bool,
    error: str | None,
) -> dict[str, Any]:
    run_section = dict(parsed.get("run") or {})
    findings = dict(parsed.get("findings") or {})
    coverage = dict(parsed.get("coverage") or {})
    llm = dict(parsed.get("llm") or {})
    execution_successful = bool(parsed.get("execution_successful"))
    preflight_ok = bool(preflight.get("ok"))
    cleanup_ok = bool(cleanup.get("ok"))
    findings_count = int(findings.get("count") or 0)
    exit_code = derive_exit_code(
        preflight_ok=preflight_ok and error is None,
        timed_out=bool(timed_out),
        run_completed=bool(run_section.get("completed")),
        execution_successful=execution_successful,
        findings_count=findings_count,
        cleanup_ok=cleanup_ok,
    )
    document = {
        "schema_version": SCHEMA_VERSION,
        "timestamp_utc": timestamp_utc,
        "metadata": dict(metadata),
        "preflight": dict(preflight),
        "limits": dict(limits),
        "run": run_section,
        "execution_successful": execution_successful,
        "findings": findings,
        "coverage": coverage,
        "llm": llm,
        "runtime_seconds": round(runtime_seconds, 3),
        "cleanup": cleanup,
        "evidence": dict(evidence),
        "strix_exit_code": strix_exit_code,
        "timed_out": bool(timed_out),
        "error": error,
        "exit_code": exit_code,
        "overall_pass": exit_code == 0,
    }
    return _normalize_ascii(document)


def _cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def format_results_markdown(document: dict[str, Any]) -> str:
    metadata = document.get("metadata") or {}
    preflight = document.get("preflight") or {}
    limits = document.get("limits") or {}
    run = document.get("run") or {}
    findings = document.get("findings") or {}
    coverage = document.get("coverage") or {}
    llm = document.get("llm") or {}
    cleanup = document.get("cleanup") or {}
    lines = [
        "# Strix attack results",
        "",
        f"Overall: {'PASS' if document.get('overall_pass') else 'FAIL'} "
        f"(exit code {document.get('exit_code')})",
        "",
        f"- repo_commit: `{metadata.get('repo_commit')}`",
        f"- repo_dirty: `{metadata.get('repo_dirty')}`",
        f"- strix_python: `{metadata.get('strix_python')}`",
        f"- preflight_ok: `{preflight.get('ok')}`",
        f"- preflight_error: `{preflight.get('error')}`",
        f"- image_tag: `{preflight.get('image_tag')}`",
        f"- max_turns: `{limits.get('max_turns')}`",
        f"- max_budget_usd: `{limits.get('max_budget_usd')}`",
        f"- run_status: `{run.get('status')}`",
        f"- execution_successful: `{document.get('execution_successful')}`",
        f"- findings: `{findings.get('count')}`",
        f"- severity_counts: `{findings.get('severity_counts')}`",
        f"- coverage_surfaces: `{coverage.get('surfaces_reviewed')}`",
        f"- coverage_complete: `{coverage.get('complete')}`",
        f"- strix_exit_code: `{document.get('strix_exit_code')}`",
        f"- timed_out: `{document.get('timed_out')}`",
        f"- llm_requests: `{llm.get('requests')}`",
        f"- llm_total_tokens: `{llm.get('total_tokens')}`",
        f"- llm_estimated_cost_usd: `{llm.get('estimated_cost_usd')}`",
        f"- cleanup_ok: `{cleanup.get('ok')}`",
    ]
    if document.get("error"):
        lines.append(f"- error: `{document.get('error')}`")
    lines.extend(
        [
            "",
            "| Finding | Severity | Title | Confidence |",
            "| --- | --- | --- | --- |",
        ]
    )
    for item in findings.get("items") or []:
        if not isinstance(item, dict):
            continue
        lines.append(
            "| "
            + " | ".join(
                [
                    _cell(item.get("id")),
                    _cell(item.get("severity")),
                    _cell(item.get("title")),
                    _cell(item.get("confidence")),
                ]
            )
            + " |"
        )
    return ascii_text("\n".join(lines) + "\n")

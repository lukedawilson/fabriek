"""The LLM security scan runs on pull requests, main pushes, schedule, and dispatch."""
from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "security-llm.yml"
SHA_PIN = re.compile(r"^[^@]+@[0-9a-f]{40}$")
PATHS_IGNORE = [
    "**/*.md",
    "docs/**",
    "planning-docs/**",
    "aidlc-docs/**",
    "brainstorming/**",
    "LICENSE",
]


def load_workflow() -> dict:
    assert WORKFLOW.is_file(), f"missing workflow: {WORKFLOW}"
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(data, dict), "workflow must be a mapping"
    return data


def triggers(workflow: dict) -> dict:
    value = workflow.get("on")
    if value is None:
        value = workflow.get(True)
    assert isinstance(value, dict)
    return value


def jobs(workflow: dict) -> dict:
    value = workflow.get("jobs")
    assert isinstance(value, dict)
    return value


def steps(job: dict) -> list[dict]:
    value = job.get("steps")
    assert isinstance(value, list)
    return value


def test_llm_scan_runs_on_pull_requests_and_main_pushes() -> None:
    assert not (ROOT / ".github" / "workflows"
                / "security-llm-pilot.yml").exists()
    workflow = load_workflow()
    assert workflow["name"] == "Security LLM scan"
    trigger_map = triggers(workflow)
    assert set(trigger_map) == {
        "push", "pull_request", "schedule", "workflow_dispatch"}
    assert trigger_map["push"]["branches"] == ["main"]
    assert trigger_map["push"]["paths-ignore"] == PATHS_IGNORE
    assert trigger_map["pull_request"]["paths-ignore"] == PATHS_IGNORE


def test_llm_scan_has_minimal_permissions_and_no_continue_on_error() -> None:
    workflow = load_workflow()
    assert workflow.get("permissions") == {}
    job = jobs(workflow)["datadog-saist"]
    assert job["permissions"] == {
        "actions": "read",
        "contents": "read",
        "security-events": "write",
    }
    assert "continue-on-error" not in job
    assert all("continue-on-error" not in step for step in steps(job))


def test_llm_scan_uses_deepseek_secret_only_in_scan_step() -> None:
    raw = WORKFLOW.read_text(encoding="utf-8")
    references = re.findall(r"secrets\.[A-Za-z0-9_]+", raw)
    assert references == ["secrets.DEEPSEEK_API_KEY"]
    job = jobs(load_workflow())["datadog-saist"]
    scan = next(step for step in steps(job)
                if step.get("name") == "Run bounded datadog-saist scan")
    assert scan["env"] == {"OPENAI_API_KEY": "${{ secrets.DEEPSEEK_API_KEY }}"}
    assert "security/datadog_saist/run_scan.py" in scan["run"]
    assert "--artifacts-dir artifacts/datadog-saist" in scan["run"]


def test_llm_scan_actions_are_commit_pinned_and_upload_always() -> None:
    job = jobs(load_workflow())["datadog-saist"]
    uploads = [step for step in steps(job) if step.get("uses")]
    assert len(uploads) == 3
    for step in uploads:
        assert SHA_PIN.match(step["uses"]), step["uses"]
    artifact = next(step for step in uploads
                    if step["uses"].startswith("actions/upload-artifact@"))
    assert artifact["uses"].split("@")[1] == "cf430e030ddbb5b0abf93d22962f4752f3646cd9"
    assert artifact["if"] == "always()"
    assert artifact["with"]["name"] == "datadog-saist-scan-${{ github.run_id }}"
    sarif = next(step for step in uploads
                 if step["uses"].startswith("github/codeql-action/upload-sarif@"))
    assert sarif["uses"].split("@")[1] == "915412ff23e8b7659517e607487dbeae018f2934"
    assert "hashFiles('artifacts/datadog-saist/report.sarif')" in sarif["if"]
    assert sarif["with"]["category"] == "datadog-saist"


def test_no_pilot_branding_in_security_tooling() -> None:
    for relative in (
        ".github/workflows/security-llm.yml",
        "security/README.md",
        "security/datadog_saist/run_scan.py",
    ):
        text = (ROOT / relative).read_text(encoding="utf-8").lower()
        assert "pilot" not in text, relative

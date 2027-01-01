"""The LLM security pilot is bounded, advisory, and never runs on PRs."""
from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "security-llm-pilot.yml"
SHA_PIN = re.compile(r"^[^@]+@[0-9a-f]{40}$")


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


def test_pilot_runs_only_on_schedule_and_dispatch() -> None:
    workflow = load_workflow()
    assert set(triggers(workflow)) == {"schedule", "workflow_dispatch"}


def test_pilot_has_minimal_permissions_and_never_blocks() -> None:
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


def test_pilot_uses_deepseek_secret_only_in_scan_step() -> None:
    raw = WORKFLOW.read_text(encoding="utf-8")
    references = re.findall(r"secrets\.[A-Za-z0-9_]+", raw)
    assert references == ["secrets.DEEPSEEK_API_KEY"]
    job = jobs(load_workflow())["datadog-saist"]
    scan = next(step for step in steps(job) if step.get("name") == "Run bounded datadog-saist pilot")
    assert scan["env"] == {"OPENAI_API_KEY": "${{ secrets.DEEPSEEK_API_KEY }}"}
    assert "security/datadog_saist/run_scan.py" in scan["run"]
    assert "--artifacts-dir artifacts/datadog-saist" in scan["run"]


def test_pilot_actions_are_commit_pinned_and_upload_always() -> None:
    job = jobs(load_workflow())["datadog-saist"]
    uploads = [step for step in steps(job) if step.get("uses")]
    assert len(uploads) == 3
    for step in uploads:
        assert SHA_PIN.match(step["uses"]), step["uses"]
    artifact = next(step for step in uploads
                    if step["uses"].startswith("actions/upload-artifact@"))
    assert artifact["uses"].split("@")[1] == "cf430e030ddbb5b0abf93d22962f4752f3646cd9"
    assert artifact["if"] == "always()"
    sarif = next(step for step in uploads
                 if step["uses"].startswith("github/codeql-action/upload-sarif@"))
    assert sarif["uses"].split("@")[1] == "915412ff23e8b7659517e607487dbeae018f2934"
    assert "hashFiles('artifacts/datadog-saist/report.sarif')" in sarif["if"]
    assert sarif["with"]["category"] == "datadog-saist"

"""Contract tests for the manual Strix workflow."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"
WORKFLOW = WORKFLOWS_DIR / "pen-test.yml"
ZIZMOR = REPO_ROOT / "zizmor.yml"

VERIFIED_PINS = {
    "actions/checkout": "3d3c42e5aac5ba805825da76410c181273ba90b1",
    "actions/upload-artifact": "cf430e030ddbb5b0abf93d22962f4752f3646cd9",
}
SHA_PIN = re.compile(r"^[^@]+@[0-9a-f]{40}$")
FORBIDDEN_SECRETS = (
    "ANTHROPIC_API_KEY",
    "GITHUB_TOKEN",
    "GH_TOKEN",
    "AWS_SECRET_ACCESS_KEY",
    "FABRIEK_FANOUT_TOKEN",
)


def load_workflow(path: Path = WORKFLOW) -> dict:
    assert path.is_file(), f"missing workflow: {path}"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict), "workflow must be a mapping"
    return data


def triggers(workflow: dict) -> dict:
    value = workflow.get("on")
    if value is None:
        value = workflow.get(True)
    assert isinstance(value, dict), "workflow must declare a trigger mapping"
    return value


def jobs(workflow: dict) -> dict:
    value = workflow.get("jobs")
    assert isinstance(value, dict), "workflow must declare jobs"
    return value


def steps(job: dict) -> list[dict]:
    value = job.get("steps")
    assert isinstance(value, list) and value, "job must declare steps"
    return value


def step_by_uses(job: dict, prefix: str) -> dict:
    matches = [step for step in steps(job) if str(step.get("uses", "")).startswith(prefix)]
    assert len(matches) == 1, f"expected one {prefix} step, found {len(matches)}"
    return matches[0]


def step_inputs(step: dict) -> dict:
    value = step.get("with") or {}
    assert isinstance(value, dict), "with must be a mapping when present"
    return value


def test_triggers_are_workflow_dispatch_only() -> None:
    workflow = load_workflow()
    assert workflow.get("name") == "Pen test"
    declared = triggers(workflow)
    assert set(declared) == {"workflow_dispatch"}
    for forbidden in ("workflow_call", "pull_request", "push", "schedule", "issues"):
        assert forbidden not in declared


def test_permissions_are_minimal() -> None:
    workflow = load_workflow()
    assert workflow.get("permissions") == {}
    workload_jobs = jobs(workflow)
    assert set(workload_jobs) == {"strix"}
    job = workload_jobs["strix"]
    assert job.get("permissions") == {"contents": "read"}


def test_job_shape_and_timeout_are_bounded() -> None:
    workflow = load_workflow()
    job = jobs(workflow)["strix"]
    assert job.get("runs-on") == "ubuntu-latest"
    timeout = job.get("timeout-minutes")
    assert isinstance(timeout, int)
    assert 0 < timeout <= 30


def test_actions_are_commit_pinned_to_verified_shas() -> None:
    workflow = load_workflow()
    remote_actions = []
    for job_name, job in jobs(workflow).items():
        for step in steps(job):
            uses = step.get("uses")
            if not uses:
                continue
            uses = str(uses)
            if uses.startswith("./") or uses.startswith("docker://"):
                continue
            assert SHA_PIN.match(uses), f"{job_name}: action not commit-pinned: {uses}"
            action, sha = uses.rsplit("@", 1)
            if action in VERIFIED_PINS:
                assert sha == VERIFIED_PINS[action]
            remote_actions.append(action)
    assert set(remote_actions) <= set(VERIFIED_PINS)
    assert "actions/checkout" in remote_actions
    assert "actions/upload-artifact" in remote_actions


def test_checkout_has_no_persisted_credentials() -> None:
    workflow = load_workflow()
    job = jobs(workflow)["strix"]
    checkout = step_by_uses(job, "actions/checkout@")
    inputs = step_inputs(checkout)
    assert inputs.get("persist-credentials") is False or str(
        inputs.get("persist-credentials")
    ).lower() == "false"


def test_venv_installs_pinned_strix_and_uv() -> None:
    workflow = load_workflow()
    job = jobs(workflow)["strix"]
    text = "\n".join(str(step.get("run", "")) for step in steps(job))
    assert "venv" in text
    assert "strix-agent==1.8.1" in text
    assert "pip install" in text
    assert "uv" in text


def test_run_step_invokes_module_with_secret_mapping_only() -> None:
    workflow = load_workflow()
    job = jobs(workflow)["strix"]
    run_step = next(
        step for step in steps(job)
        if "tools.strix_attack" in str(step.get("run", ""))
    )
    run = str(run_step["run"])
    assert "python -m tools.strix_attack" in run
    assert "--output-dir" in run
    assert "${{ runner.temp }}" in run
    env = run_step.get("env") or {}
    assert env.get("OPENAI_API_KEY") == "${{ secrets.DEEPSEEK_API_KEY }}"
    full_text = WORKFLOW.read_text(encoding="utf-8")
    assert full_text.count("secrets.") == 1
    for name in FORBIDDEN_SECRETS:
        assert name not in full_text


def test_artifacts_and_step_summary_always_run_with_guards() -> None:
    workflow = load_workflow()
    job = jobs(workflow)["strix"]
    upload = step_by_uses(job, "actions/upload-artifact@")
    assert str(upload.get("if", "")).strip() == "always()"
    inputs = step_inputs(upload)
    assert inputs.get("if-no-files-found") == "error"
    assert "${{ runner.temp }}" in str(inputs.get("path", ""))
    assert "strix-results" in str(inputs.get("path", ""))

    summary_steps = [
        step for step in steps(job)
        if "run" in step and "GITHUB_STEP_SUMMARY" in str(step["run"])
    ]
    assert len(summary_steps) == 1
    summary = summary_steps[0]
    assert str(summary.get("if", "")).strip() == "always()"
    run = str(summary["run"])
    assert "results.md" in run
    assert "strix-results" in run
    assert "if [ -f" in run or "[ -f" in run


def test_zizmor_does_not_suppress_the_new_workflow() -> None:
    assert ZIZMOR.is_file()
    data = yaml.safe_load(ZIZMOR.read_text(encoding="utf-8"))
    rules = data.get("rules", {})
    for rule_name in ("unpinned-uses", "excessive-permissions"):
        rule = rules.get(rule_name, {}) or {}
        ignored = list(rule.get("ignore", []) or [])
        ignored += list((rule.get("config") or {}).get("ignore", []) or [])
        assert "pen-test.yml" not in ignored


def test_no_pr_or_schedule_workflow_references_strix() -> None:
    workflow_files = sorted(WORKFLOWS_DIR.glob("*.yml"))
    assert workflow_files
    references = ("pen-test.yml", "tools.strix_attack", "tools/strix_attack", "strix_attack")
    for path in workflow_files:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            continue
        declared = triggers(data)
        if "pull_request" in declared or "schedule" in declared:
            text = path.read_text(encoding="utf-8")
            for reference in references:
                assert reference not in text, (
                    f"{path.name} has a pull_request or schedule trigger and "
                    f"references {reference!r}"
                )

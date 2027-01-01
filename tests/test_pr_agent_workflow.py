"""Regression tests for the PR-Agent review workflow.

The workflow reviews pull requests with PR-Agent through the DeepSeek API.
These tests pin the properties that make it safe to run on this repo:
comment commands only answer trusted collaborators, automatic pull_request
runs skip draft and fork pull requests, the action is commit-pinned,
permissions are scoped per job, and the model configuration is the shared
DeepSeek setup.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "pr-agent.yml"

SHA_PIN = re.compile(r"^[^@]+@[0-9a-f]{40}$")

PR_AGENT_PIN = "The-PR-Agent/pr-agent@e34269a5faca6de7c5ef29b0a8eee417ee3019d0"


def load_workflow() -> dict:
    assert WORKFLOW.is_file(), f"missing workflow: {WORKFLOW}"
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(data, dict), "workflow must be a mapping"
    return data


def triggers(workflow: dict) -> dict:
    value = workflow.get("on")
    if value is None:
        # PyYAML resolves the unquoted key `on` to boolean True (YAML 1.1).
        value = workflow.get(True)
    assert isinstance(value, dict), "workflow must declare a trigger mapping"
    return value


def review_job(workflow: dict) -> dict:
    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict) and jobs, "workflow must declare jobs"
    job = jobs.get("review")
    assert isinstance(job, dict), "workflow must declare a review job"
    return job


def normalized(value: object) -> str:
    return " ".join(str(value).split())


def test_workflow_name_and_triggers() -> None:
    workflow = load_workflow()
    assert workflow.get("name") == "PR Agent"
    declared = triggers(workflow)
    assert set(declared) >= {"pull_request", "issue_comment"}

    pull_request = declared["pull_request"]
    assert pull_request.get("types") == ["opened", "reopened", "ready_for_review"]

    paths = set(pull_request.get("paths") or [])
    assert {
        "src/**",
        "tests/**",
        "tools/**",
        "fabriek/**",
        "pyproject.toml",
        "uv.lock",
        "Dockerfile*",
        ".github/workflows/**",
    } <= paths

    issue_comment = declared["issue_comment"]
    assert issue_comment.get("types") == ["created"]


def test_only_trusted_non_bot_events_run_the_review() -> None:
    workflow = load_workflow()
    job = review_job(workflow)
    condition = normalized(job.get("if"))
    assert "github.event.sender.type != 'Bot'" in condition
    assert "github.event_name == 'pull_request'" in condition
    assert "github.event.pull_request.draft == false" in condition
    assert "github.event.pull_request.head.repo.full_name == github.repository" in condition
    assert "github.event_name == 'issue_comment'" in condition
    assert "github.event.issue.pull_request != null" in condition
    assert (
        "contains(fromJSON('[\"OWNER\", \"MEMBER\", \"COLLABORATOR\"]'), "
        "github.event.comment.author_association)"
    ) in condition
    assert "github.event.comment.body" in condition and "'/'" in condition


def test_top_level_permissions_are_empty_and_job_permissions_are_scoped() -> None:
    workflow = load_workflow()
    assert workflow.get("permissions") == {}, "top-level permissions must be empty; each job opts in"
    job = review_job(workflow)
    assert job.get("permissions") == {
        "contents": "read",
        "issues": "write",
        "pull-requests": "write",
    }


def test_concurrency_cancels_superseded_runs() -> None:
    workflow = load_workflow()
    assert workflow.get("concurrency") == {
        "group": (
            "pr-agent-${{ github.event.pull_request.number || github.event.issue.number }}-"
            "${{ github.event_name == 'issue_comment' && github.event.comment.id || 'auto' }}"
        ),
        "cancel-in-progress": True,
    }


def test_workflow_is_not_suppressed_in_zizmor_config() -> None:
    config = yaml.safe_load((REPO_ROOT / "zizmor.yml").read_text(encoding="utf-8"))
    for rule in ("unpinned-uses", "excessive-permissions"):
        ignore = config.get("rules", {}).get(rule, {}).get("ignore") or []
        assert not any("pr-agent.yml" in str(entry) for entry in ignore), (
            f"{rule} must not ignore pr-agent.yml"
        )


def test_dangerous_trigger_finding_is_suppressed_inline_with_a_reason() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "# zizmor: ignore[dangerous-triggers]" in text
    assert "OWNER/MEMBER/COLLABORATOR" in text


def test_pr_agent_action_is_commit_pinned() -> None:
    workflow = load_workflow()
    job = review_job(workflow)
    steps = job.get("steps")
    assert isinstance(steps, list) and steps, "review job must declare steps"
    matches = [s for s in steps if str(s.get("uses", "")).startswith("The-PR-Agent/pr-agent@")]
    assert len(matches) == 1, "expected one PR-Agent step"
    assert matches[0]["uses"] == PR_AGENT_PIN
    for step in steps:
        uses = step.get("uses")
        if not uses:
            continue
        assert SHA_PIN.match(str(uses)), f"action not pinned to a commit SHA: {uses}"


def test_review_runs_with_the_deepseek_configuration() -> None:
    workflow = load_workflow()
    job = review_job(workflow)
    assert job.get("runs-on") == "ubuntu-latest"
    assert job.get("timeout-minutes") == 60
    step = next(s for s in job["steps"]
                if str(s.get("uses", "")).startswith("The-PR-Agent/pr-agent@"))
    env = step.get("env")
    assert isinstance(env, dict), "PR-Agent step must declare env"
    assert env["GITHUB_TOKEN"] == "${{ secrets.GITHUB_TOKEN }}"
    assert env["OPENAI_KEY"] == "${{ secrets.DEEPSEEK_API_KEY }}"
    assert env["OPENAI__API_BASE"] == "https://api.deepseek.com/v1"
    assert env["config.model"] == "openai/deepseek-flash"
    assert env["config.fallback_models"] == "[]"
    assert env["config.custom_model_max_tokens"] == "1048576"
    assert env["config.max_model_tokens"] == "512000"
    assert env["config.patch_extra_lines_before"] == "10"
    assert env["config.patch_extra_lines_after"] == "3"
    assert env["config.reasoning_effort"] == "max"
    assert env["config.additional_reasoning_effort_models"] == '["deepseek-flash"]'
    assert env["config.ai_timeout"] == "1200"
    assert env["pr_reviewer.num_max_findings"] == "20"
    assert env["pr_reviewer.enable_large_pr_chunking"] == "true"
    assert env["pr_reviewer.max_number_of_calls"] == "5"
    assert env["pr_reviewer.min_finding_confidence"] == "5"
    assert env["pr_reviewer.require_failure_modes"] == "true"
    assert env["pr_reviewer.require_risk_assessment"] == "true"
    assert env["pr_reviewer.require_merge_recommendation"] == "true"
    instructions = env["pr_reviewer.extra_instructions"]
    for topic in ("concurrency and locking", "security boundaries", "data integrity"):
        assert topic in instructions
    assert env["github_action_config.auto_review"] == "true"
    assert env["github_action_config.auto_describe"] == "false"
    assert env["github_action_config.auto_improve"] == "false"
    assert env["github_action_config.pr_actions"] == '["opened", "reopened", "ready_for_review"]'

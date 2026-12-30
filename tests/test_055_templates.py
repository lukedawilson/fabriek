"""055 Task 5: onboarding templates."""

from __future__ import annotations

from pathlib import Path

import pytest

from fabriek.engine.onboarding.templates import (
    TemplateError,
    load_template,
    render_dev_template,
)

NAMES = [
    "dev.agent.md",
    "qa.agent.md",
    "review.agent.md",
    "env.example",
    "pip_audit_diff.py",
]

PRODUCT_LEAKAGE_MARKERS = (
    "unit of work in the fabriek library",
    "LangGraph + OpenHands SDK",
    "docs/pipeline.md",
    "FakeAgents",
    "tests/conftest.py",
    "pytest",
    "tests/",
    "src/",
    "dev->test->review->qa",
    "`test` gate",
    ".venv-sandbox",
    "Python packages",
    "pip install",
    "uv add",
    "pip-compile",
    "baseline captured",
    "floor-pin",
    "CVE-free",
    "module docstrings",
    "type hints",
    "fabriek fabriek/pipeline.yaml",
    "OPENAI_API_KEY",
    "shipped CLI",
    "real loader",
    "argparse",
    "installed-package",
    "_snapshot",
    "sync_excludes",
    "operation registry",
    "run directory",
)


def test_all_templates_load():
    for name in NAMES:
        assert load_template(name).strip()


def test_pip_audit_diff_template_matches_repo_script():
    repo_script = Path(__file__).resolve().parents[1] / "fabriek" / "pip_audit_diff.py"
    assert repo_script.read_text(encoding="utf-8") == load_template("pip_audit_diff.py")


def test_unknown_template_raises():
    with pytest.raises(TemplateError):
        load_template("nope.md")


def test_dev_template_has_both_tokens_and_headings():
    text = load_template("dev.agent.md")
    assert "{{IMPOSSIBLE_SET}}" in text
    assert "{{SANDBOX_NOTES}}" in text
    assert "SANDBOX NOTES" in text.upper()
    assert "IMPOSSIBLE SET" in text.upper()


def test_dev_token_lines_replace_section_content_without_duplication():
    rendered = render_dev_template(
        load_template("dev.agent.md"),
        impossible_set=["package fetches outside restore", "database tests"],
        sandbox_notes=["your mount is read-write", "network is off"],
    )
    assert "{{IMPOSSIBLE_SET}}" not in rendered
    assert "{{SANDBOX_NOTES}}" not in rendered
    assert "- package fetches outside restore" in rendered
    assert "- network is off" in rendered
    assert rendered.count("IMPOSSIBLE SET") == 1
    assert rendered.count("SANDBOX NOTES") == 1


def test_dev_template_missing_heading_reports_actual_headings():
    with pytest.raises(TemplateError) as exc:
        render_dev_template("# Dev\n## WORKFLOW\n{{SANDBOX_NOTES}}\n",
                            impossible_set=[], sandbox_notes=[])
    message = str(exc.value)
    assert "WORKFLOW" in message


def test_dev_and_qa_templates_forbid_writing_the_artifact():
    dev = render_dev_template(
        load_template("dev.agent.md"),
        impossible_set=[], sandbox_notes=[])
    assert "never write the produces file" in dev.lower()
    assert "engine files the artifact" in dev.lower()
    qa = load_template("qa.agent.md")
    assert "never write the report file" in qa.lower()
    assert "engine files the artifact" in qa.lower()


def test_agent_templates_carry_language_neutral_domain_contract_obligations():
    dev = load_template("dev.agent.md")
    review = load_template("review.agent.md")
    for phrase in (
        "domain-contract.json",
        "## Domain contract scope",
        "domain-contract:entity-inventory",
        "domain-contract:erd",
        "domain-contract:ownership",
    ):
        assert phrase in dev, phrase
    for phrase in (
        "domain-contract.json",
        "domain-entities.md",
        "erd.md",
        "service/entity balance",
    ):
        assert phrase in review, phrase
    for text in (dev, review):
        assert "no executable domain-contract validator" in text
        for forbidden in ("FF18", "FF19", "FF20", "Roslyn", ".cs"):
            assert forbidden not in text, forbidden


def test_packaged_agent_templates_are_consumer_neutral():
    for name in ("dev.agent.md", "qa.agent.md", "review.agent.md"):
        text = load_template(name)
        for marker in PRODUCT_LEAKAGE_MARKERS:
            assert marker not in text, f"{name}: {marker}"


def test_templates_describe_target_repository_and_pipeline_gates():
    dev = load_template("dev.agent.md")
    qa = load_template("qa.agent.md")
    review = load_template("review.agent.md")
    for text in (dev, qa, review):
        assert "target repository" in text.lower()
    for text in (dev, review):
        assert "fabriek/pipeline.yaml" in text
        assert "command gate" in text.lower()
    assert "separate local result for each declared command gate" in dev.lower()
    assert "recorded per-gate results" in review.lower()
    assert "target application" in qa.lower()
    assert "applicable public surface" in qa.lower()


def test_agent_templates_retain_engine_contracts():
    dev = render_dev_template(
        load_template("dev.agent.md"),
        impossible_set=["package fetches"],
        sandbox_notes=["network is off"],
    )
    for phrase in (
        "Previous attempt feedback",
        "Mechanical gate output",
        "verification matrix",
        "test-driven",
        "never write the produces file",
        "engine files the artifact",
        "domain-contract.json",
        "## Domain contract scope",
        "no executable domain-contract validator",
    ):
        assert phrase.lower() in dev.lower(), phrase

    qa = load_template("qa.agent.md")
    for phrase in (
        "record_verdict",
        "PASS",
        "FAIL",
        "UNVERIFIABLE",
        "ENV",
        "coverage subtraction",
        "QA executes first-hand",
        "outcome probes",
        "concurrency probes",
        "never write the report file",
        "any project file",
    ):
        assert phrase.lower() in qa.lower(), phrase

    review = load_template("review.agent.md")
    for phrase in (
        "record_verdict",
        "APPROVED",
        "NEEDS CHANGES",
        "plan",
        "fixed policies",
        "pin the new behavior",
        "repository-permitted stub",
        "domain-contract.json",
        "service/entity balance",
        "no executable domain-contract validator",
    ):
        assert phrase.lower() in review.lower(), phrase


def test_dev_audit_gate_distinguishes_restore_only_gates_and_failing_findings():
    dev = " ".join(load_template("dev.agent.md").lower().split())
    assert "restore-only gate" in dev
    assert "does not audit dependencies" in dev
    assert "fix only findings that fail the declared audit policy" in dev
    assert "informational findings" in dev


def test_gate_results_cite_verified_state_and_keep_dev_summary_as_local_evidence():
    review = " ".join(load_template("review.agent.md").lower().split())
    qa = " ".join(load_template("qa.agent.md").lower().split())
    for text in (review, qa):
        assert "`verified state`" in text
        assert "current-attempt" in text
        assert "local checks and blockers" in text
    assert "recorded per-gate results in `verified state`" in review
    assert "results are recorded in the dev agent's implementation summary" not in qa
    assert "dev implementation summary carry the recorded per-gate results" not in review
    assert "dev summary is the record" not in qa

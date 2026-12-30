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

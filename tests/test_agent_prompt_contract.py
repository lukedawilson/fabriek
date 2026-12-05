"""Prompt contract: dev and review agents enforce production wiring."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEV = ROOT / "fabriek" / "sdk_agents" / "dev.agent.md"
REVIEW = ROOT / "fabriek" / "sdk_agents" / "review.agent.md"


def test_dev_prompt_requires_production_wiring_evidence():
    text = DEV.read_text(encoding="utf-8")
    for heading in (
        "INTEGRATION-FIRST TESTS",
        "FAKE DISCIPLINE",
        "PRODUCTION WIRING PROOF",
        "RELEASE CLAIMS",
        "STOP WHEN GREEN AND WIRED",
    ):
        assert f"## {heading}" in text
    assert "non-test import or call site" in text
    assert "production entry point" in text
    assert "file:line" in text


def test_review_prompt_requires_a_wiring_audit():
    text = REVIEW.read_text(encoding="utf-8")
    assert "## WIRING AUDIT" in text
    for phrase in (
        "Production caller",
        "Old path removed",
        "Fake fidelity",
        "Seam proof",
        "Coverage evidence",
        "Release claims",
    ):
        assert phrase in text

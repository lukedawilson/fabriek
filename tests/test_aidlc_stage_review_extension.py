"""Contract tests for the AIDLC stage-review extension.

The extension is documentation, but its discovery points, profiles, and
templates must stay in place: a missing profile silently removes the review
lens for that stage.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RULE_ROOT = ROOT / ".aidlc/aidlc-rules/aws-aidlc-rule-details/extensions/review/stage-review"
CORE = ROOT / ".aidlc/aidlc-rules/aws-aidlc-rules/core-workflow.md"
COMMAND = ROOT / ".opencode/commands/stage-review.md"
INTENT_TEMPLATE = ROOT / "aidlc-docs/inception/requirements/intent-ledger-template.md"
REVIEW_TEMPLATE = ROOT / "aidlc-docs/construction/stage-review-template.md"

PROFILES = {
    "requirements": ROOT / ".aidlc/aidlc-rules/aws-aidlc-rule-details/inception/requirements-analysis.md",
    "application-design": ROOT / ".aidlc/aidlc-rules/aws-aidlc-rule-details/inception/application-design.md",
    "units-generation": ROOT / ".aidlc/aidlc-rules/aws-aidlc-rule-details/inception/units-generation.md",
    "functional-design": ROOT / ".aidlc/aidlc-rules/aws-aidlc-rule-details/construction/functional-design.md",
    "nfr-requirements": ROOT / ".aidlc/aidlc-rules/aws-aidlc-rule-details/construction/nfr-requirements.md",
    "nfr-design": ROOT / ".aidlc/aidlc-rules/aws-aidlc-rule-details/construction/nfr-design.md",
    "infrastructure-design": ROOT / ".aidlc/aidlc-rules/aws-aidlc-rule-details/construction/infrastructure-design.md",
    "code-generation": ROOT / ".aidlc/aidlc-rules/aws-aidlc-rule-details/construction/code-generation.md",
    "build-and-test": ROOT / ".aidlc/aidlc-rules/aws-aidlc-rule-details/construction/build-and-test.md",
}

STAGES = (
    "requirements",
    "application-design",
    "units-generation",
    "functional-design",
    "nfr-requirements",
    "nfr-design",
    "infrastructure-design",
    "code-generation",
    "build-and-test",
)


def test_extension_discovery_points_exist():
    assert (RULE_ROOT / "stage-review.md").is_file()
    assert COMMAND.is_file()
    assert INTENT_TEMPLATE.is_file()
    assert REVIEW_TEMPLATE.is_file()
    for stage in STAGES:
        assert (RULE_ROOT / "profiles" / f"{stage}.md").is_file(), stage


def test_rule_requires_the_intent_ledger_and_blocking_review():
    text = (RULE_ROOT / "stage-review.md").read_text()
    for phrase in (
        "Stage Review Gate",
        "intent ledger",
        "Ledger delta",
        "CHANGES REQUIRED",
        "two review rounds",
        "Critical and Important",
    ):
        assert phrase in text, phrase


def test_each_profile_names_its_focus_and_blockers():
    for stage in STAGES:
        text = (RULE_ROOT / "profiles" / f"{stage}.md").read_text()
        assert "## Focus" in text, stage
        assert "## Blocking findings" in text, stage
        assert "## Evidence" in text, stage


def test_core_workflow_and_stage_rules_require_the_gate():
    core = CORE.read_text()
    assert "Stage Review Gate" in core
    assert "project-scoped workflow" in core
    for stage, rule_path in PROFILES.items():
        assert "Stage Review Gate" in rule_path.read_text(), stage


def test_requirements_creates_the_intent_ledger_before_the_review():
    text = PROFILES["requirements"].read_text()
    assert "Create the intent ledger" in text
    assert "intent-ledger-template.md" in text

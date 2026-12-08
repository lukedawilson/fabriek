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
    "reverse-engineering": ROOT / ".aidlc/aidlc-rules/aws-aidlc-rule-details/inception/reverse-engineering.md",
    "requirements": ROOT / ".aidlc/aidlc-rules/aws-aidlc-rule-details/inception/requirements-analysis.md",
    "user-stories": ROOT / ".aidlc/aidlc-rules/aws-aidlc-rule-details/inception/user-stories.md",
    "workflow-planning": ROOT / ".aidlc/aidlc-rules/aws-aidlc-rule-details/inception/workflow-planning.md",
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
    "reverse-engineering",
    "requirements",
    "user-stories",
    "workflow-planning",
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


def test_two_reviewers_write_separate_artifacts():
    rule = (RULE_ROOT / "stage-review.md").read_text()
    command = COMMAND.read_text()
    for text in (rule, command):
        assert "stage-review-<stage>-domain.md" in text
        assert "stage-review-<stage>-adversarial.md" in text


def test_critical_risk_uses_high_depth():
    rule = (RULE_ROOT / "stage-review.md").read_text()
    assert "| Critical | Two |" in rule
    assert "Critical" in (ROOT / ".aidlc/aidlc-rules/aws-aidlc-rule-details/inception/workflow-planning.md").read_text()


def test_requirements_review_uses_draft_requirements_and_provisional_risk():
    rule = (RULE_ROOT / "stage-review.md").read_text()
    profile = (RULE_ROOT / "profiles/requirements.md").read_text()
    for text in (rule, profile):
        assert "provisional risk" in text
        assert "draft requirements" in text


def test_pre_extension_units_have_an_explicit_applicability_check():
    rule = (RULE_ROOT / "stage-review.md").read_text()
    command = COMMAND.read_text()
    for text in (rule, command):
        assert "pre-extension unit" in text
        assert "N/A - Stage Review Gate not applicable" in text


def test_reuse_review_performs_the_common_gate_checks():
    text = (ROOT / ".aidlc/aidlc-rules/aws-aidlc-rule-details/construction/reuse-analysis.md").read_text()
    assert "Ledger delta" in text
    assert "intent ledger" in text
    assert "fresh reviewer" in text


def test_root_cause_phase_four_requires_approval_for_investigation_only_requests():
    text = (ROOT / ".opencode/commands/root-cause-analysis.md").read_text()
    assert "Phase 4 approval" in text
    assert "investigation-only" in text


def test_unit15_plan_keeps_the_kind_ci_job():
    text = (ROOT / "aidlc-docs/construction/plans/unit-15-code-generation-plan.md").read_text()
    assert "separate credential-free CI job" in text
    assert "Manual kind" not in text


def test_unit15_provision_mount_policy_is_explicit():
    text = (ROOT / "aidlc-docs/construction/unit-15/functional-design/business-logic-model.md").read_text()
    rules = (ROOT / "aidlc-docs/construction/unit-15/functional-design/business-rules.md").read_text()
    assert "provision mount policy" in text
    assert "sole exception" in rules


def test_spike_external_egress_conclusion_is_removed():
    text = (ROOT / "aidlc-docs/construction/unit-15/infrastructure-design/spike-s-15-01.md").read_text()
    assert "External egress was not proven" in text
    assert "External egress remained denied" not in text

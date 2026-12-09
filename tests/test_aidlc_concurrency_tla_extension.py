"""Contract tests for the AIDLC concurrency/TLA+ extension."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RULE = (ROOT / ".aidlc" / "aidlc-rules" / "aws-aidlc-rule-details"
        / "extensions" / "design" / "concurrency-tla"
        / "concurrency-tla.md")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_rule_defines_the_two_stage_gate():
    text = _read(RULE)
    for rule in ("CONC-01", "CONC-02", "CONC-03", "CONC-04", "CONC-05",
                 "CONC-06"):
        assert rule in text
    assert "Concurrency surface" in text
    assert "concurrency-analysis.md" in text
    assert "/verify-fsm --advisory --design" in text
    assert "FINDING" in text
    assert "UNVERIFIED" in text
    assert "defer" in text


def test_template_covers_decision_and_verdict():
    text = _read(ROOT / "aidlc-docs" / "construction"
                 / "concurrency-analysis-template.md")
    for phrase in ("Surface classification", "Decision", "TLA+ run",
                   "Verdict", "Accepted risk", "Stage review"):
        assert phrase in text


def test_application_design_and_functional_design_hooks_exist():
    app = _read(ROOT / ".aidlc" / "aidlc-rules" / "aws-aidlc-rule-details"
                / "inception" / "application-design.md")
    fd = _read(ROOT / ".aidlc" / "aidlc-rules" / "aws-aidlc-rule-details"
               / "construction" / "functional-design.md")
    assert "Concurrency surface" in app
    assert "CONC-01" in app
    assert "Concurrency/TLA+" in fd
    assert "concurrency-analysis.md" in fd
    assert "/verify-fsm" in fd


def test_core_workflow_and_profiles_reference_the_gate():
    core = _read(ROOT / ".aidlc" / "aidlc-rules" / "aws-aidlc-rules"
                 / "core-workflow.md")
    app_profile = _read(ROOT / ".aidlc" / "aidlc-rules"
                        / "aws-aidlc-rule-details" / "extensions" / "review"
                        / "stage-review" / "profiles" / "application-design.md")
    fd_profile = _read(ROOT / ".aidlc" / "aidlc-rules"
                       / "aws-aidlc-rule-details" / "extensions" / "review"
                       / "stage-review" / "profiles" / "functional-design.md")
    assert "Concurrency/TLA+" in core
    assert "Concurrency surface" in app_profile
    assert "concurrency-analysis.md" in fd_profile


def test_verify_fsm_accepts_design_markdown():
    command = _read(ROOT / ".opencode" / "commands" / "verify-fsm.md")
    assert "--design" in command
    assert ".md" in command
    assert "design document" in command.lower()


def test_state_records_the_extension():
    state = _read(ROOT / "aidlc-docs" / "aidlc-state.md")
    assert "Concurrency/TLA+ Gate" in state
    assert "2026-12-09" in state


def test_plan_skill_runs_the_concurrency_gate_without_asking():
    skill = _read(ROOT / ".opencode" / "skills" / "plan" / "SKILL.md")
    assert "3b. Concurrency check" in skill
    assert "/verify-fsm --advisory --design" in skill
    assert "Do not ask the user whether to run TLA+" in skill
    assert "Concurrency: none" in skill
    assert "TLA+: N/A" in skill

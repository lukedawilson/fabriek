"""Brief coverage gate (041): anchor extraction and the coverage check over
the captured brief, plus the brief node's bounded retry and failure path."""

import pytest

from openhands.sdk import LLM

from fabriek.core.config import PipelineConfig
from fabriek.core.run import Run
from fabriek.engine.agents import BRIEF_AGENT_NAME
from fabriek.engine.brief_coverage import (
    extract_anchors,
    missing_anchors,
)
from fabriek.engine.registry import default_registry
from fabriek.engine.stages import (
    Runtime,
    brief_inputs_hash,
    build_brief_context,
    make_brief_node,
)

SECTIONS = ["Repo rules digest", "Unit scope digest",
            "Environment facts", "Open risks"]


def _brief_ok() -> str:
    return (
        "## Repo rules digest\n\n"
        "**Error handling**\nNever fall back silently.\n\n"
        "**Mock policy**\nNo mocks unless unavoidable.\n\n"
        "## Unit scope digest\n\nunit scope\n\n"
        "## Environment facts\n\n- offline; never fetch\n\n"
        "## Open risks\n\nNone\n"
    )


def _brief_missing_mock() -> str:
    return _brief_ok().replace("**Mock policy**\nNo mocks unless unavoidable.\n\n", "")


def _merge_state(state, update):
    merged = dict(state)
    for key, value in update.items():
        if key in ("artifacts", "brief_hashes", "brief_retries",
                   "verdict_retry_counts"):
            merged[key] = {**state.get(key, {}), **value}
        else:
            merged[key] = value
    return merged


def _make_cfg(steps):
    return PipelineConfig.model_validate({
        "name": "t",
        "llm": {"model": "m", "api_key_env": "K"},
        "agents_dir": "agents",
        "lockfiles": ["uv.lock"],
        "steps": steps,
    })


def _make_state(**over):
    state = {"subject": "unit u", "docs": {"plan.md": "THE PLAN"},
             "artifacts": {}, "attempt": 1, "max_attempts": 10, "notes": [],
             "failed": False, "step_verdicts": {}, "retry_target": None,
             "thread_id": "t1", "brief_hashes": {}, "brief_retries": {},
             "verdict_retry_counts": {}}
    state.update(over)
    return state


@pytest.fixture
def runtime(tmp_path, fake_sandbox):
    state_dir = tmp_path / ".pr"
    state_dir.mkdir()
    (tmp_path / "AGENTS.md").write_text(
        "## Error handling\n\nNever fall back silently.\n\n"
        "## Mock policy\n\nNo mocks unless unavoidable.\n")
    steps = [
        {"name": "brief",
         "brief_inputs": {"include": ["AGENTS.md"],
                          "env_facts": ["offline; never fetch"]},
         "on_pass": "dev"},
        {"name": "dev", "agent": "dev", "produces": "implementation-summary.md",
         "on_pass": "success"},
    ]
    return Runtime(cfg=_make_cfg(steps), registry=default_registry(),
                   llm=LLM(model="openai/test-model", api_key="sk-test"),
                   agents_dir=tmp_path / "agents", state_dir=state_dir,
                   workspace=tmp_path, sandbox=fake_sandbox,
                   run=Run.start("plan plan.md", "pipeline.yaml", 3, run_id="r1"))


class TestExtractAnchors:
    def test_required_sections_are_config_driven(self):
        # 046: the required set is handed in, not read from an engine constant.
        text = _brief_ok()
        assert missing_anchors(text, [], [], SECTIONS) == []
        assert "Renamed section" in missing_anchors(
            text, [], [], ["Renamed section"])

    def test_plain_file_has_no_anchors(self):
        assert extract_anchors("just prose\nno headings here\n") == []


class TestMissingAnchors:
    def test_all_present_passes(self):
        assert missing_anchors(_brief_ok(),
                               ["error handling", "mock policy"],
                               ["offline; never fetch"], SECTIONS) == []

    def test_missing_anchor_is_named(self):
        assert "mock policy" in missing_anchors(
            _brief_missing_mock(), ["error handling", "mock policy"],
            ["offline; never fetch"], SECTIONS)

    def test_missing_section_heading_is_named(self):
        text = _brief_ok().replace("## Open risks\n\nNone\n", "")
        assert "Open risks" in missing_anchors(
            text, ["error handling", "mock policy"], ["offline; never fetch"],
            SECTIONS)

    def test_altered_env_fact_is_named(self):
        text = _brief_ok().replace("offline; never fetch", "offline maybe")
        assert "offline; never fetch" in missing_anchors(
            text, ["error handling", "mock policy"], ["offline; never fetch"],
            SECTIONS)

    def test_mid_line_mention_does_not_satisfy(self):
        text = _brief_ok().replace(
            "**Error handling**\nNever fall back silently.\n\n",
            "See error handling for the rules.\n\n")
        assert "error handling" in missing_anchors(
            text, ["error handling", "mock policy"], ["offline; never fetch"],
            SECTIONS)

    def test_case_and_whitespace_variants_pass(self):
        text = _brief_ok().replace(
            "**Error handling**", "**  ERROR   HANDLING  **")
        assert missing_anchors(text, ["error handling", "mock policy"],
                               ["offline; never fetch"], SECTIONS) == []

    def test_bold_wrapped_heading_passes(self):
        assert missing_anchors(_brief_ok(), ["error handling", "mock policy"],
                               ["offline; never fetch"], SECTIONS) == []


    def test_inline_anchor_content_line_passes(self):
        text = _brief_ok().replace(
            "**Error handling**\nNever fall back silently.\n\n",
            "**Error handling**: Never fall back silently.\n\n")
        assert missing_anchors(text, ["error handling", "mock policy"],
                               ["offline; never fetch"], SECTIONS) == []

    def test_em_dash_heading_transliterated_line_passes(self):
        anchors = extract_anchors(
            "## Default development mode \u2014 ask before coding\n")
        assert anchors == ["default development mode - ask before coding"]
        text = _brief_ok().replace(
            "**Error handling**\nNever fall back silently.\n\n",
            "**Default development mode - ask before coding**\n"
            "Ask before writing code.\n\n")
        assert missing_anchors(text, anchors, ["offline; never fetch"],
                               SECTIONS) == []

    def test_curly_quote_heading_folded(self):
        anchors = extract_anchors("## User\u2019s rules\n")
        assert anchors == ["user's rules"]
        text = _brief_ok().replace(
            "**Error handling**\nNever fall back silently.\n\n",
            "**User's rules**\nApply them.\n\n")
        assert missing_anchors(text, anchors, ["offline; never fetch"],
                               SECTIONS) == []

    def test_env_fact_em_dash_tolerated(self):
        text = _brief_ok().replace("offline; never fetch",
                                   "offline - never fetch")
        assert missing_anchors(text, ["error handling", "mock policy"],
                               ["offline \u2014 never fetch"], SECTIONS) == []

    def test_env_fact_case_still_matters(self):
        text = _brief_ok().replace("offline; never fetch",
                                   "the build is efficient")
        assert "CI" in missing_anchors(
            text, ["error handling", "mock policy"], ["CI"], SECTIONS)


class TestCoverageNoteWording:
    """The retry note must state the line rule unambiguously (043): a
    correction that the model can misread as "the item starts its own line"
    produced anchor: content one-liners for three straight retries in run
    5367f0c488d8."""

    def test_note_states_line_rule_and_example(self, runtime):
        note = "- mock policy"
        message = build_brief_context(
            runtime, runtime.cfg.steps[0], {"plan.md": "THE PLAN"},
            coverage_note=note)
        assert "## Coverage retry" in message
        assert ("Regenerate the digest so every listed item starts its own "
                "line; compressed content may follow on that line or the next "
                "line.") in message
        assert "- general_principles\n  Simplest thing that works" in message
        assert "the item alone on the line" not in message
        assert "the only text on its line" not in message
        assert note in message

    def test_note_keeps_missing_items_verbatim(self, runtime):
        note = "- mock policy\n- default development mode \u2014 ask before coding"
        message = build_brief_context(
            runtime, runtime.cfg.steps[0], {"plan.md": "THE PLAN"},
            coverage_note=note)
        assert "\n\n" + note in message


class TestBriefNodeCoverage:
    def test_vendored_brief_prompt_warns(self, runtime, capsys):
        runtime.agents_dir.mkdir(exist_ok=True)
        (runtime.agents_dir / "brief.agent.md").write_text("vendored\n")
        make_brief_node(runtime, runtime.cfg.steps[0])
        err = capsys.readouterr().err
        assert "vendored" in err.lower()

    def test_miss_returns_retry_note_and_reruns(self, runtime, fake_agents):
        good = _brief_ok()
        bad = _brief_missing_mock()
        fake_agents.set(BRIEF_AGENT_NAME, [
            ("write", "attempt-brief.md", bad),
            ("write", "attempt-brief.md", good),
        ])
        node = make_brief_node(runtime, runtime.cfg.steps[0])
        state = _make_state()

        first = node(state)
        assert first["step_verdicts"] == {"brief": None}
        assert first["retry_target"] == "brief"
        assert first["brief_retries"] == {"brief": 1}
        assert first["artifacts"] == {"brief": bad}
        assert first["brief_hashes"] == {
            "brief": brief_inputs_hash(runtime, runtime.cfg.steps[0],
                                       state["docs"])}

        second = node(_merge_state(state, first))
        assert second["step_verdicts"] == {"brief": "pass"}
        assert second["failed"] is False
        assert second["artifacts"] == {"brief": good}
        assert second["brief_retries"] == {"brief": 0}
        assert fake_agents.agents_called() == [BRIEF_AGENT_NAME, BRIEF_AGENT_NAME]
        messages = fake_agents.messages_for(BRIEF_AGENT_NAME)
        assert "## Coverage retry" in messages[1]
        assert "mock policy" in messages[1]

    def test_cap_exhausted_writes_last_error_and_fails(self, runtime,
                                                       fake_agents):
        bad = _brief_missing_mock()
        fake_agents.set(BRIEF_AGENT_NAME, [("write", "attempt-brief.md", bad)])
        node = make_brief_node(runtime, runtime.cfg.steps[0])
        state = _make_state()

        for _ in range(3):
            update = node(state)
            assert update.get("failed") is not True
            state = _merge_state(state, update)

        update = node(state)
        assert update["failed"] is True
        assert update["failed_step"] == "brief"
        assert fake_agents.agents_called() == [BRIEF_AGENT_NAME] * 4
        error = (runtime.state_dir / "last-error.md").read_text(encoding="utf-8")
        assert "Brief coverage failed" in error
        assert "mock policy" in error

    def test_reused_digest_failing_coverage_regenerates(self, runtime,
                                                        fake_agents):
        good = _brief_ok()
        bad = _brief_missing_mock()
        fake_agents.set(BRIEF_AGENT_NAME, [("write", "attempt-brief.md", good)])
        node = make_brief_node(runtime, runtime.cfg.steps[0])
        state = _make_state(artifacts={"brief": bad},
                            brief_hashes={"brief": brief_inputs_hash(
                                runtime, runtime.cfg.steps[0],
                                _make_state()["docs"])})
        update = node(state)
        assert update["artifacts"] == {"brief": good}
        assert fake_agents.agents_called() == [BRIEF_AGENT_NAME]
        (message,) = fake_agents.messages_for(BRIEF_AGENT_NAME)
        assert "## Coverage retry" in message

    def test_passing_reused_digest_skips_llm(self, runtime, fake_agents):
        good = _brief_ok()
        node = make_brief_node(runtime, runtime.cfg.steps[0])
        state = _make_state(artifacts={"brief": good},
                            brief_hashes={"brief": brief_inputs_hash(
                                runtime, runtime.cfg.steps[0],
                                _make_state()["docs"])})
        update = node(state)
        assert {k: v for k, v in update.items() if k != "step_attempts"} == {"step_verdicts": {"brief": "pass"}, "failed": False,
                          "verified_state": {"brief": "attempt 1: coverage passed (4 sections)"}}
        assert fake_agents.agents_called() == []

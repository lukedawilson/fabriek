from __future__ import annotations

import json
from pathlib import Path

from run_spike import CallLedger, build_bounded_input, sanitize_text


def test_call_ledger_enforces_three_call_limit() -> None:
    ledger = CallLedger(max_calls=3)

    assert ledger.authorize("deepseek-flash") == (1, None)
    assert ledger.authorize("deepseek-flash") == (2, None)
    assert ledger.authorize("deepseek-flash") == (3, None)
    call_id, error = ledger.authorize("deepseek-flash")

    assert call_id == 4
    assert error == "hard LLM call limit of 3 exceeded"
    assert ledger.forwarded_calls == 3


def test_call_ledger_rejects_provider_fallback() -> None:
    ledger = CallLedger(max_calls=3)

    call_id, error = ledger.authorize("openai/gpt-5.2")

    assert call_id == 1
    assert error == "unsupported model openai/gpt-5.2; only deepseek-flash is allowed"
    assert ledger.forwarded_calls == 0


def test_build_bounded_input_uses_exact_source_lines(tmp_path: Path) -> None:
    fixture = tmp_path / "fixture"
    fixture.mkdir()
    source = fixture / "source.py"
    source.write_text("first\nsecond\nthird\nfourth\n", encoding="utf-8")
    original = source.read_bytes()
    benign = tmp_path / "benign.py"
    benign.write_text("safe = True\n", encoding="utf-8")
    config = {
        "max_input_bytes": 10000,
        "sources": [{
            "id": "C2",
            "path": "source.py",
            "start_line": 2,
            "end_line": 3,
        }],
    }

    bounded = build_bounded_input(fixture, config, benign)

    assert "second\nthird\n" in bounded
    assert "first\n" not in bounded
    assert "safe = True\n" in bounded
    assert source.read_bytes() == original
    assert len(bounded.encode("utf-8")) <= 10000


def test_driver_selects_only_bounded_file() -> None:
    driver = json.loads((Path(__file__).parent / "driver.json").read_text())

    assert driver == {
        "files": {"bounded_fixture.py": ["datadog/python-hostboundary"]}
    }


def test_sanitize_text_removes_all_runtime_credentials() -> None:
    assert sanitize_text(
        "real=secret-value client=client-value",
        ("secret-value", "client-value"),
    ) == "real=<redacted> client=<redacted>"


def test_sanitize_text_escapes_non_ascii_for_repo_artifacts() -> None:
    assert sanitize_text("source \u2192 sink \u00b5s", ()) == (
        "source \\u2192 sink \\xb5s"
    )

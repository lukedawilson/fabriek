from __future__ import annotations

import subprocess

from run_spike import (
    CallLedger, initialise_scratch_git, render_template, sanitize_text,
)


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

    call_id, error = ledger.authorize("gpt-5.2")

    assert call_id == 1
    assert error == "unsupported model gpt-5.2; only deepseek-flash is allowed"
    assert ledger.forwarded_calls == 0


def test_render_template_replaces_only_declared_values() -> None:
    template = "proxy: __DEEPSEEK_PROXY__\nfixture: __FIXTURE_PATH__\n"

    rendered = render_template(
        template,
        proxy="http://127.0.0.1:1234/v1",
        fixture="/fixture",
        state="/state",
    )

    assert rendered == "proxy: http://127.0.0.1:1234/v1\nfixture: /fixture\n"


def test_initialise_scratch_git_needs_no_commit(tmp_path) -> None:
    tooling = tmp_path / "pipeline.yaml"
    tooling.write_text("name: spike\n", encoding="utf-8")

    initialise_scratch_git(tmp_path, ["pipeline.yaml"])

    status = subprocess.run(
        ["git", "status", "--porcelain", "--", "pipeline.yaml"],
        cwd=tmp_path, check=True, capture_output=True, text=True,
    )
    head = subprocess.run(
        ["git", "rev-parse", "--verify", "HEAD"],
        cwd=tmp_path, capture_output=True, text=True, check=False,
    )
    ignored = subprocess.run(
        ["git", "check-ignore", "pipeline.yaml"],
        cwd=tmp_path, capture_output=True, text=True, check=False,
    )
    assert status.stdout == ""
    assert head.returncode != 0
    assert ignored.returncode == 0


def test_sanitize_text_removes_all_runtime_credentials() -> None:
    assert sanitize_text(
        "real=secret-value client=client-value",
        ("secret-value", "client-value"),
    ) == "real=<redacted> client=<redacted>"


def test_sanitize_text_escapes_non_ascii_for_repo_artifacts() -> None:
    assert sanitize_text("source \u2192 sink \u00b5s", ()) == (
        "source \\u2192 sink \\xb5s"
    )

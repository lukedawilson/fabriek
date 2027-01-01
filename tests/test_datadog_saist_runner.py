"""Unit tests for the bounded DeepSeek / datadog-saist advisory pilot runner."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "security" / "datadog_saist" / "run_scan.py"


def load_runner():
    spec = importlib.util.spec_from_file_location("datadog_saist_run_scan", RUNNER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


runner = load_runner() if RUNNER.is_file() else None


def test_runner_exists():
    assert RUNNER.is_file()


def test_call_ledger_enforces_three_call_limit():
    assert runner is not None
    ledger = runner.CallLedger(max_calls=3)
    for call_id in range(1, 4):
        accepted, error = ledger.authorize("deepseek-flash")
        assert error is None
        assert accepted == call_id
        ledger.complete(accepted, {"prompt_tokens": 10, "completion_tokens": 2})
    blocked, error = ledger.authorize("deepseek-flash")
    assert blocked == 4
    assert error == "hard LLM call limit of 3 exceeded"
    assert ledger.forwarded_calls == 3


def test_call_ledger_rejects_provider_fallback():
    assert runner is not None
    ledger = runner.CallLedger(max_calls=3)
    accepted, error = ledger.authorize("openai/gpt-5.2")
    assert accepted == 1
    assert error == "unsupported model openai/gpt-5.2; only deepseek-flash is allowed"
    assert ledger.forwarded_calls == 0


def test_build_bounded_input_uses_exact_source_lines(tmp_path):
    assert runner is not None
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    source = repo / "src" / "a.py"
    source.write_text("line1\nline2\nline3\nline4\n", encoding="utf-8")
    benign = tmp_path / "benign.py"
    benign.write_text("BENIGN MARKER\n", encoding="utf-8")
    config = {
        "max_input_bytes": 1000,
        "sources": [{
            "id": "C1", "path": "src/a.py",
            "start_line": 2, "end_line": 3,
        }],
    }
    bounded = runner.build_bounded_input(repo, config, benign)
    assert "# BEGIN C1 SOURCE: src/a.py original lines 2-3" in bounded
    assert "line2\nline3" in bounded
    assert "line1" not in bounded
    assert "# BEGIN BENIGN SOURCE: benign.py" in bounded
    assert "BENIGN MARKER" in bounded
    assert source.read_text(encoding="utf-8") == "line1\nline2\nline3\nline4\n"


def test_build_bounded_input_supports_whole_files(tmp_path):
    assert runner is not None
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    source = repo / "src" / "whole.py"
    source.write_text("alpha\nbeta\n", encoding="utf-8")
    benign = tmp_path / "benign.py"
    benign.write_text("BENIGN\n", encoding="utf-8")
    config = {
        "max_input_bytes": 1000,
        "sources": [{"id": "C2", "path": "src/whole.py"}],
    }
    bounded = runner.build_bounded_input(repo, config, benign)
    assert "# BEGIN C2 SOURCE: src/whole.py original lines 1-2" in bounded
    assert "alpha\nbeta" in bounded


def test_build_bounded_input_rejects_oversize(tmp_path):
    assert runner is not None
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("x" * 200, encoding="utf-8")
    benign = tmp_path / "benign.py"
    benign.write_text("b", encoding="utf-8")
    config = {"max_input_bytes": 50, "sources": [{"id": "C1", "path": "a.py"}]}
    try:
        runner.build_bounded_input(repo, config, benign)
    except ValueError as exc:
        assert "bounded input exceeds max_input_bytes 50" in str(exc)
    else:
        raise AssertionError("expected oversize bounded input to fail")


def test_driver_selects_only_bounded_file():
    assert runner is not None
    driver = json.loads((ROOT / "security" / "datadog_saist" / "driver.json")
                        .read_text(encoding="utf-8"))
    assert driver == {
        "files": {"bounded_fixture.py": ["datadog/python-hostboundary"]},
    }


def test_sanitize_text_removes_all_runtime_credentials():
    assert runner is not None
    secrets = ("long-secret-value", "short")
    text = "first long-secret-value then short and long-secret-value"
    sanitized = runner.sanitize_text(text, secrets)
    assert "long-secret-value" not in sanitized
    assert "short" not in sanitized
    assert sanitized.count("<redacted>") == 3


def test_sanitize_text_escapes_non_ascii_for_repo_artifacts():
    assert runner is not None
    sanitized = runner.sanitize_text("arrow \u2192 and \u00e9", ())
    assert sanitized == "arrow \\u2192 and \\xe9"
    assert sanitized.isascii()


def test_release_asset_selection_pins_both_linux_arches():
    assert runner is not None
    config = json.loads(
        (ROOT / "security" / "datadog_saist" / "scan-config.json")
        .read_text(encoding="utf-8"))
    x86 = runner.select_release_target(config, system="Linux", machine="x86_64")
    assert x86 == {
        "asset_key": "linux_amd64",
        "platform": "linux/amd64",
        "asset_name": "datadog-saist_linux_amd64.zip",
        "sha256": "a11e3462e3a3fd19a8edfc241aaee13ca486889eff7ed9fdce88ad1ba191489f",
    }
    arm = runner.select_release_target(config, system="Darwin", machine="arm64")
    assert arm["asset_key"] == "linux_arm64"
    assert arm["platform"] == "linux/arm64"
    assert arm["sha256"] == "1ba8d936ed69fa96b49197c0bf63f6160fa0d706627841e20c00465d58dd8d8a"


def test_sha256_file_detects_release_archive(tmp_path):
    assert runner is not None
    import hashlib
    archive = tmp_path / "asset.zip"
    archive.write_bytes(b"archive bytes")
    expected = hashlib.sha256(b"archive bytes").hexdigest()
    assert runner.sha256_file(archive) == expected


def test_production_sources_fit_bounded_input_budget():
    assert runner is not None
    config = json.loads(
        (ROOT / "security" / "datadog_saist" / "scan-config.json")
        .read_text(encoding="utf-8"))
    benign = ROOT / "security" / "datadog_saist" / "benign_control.py"
    bounded = runner.build_bounded_input(ROOT, config, benign)
    encoded = bounded.encode("utf-8")
    assert len(encoded) <= config["max_input_bytes"]
    assert "def load_agent(" in bounded
    assert "def sync_back(" in bounded


def test_proxy_server_binds_with_request_handler():
    assert runner is not None
    server = runner.create_proxy_server(("127.0.0.1", 0))
    try:
        assert server.server_address[1] > 0
    finally:
        server.server_close()


def test_benign_control_uses_owner_only_file_mode():
    source = (ROOT / "security" / "datadog_saist" / "benign_control.py").read_text(
        encoding="utf-8")
    assert "0o666" not in source
    assert "0o600" in source


def test_copy_report_rejects_source_symlink(tmp_path):
    assert runner is not None
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    source = tmp_path / "report.sarif"
    source.symlink_to(outside)
    destination = tmp_path / "copied" / "report.sarif"
    try:
        runner.copy_regular_file_no_follow(source, destination)
    except RuntimeError as exc:
        assert "refusing" in str(exc)
    else:
        raise AssertionError("expected source symlink to be rejected")
    assert not destination.exists()


def test_copy_report_rejects_destination_symlink(tmp_path):
    assert runner is not None
    source = tmp_path / "source.sarif"
    source.write_text("sarif", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("keep", encoding="utf-8")
    destination = tmp_path / "report.sarif"
    destination.symlink_to(outside)
    try:
        runner.copy_regular_file_no_follow(source, destination)
    except RuntimeError as exc:
        assert "refusing" in str(exc)
    else:
        raise AssertionError("expected destination symlink to be rejected")
    assert outside.read_text(encoding="utf-8") == "keep"


def test_copy_report_copies_regular_file(tmp_path):
    assert runner is not None
    source = tmp_path / "report.sarif"
    source.write_text("sarif", encoding="utf-8")
    destination = tmp_path / "out" / "report.sarif"
    runner.copy_regular_file_no_follow(source, destination)
    assert destination.read_text(encoding="utf-8") == "sarif"

"""pip-audit baseline comparison script."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "fabriek" / "pip_audit_diff.py"


def _audit(deps: list[dict]) -> str:
    return json.dumps({"dependencies": deps})


def _dep(name: str, version: str, *vulns: dict) -> dict:
    return {"name": name, "version": version, "vulns": list(vulns)}


def _vuln(vid: str, aliases: list[str] | None = None) -> dict:
    return {"id": vid, "aliases": list(aliases or [])}


def _skipped(name: str, reason: str = "editable install") -> dict:
    return {"name": name, "skip_reason": reason}


def _run(tmp_path: Path, baseline: str | None, current: str):
    base = tmp_path / "baseline.json"
    cur = tmp_path / "current.json"
    if baseline is not None:
        base.write_text(baseline, encoding="utf-8")
    cur.write_text(current, encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(base), str(cur)],
        capture_output=True, text=True)


def test_script_exists():
    assert SCRIPT.is_file()


def test_clean_audits_exit_zero(tmp_path: Path):
    res = _run(tmp_path, _audit([]), _audit([_dep("pillow", "13.0.0")]))
    assert res.returncode == 0
    assert "no known vulnerabilities" in res.stdout


def test_new_finding_fails_and_is_marked_new(tmp_path: Path):
    current = _audit([_dep("pillow", "13.0.0", _vuln("CVE-2026-137940"))])
    res = _run(tmp_path, _audit([_dep("pillow", "13.0.0")]), current)
    assert res.returncode == 1
    assert "NEW CVE-2026-137940 pillow 13.0.0" in res.stdout


def test_baseline_finding_is_reported_but_passes(tmp_path: Path):
    audit = _audit([_dep("pillow", "13.0.0", _vuln("CVE-2026-137940"))])
    res = _run(tmp_path, audit, audit)
    assert res.returncode == 0
    assert "baseline CVE-2026-137940 pillow 13.0.0" in res.stdout
    assert "NEW " not in res.stdout


def test_alias_matches_baseline_finding(tmp_path: Path):
    baseline = _audit([_dep("orjson", "3.13.0",
                            _vuln("PYSEC-2026-4403", ["CVE-2026-1"]))])
    current = _audit([_dep("orjson", "3.13.0",
                           _vuln("CVE-2026-1", ["PYSEC-2026-4403"]))])
    res = _run(tmp_path, baseline, current)
    assert res.returncode == 0
    assert "baseline CVE-2026-1 orjson 3.13.0" in res.stdout


def test_finding_on_changed_version_is_new(tmp_path: Path):
    baseline = _audit([_dep("pillow", "13.0.0", _vuln("CVE-1"))])
    current = _audit([_dep("pillow", "13.0.1", _vuln("CVE-1"))])
    res = _run(tmp_path, baseline, current)
    assert res.returncode == 1
    assert "NEW CVE-1 pillow 13.0.1" in res.stdout


def test_resolved_finding_exits_zero(tmp_path: Path):
    baseline = _audit([_dep("pillow", "13.0.0", _vuln("CVE-1"))])
    current = _audit([_dep("pillow", "13.0.1")])
    res = _run(tmp_path, baseline, current)
    assert res.returncode == 0
    assert "no known vulnerabilities" in res.stdout


def test_skipped_records_report_diagnostics_and_pass(tmp_path: Path):
    baseline = _audit([_skipped("fabriek", "editable project"), _dep("pillow", "13.0.0")])
    current = _audit([_skipped("fabriek", "editable project"), _dep("pillow", "13.0.0")])
    res = _run(tmp_path, baseline, current)
    assert res.returncode == 0
    assert "skipped fabriek: editable project" in res.stdout
    assert "no known vulnerabilities" in res.stdout


def test_only_skipped_records_pass(tmp_path: Path):
    audit = _audit([_skipped("fabriek", "editable project")])
    res = _run(tmp_path, audit, audit)
    assert res.returncode == 0
    assert "skipped fabriek: editable project" in res.stdout
    assert "no known vulnerabilities" in res.stdout


def test_malformed_skip_record_fails_loudly(tmp_path: Path):
    bad = _audit([{"name": "fabriek", "skip_reason": 3}])
    res = _run(tmp_path, _audit([]), bad)
    assert res.returncode == 2
    assert "malformed dependency entry" in res.stderr


def test_missing_baseline_fails_loudly(tmp_path: Path):
    res = _run(tmp_path, None, _audit([]))
    assert res.returncode == 2
    assert "baseline file not found" in res.stderr


def test_malformed_json_fails_loudly(tmp_path: Path):
    res = _run(tmp_path, _audit([]), "not json")
    assert res.returncode == 2
    assert "invalid JSON" in res.stderr


def test_missing_dependencies_key_fails_loudly(tmp_path: Path):
    res = _run(tmp_path, _audit([]), json.dumps({"oops": []}))
    assert res.returncode == 2
    assert "dependencies" in res.stderr


def test_usage_error_without_args():
    res = subprocess.run([sys.executable, str(SCRIPT)],
                         capture_output=True, text=True)
    assert res.returncode == 2
    assert "usage:" in res.stderr

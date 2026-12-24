#!/usr/bin/env python3
"""Compare two pip-audit JSON reports and fail only on new findings.

Usage: python fabriek/pip_audit_diff.py BASELINE CURRENT

Exit codes: 0 when every current finding was already in the baseline (or
there are none), 1 when a new finding is present, 2 on usage or input error.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def _load(path: Path, label: str) -> dict[str, set[str]]:
    if not path.is_file():
        raise SystemExit(f"error: {label} file not found: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"error: invalid JSON in {path}: {exc}") from exc
    if not isinstance(payload, dict) or not isinstance(
            payload.get("dependencies"), list):
        raise SystemExit(
            f"error: {path} is missing a dependencies list")
    findings: dict[str, set[str]] = {}
    for dep in payload["dependencies"]:
        if not isinstance(dep, dict):
            raise SystemExit(f"error: malformed dependency entry in {path}")
        name = dep.get("name")
        if not isinstance(name, str):
            raise SystemExit(
                f"error: malformed dependency entry in {path}: {dep!r}")
        if "skip_reason" in dep:
            if not isinstance(dep["skip_reason"], str):
                raise SystemExit(
                    f"error: malformed dependency entry in {path}: {dep!r}")
            continue
        version = dep.get("version")
        vulns = dep.get("vulns", [])
        if not isinstance(version, str) or not isinstance(vulns, list):
            raise SystemExit(
                f"error: malformed dependency entry in {path}: {dep!r}")
        key = f"{name.lower()} {version}"
        tokens = findings.setdefault(key, set())
        for vuln in vulns:
            if not isinstance(vuln, dict) or not isinstance(
                    vuln.get("id"), str):
                raise SystemExit(
                    f"error: malformed vulnerability entry in {path}: "
                    f"{vuln!r}")
            tokens.add(vuln["id"].lower())
            aliases = vuln.get("aliases", [])
            if not isinstance(aliases, list):
                raise SystemExit(
                    f"error: malformed aliases in {path}: {vuln!r}")
            for alias in aliases:
                if isinstance(alias, str):
                    tokens.add(alias.lower())
    return findings


def _entries(
    path: Path,
) -> tuple[list[tuple[str, str, str, list[str]]], list[tuple[str, str]]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    out: list[tuple[str, str, str, list[str]]] = []
    skipped: list[tuple[str, str]] = []
    for dep in payload["dependencies"]:
        name = dep["name"]
        if "skip_reason" in dep:
            skipped.append((name, dep["skip_reason"]))
            continue
        version = dep["version"]
        for vuln in dep.get("vulns", []):
            aliases = [a for a in vuln.get("aliases", [])
                       if isinstance(a, str)]
            out.append((name.lower(), version, vuln["id"], aliases))
    return sorted(out), skipped


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(
            "usage: python fabriek/pip_audit_diff.py BASELINE CURRENT",
            file=sys.stderr)
        return 2
    baseline_path = Path(argv[1])
    current_path = Path(argv[2])
    try:
        baseline = _load(baseline_path, "baseline")
        _load(current_path, "current")
    except SystemExit as exc:
        message = str(exc)
        if message.startswith("error: "):
            print(message, file=sys.stderr)
            return 2
        raise
    entries, skipped = _entries(current_path)
    for name, reason in skipped:
        print(f"skipped {name}: {reason}")
    if not entries:
        print("no known vulnerabilities")
        return 0
    new_count = 0
    for name, version, vuln_id, aliases in entries:
        tokens = {vuln_id.lower(), *(a.lower() for a in aliases)}
        known = bool(tokens & baseline.get(f"{name} {version}", set()))
        label = "baseline" if known else "NEW"
        if not known:
            new_count += 1
        alias_text = f" (aliases: {', '.join(aliases)})" if aliases else ""
        print(f"{label} {vuln_id} {name} {version}{alias_text}")
    if new_count:
        print(f"{new_count} new known-CVE finding(s)", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

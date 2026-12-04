"""Integrity guard for the vendored Carbon Web Components tree.

The viz pages load Carbon from ``viz/assets/vendor/`` (plan 064). The tree
is pinned by ``manifest.json``; this suite runs the vendor tool's offline
``--check`` so a corrupted, drifted, or incomplete tree fails CI.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_vendored_carbon_tree_matches_manifest():
    proc = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "vendor_carbon_wc.py"),
         "--check"], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr


def test_manifest_records_pin_and_fetch_date():
    import json
    manifest = json.loads(
        (ROOT / "src" / "fabriek" / "viz" / "vendor"
         / "manifest.json").read_text(encoding="ascii"))
    assert manifest["version"] == "2.65.0"
    assert manifest["fetched"]  # date string, recorded at vendor time
    for entry in manifest["entries"]:
        assert f"{entry}.min.js" in manifest["files"]
    assert "themes.css" in manifest["files"]


def test_text_input_shim_is_local_not_carbon():
    import json
    manifest = json.loads(
        (ROOT / "src" / "fabriek" / "viz" / "vendor"
         / "manifest.json").read_text(encoding="ascii"))
    assert "text-input" not in manifest["entries"]
    assert "text-input.min.js" not in manifest["files"]
    shim = ROOT / "src" / "fabriek" / "viz" / "assets" / "text-input.js"
    assert shim.is_file()
    assert "cds-text-input" in shim.read_text(encoding="ascii")


def test_text_input_shadow_label_is_associated_with_its_input():
    import re

    shim = (ROOT / "src" / "fabriek" / "viz" / "assets" / "text-input.js"
            ).read_text(encoding="ascii")
    label = re.search(r'<label\b[^>]*\bfor="([^"]+)"', shim)
    field = re.search(r'<input\b[^>]*\bid="([^"]+)"', shim)
    assert label is not None, "shadow label has no for attribute"
    assert field is not None, "shadow input has no id attribute"
    assert label.group(1) == field.group(1)

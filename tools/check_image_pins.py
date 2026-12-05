"""Pin-integrity checker for GHCR sandbox image references.

Scans the repository for pinned image references of the shape
ghcr.io/lukedawilson/fabriek/<image>@sha256:<hex> and resolves each pin
against GHCR. Exit 1 if any pin is dead or is a multi-arch index digest
(pins must be platform digests: _verify_digest in engine/isolation.py
matches them against RepoDigests after pull, which only ever contains
platform manifests).

Run in CI so a republished image can never leave the code pointing at a
garbage-collected manifest.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import urllib.error
import urllib.request

PIN_RE = re.compile(
    r"ghcr\.io/lukedawilson/fabriek/([a-z0-9-]+)@(sha256:[0-9a-f]{64})"
)
INDEX_CONTENT_TYPE = "application/vnd.oci.image.index.v1+json"


class Pin:
    def __init__(self, image: str, digest: str):
        self.image = image
        self.digest = digest

    def __eq__(self, other):
        return isinstance(other, Pin) and (self.image, self.digest) == (
            other.image,
            other.digest,
        )

    def __hash__(self):
        return hash((self.image, self.digest))

    def __repr__(self):
        return f"Pin({self.image!r}, {self.digest!r})"


def extract_pins(text: str) -> list[Pin]:
    return [Pin(m.group(1), m.group(2)) for m in PIN_RE.finditer(text)]


def scan_pins(root: pathlib.Path) -> list[Pin]:
    pins: list[Pin] = []
    seen: set[Pin] = set()
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix not in {".py", ".yaml", ".yml"}:
            continue
        parts = path.parts
        if any(p in {".git", "__pycache__", ".venv"} for p in parts):
            continue
        for pin in extract_pins(path.read_text(errors="replace")):
            if pin not in seen:
                seen.add(pin)
                pins.append(pin)
    return pins


def resolve(ref: str) -> tuple[bool, str]:
    """Resolve a GHCR pin. Returns (alive, content_type)."""
    repo = ref.split("@")[0].removeprefix("ghcr.io/")
    token_url = (
        "https://ghcr.io/token"
        f"?scope=repository:{repo}:pull&service=ghcr.io"
    )
    try:
        with urllib.request.urlopen(token_url, timeout=30) as resp:
            token = json.load(resp)["token"]
    except urllib.error.HTTPError as exc:
        # A missing package answers 401/403/404 on the token endpoint: that
        # is a dead pin, not an infrastructure crash.
        if exc.code in {401, 403, 404}:
            return False, ""
        raise
    manifest_url = f"https://ghcr.io/v2/{repo}/manifests/{ref.split('@')[1]}"
    request = urllib.request.Request(
        manifest_url,
        headers={
            "Accept": "application/vnd.oci.image.manifest.v1+json",
            "Authorization": f"Bearer {token}",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as resp:
            return True, resp.headers.get("Content-Type", "")
    except urllib.error.HTTPError as exc:
        if exc.code in {401, 403, 404}:
            return False, ""
        raise


def check_pins(pins: list[Pin], resolver=resolve) -> list[str]:
    problems: list[str] = []
    for pin in pins:
        ref = f"ghcr.io/lukedawilson/fabriek/{pin.image}@{pin.digest}"
        alive, content_type = resolver(ref)
        if not alive:
            problems.append(f"image {pin.image}: pin {pin.digest} not found")
            continue
        if content_type == INDEX_CONTENT_TYPE:
            problems.append(
                f"image {pin.image}: pin {pin.digest} is a multi-arch index "
                "digest; pin the platform (amd64) digest instead"
            )
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=pathlib.Path,
        default=pathlib.Path(__file__).resolve().parent.parent,
        help="repository root to scan (default: repo root)",
    )
    args = parser.parse_args(argv)
    pins = scan_pins(args.root)
    if not pins:
        print("no pinned image references found")
        return 0
    problems = check_pins(pins)
    for pin in pins:
        status = "OK" if not any(pin.digest in p and pin.image in p for p in problems) else "BAD"
        print(f"{status}  {pin.image}@{pin.digest}")
    if problems:
        print("FAIL: dead or index-digest pins:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(f"OK: {len(pins)} pin(s) alive")
    return 0


if __name__ == "__main__":
    sys.exit(main())

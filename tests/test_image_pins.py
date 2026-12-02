"""Tests for tools/check_image_pins.py - the pin-integrity checker.

The checker scans the repo for pinned GHCR image references and resolves
each pin against the registry. Tests use a fake resolver at the network
boundary and real files in tmp dirs; no real network access.
"""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "tools"))

from check_image_pins import (
    Pin,
    check_pins,
    extract_pins,
    scan_pins,
)

DEAD = "sha256:" + "0" * 64
ALIVE_PLATFORM = "sha256:" + "1" * 64
ALIVE_INDEX = "sha256:" + "2" * 64


def fake_resolver(statuses, content_types):
    """Return a resolver callable with canned (ok, content_type) answers."""

    def resolve(ref: str) -> tuple[bool, str]:
        return statuses[ref.split("@")[1]]

    return resolve


def test_extract_pins_finds_all_pins():
    text = (
        'x = "ghcr.io/lukedawilson/fabriek/dev@sha256:' + "a" * 64 + '"\n'
        "image: ghcr.io/lukedawilson/fabriek/dev-rust@sha256:" + "b" * 64 + "\n"
        "tag = ghcr.io/lukedawilson/fabriek/dev:latest\n"
    )
    pins = extract_pins(text)
    assert pins == [
        Pin("dev", "sha256:" + "a" * 64),
        Pin("dev-rust", "sha256:" + "b" * 64),
    ]


def test_scan_pins_walks_real_files(tmp_path: pathlib.Path):
    (tmp_path / "a.py").write_text(
        'REF = "ghcr.io/lukedawilson/fabriek/dev@sha256:' + "c" * 64 + '"'
    )
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.yaml").write_text(
        "image: ghcr.io/lukedawilson/fabriek/dev-dotnet@sha256:" + "d" * 64
    )
    pins = scan_pins(tmp_path)
    assert Pin("dev", "sha256:" + "c" * 64) in pins
    assert Pin("dev-dotnet", "sha256:" + "d" * 64) in pins


def test_alive_platform_pin_passes():
    resolve = fake_resolver({ALIVE_PLATFORM: (True, "application/vnd.oci.image.manifest.v1+json")}, {ALIVE_PLATFORM: "application/vnd.oci.image.manifest.v1+json"})
    problems = check_pins([Pin("dev", ALIVE_PLATFORM)], resolve)
    assert problems == []


def test_dead_pin_is_reported():
    resolve = fake_resolver({DEAD: (False, "")}, {})
    problems = check_pins([Pin("dev", DEAD)], resolve)
    assert len(problems) == 1
    assert "dev" in problems[0] and DEAD in problems[0]


def test_index_digest_pin_is_reported():
    # An index (multi-arch) digest cannot be verified against RepoDigests
    # after pull; pins must be platform digests.
    resolve = fake_resolver(
        {ALIVE_INDEX: (True, "application/vnd.oci.image.index.v1+json")},
        {ALIVE_INDEX: "application/vnd.oci.image.index.v1+json"},
    )
    problems = check_pins([Pin("dev", ALIVE_INDEX)], resolve)
    assert len(problems) == 1
    assert "index" in problems[0]


def test_token_endpoint_forbidden_is_reported_as_a_dead_pin(monkeypatch):
    # A non-existent package answers 403 on the anonymous token endpoint;
    # that is a dead pin, not an infrastructure crash.
    import urllib.error

    import check_image_pins

    def forbidden(*args, **kwargs):
        raise urllib.error.HTTPError(
            "https://ghcr.io/token", 403, "Forbidden", None, None)

    monkeypatch.setattr(check_image_pins.urllib.request, "urlopen", forbidden)
    assert check_image_pins.resolve(
        "ghcr.io/lukedawilson/fabriek/engine@sha256:" + "0" * 64
    ) == (False, "")

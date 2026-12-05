"""Exact flat-file asset lookup: no joined user path, no traversal."""

from __future__ import annotations

import os

import pytest

from fabriek.viz.server import flat_asset_path


def test_flat_asset_path_returns_an_exact_file(tmp_path):
    asset = tmp_path / "app.js"
    asset.write_text("console.log('ok')", encoding="ascii")
    (tmp_path / "other.js").write_text("x", encoding="ascii")
    path = flat_asset_path(str(tmp_path), "app.js", suffixes=(".js", ".css"))
    assert path is not None
    assert os.readlink(path) if os.path.islink(path) else path == str(asset)


def test_flat_asset_path_rejects_traversal_and_absolute_names(tmp_path):
    (tmp_path / "app.js").write_text("x", encoding="ascii")
    outside = tmp_path.parent / "outside.js"
    outside.write_text("secret", encoding="ascii")
    for name in ("../outside.js", "..", ".", str(outside),
                 "sub/app.js", "app.js/../../outside.js", ""):
        assert flat_asset_path(str(tmp_path), name,
                               suffixes=(".js", ".css")) is None


def test_flat_asset_path_rejects_directories_and_other_suffixes(tmp_path):
    (tmp_path / "dir.js").mkdir()
    (tmp_path / "app.txt").write_text("x", encoding="ascii")
    assert flat_asset_path(str(tmp_path), "dir.js", suffixes=(".js",)) is None
    assert flat_asset_path(str(tmp_path), "app.txt", suffixes=(".js",)) is None


def test_flat_asset_path_requires_the_allowlist(tmp_path):
    (tmp_path / "app.js").write_text("x", encoding="ascii")
    (tmp_path / "hidden.js").write_text("x", encoding="ascii")
    allowed = {"app.js"}
    assert flat_asset_path(str(tmp_path), "app.js", suffixes=(".js",),
                           allowed=allowed) is not None
    assert flat_asset_path(str(tmp_path), "hidden.js", suffixes=(".js",),
                           allowed=allowed) is None


def test_flat_asset_path_rejects_a_symlink(tmp_path):
    outside = tmp_path.parent / "outside-asset.js"
    outside.write_text("secret", encoding="ascii")
    link = tmp_path / "link.js"
    try:
        os.symlink(outside, link)
    except (OSError, NotImplementedError):
        pytest.skip("platform cannot create symlinks")
    assert flat_asset_path(str(tmp_path), "link.js", suffixes=(".js",)) is None


def test_flat_asset_path_missing_root_is_none(tmp_path):
    assert flat_asset_path(str(tmp_path / "missing"), "app.js",
                           suffixes=(".js",)) is None

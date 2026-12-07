"""Unit-14: one backend selection for the whole fanout invocation."""

from __future__ import annotations

import argparse

import pytest

from fabriek.engine.fanout import (
    _child_shared_flags,
    _shared_flags,
    validate_backend_selection,
)
from fabriek.engine.registry import Registry, load_extensions


def _args(**over):
    base = dict(max_attempts=None, env=None, no_viz=True, viz_port=None,
                backend=None)
    base.update(over)
    return argparse.Namespace(**base)


def test_backend_flag_is_forwarded_to_every_child():
    flags = _shared_flags(_args(backend="local"))
    assert "--backend" in flags
    assert flags[flags.index("--backend") + 1] == "local"


def test_page_active_children_keep_the_one_backend_selection(tmp_path):
    flags = _child_shared_flags(_args(backend="local"), page_active=True)
    assert "--backend" in flags
    assert flags[flags.index("--backend") + 1] == "local"


def test_no_backend_flag_means_no_forwarded_selector():
    flags = _shared_flags(_args())
    assert "--backend" not in flags


def test_unknown_backend_fails_before_any_run(tmp_path):
    registry = Registry()
    with pytest.raises(ValueError, match="unknown backend 'nope'"):
        validate_backend_selection(registry, "nope")


def test_extension_registered_backend_validates(tmp_path):
    registry = Registry()
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    load_extensions(["fabriek.plugins.local:LocalBackendExtension"], registry,
                    extensions_dir=tmp_path, workspace=workspace)
    validate_backend_selection(registry, "local")

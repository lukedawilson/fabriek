"""Unit-7: v2 checkpoint path and one-shot v1 detection."""

from __future__ import annotations

import io
import os

from fabriek.core.run import (
    LEGACY_CHECKPOINT_DB,
    V2_CHECKPOINT_DB,
    detect_legacy_state,
    emit_legacy_warning,
    v2_checkpoint_path,
)


def test_v2_and_legacy_names_differ():
    assert V2_CHECKPOINT_DB == "loop-checkpoints-v2.sqlite"
    assert LEGACY_CHECKPOINT_DB == "loop-checkpoints.sqlite"
    assert V2_CHECKPOINT_DB != LEGACY_CHECKPOINT_DB
    assert str(v2_checkpoint_path("/x")) == "/x/" + V2_CHECKPOINT_DB


def test_no_warning_when_legacy_absent(tmp_path):
    assert detect_legacy_state(tmp_path) is None


def test_legacy_present_yields_path_only_warning_and_leaves_file_untouched(
        tmp_path):
    legacy = tmp_path / LEGACY_CHECKPOINT_DB
    legacy.write_bytes(b"\x00legacy-binary-content")
    before = legacy.stat()
    warning = detect_legacy_state(tmp_path)
    assert warning is not None
    assert warning.path == str(legacy)
    assert "not migrated" in warning.message
    assert "will not be used" in warning.message
    after = legacy.stat()
    assert legacy.read_bytes() == b"\x00legacy-binary-content"
    assert after.st_mtime_ns == before.st_mtime_ns


def test_v2_absent_while_legacy_present_is_still_detected(tmp_path):
    (tmp_path / LEGACY_CHECKPOINT_DB).write_text("x")
    assert not v2_checkpoint_path(tmp_path).exists()
    assert detect_legacy_state(tmp_path) is not None


def test_emit_legacy_warning_writes_once_per_call(tmp_path):
    (tmp_path / LEGACY_CHECKPOINT_DB).write_text("x")
    stream = io.StringIO()
    emit_legacy_warning(tmp_path, stream=stream)
    emit_legacy_warning(tmp_path, stream=stream)
    assert stream.getvalue().count("ignoring legacy checkpoint") == 2


def test_emit_is_silent_without_legacy(tmp_path):
    stream = io.StringIO()
    assert emit_legacy_warning(tmp_path, stream=stream) is None
    assert stream.getvalue() == ""

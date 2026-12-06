"""V2 checkpoint location and one-shot legacy (v1) detection.

V2 writes only ``loop-checkpoints-v2.sqlite`` under ``state_dir`` and never
opens the legacy ``loop-checkpoints.sqlite``. V1 run history and checkpoints
are ignored: not migrated, not rewritten, not deleted. Detection names the
legacy path without reading its content.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

V2_CHECKPOINT_DB = "loop-checkpoints-v2.sqlite"
LEGACY_CHECKPOINT_DB = "loop-checkpoints.sqlite"


def v2_checkpoint_path(state_dir: str | Path) -> Path:
    return Path(state_dir) / V2_CHECKPOINT_DB


def legacy_checkpoint_path(state_dir: str | Path) -> Path:
    return Path(state_dir) / LEGACY_CHECKPOINT_DB


@dataclass(frozen=True)
class LegacyStateWarning:
    """A detected v1 artifact that v2 will not read."""

    path: str
    message: str


def detect_legacy_state(state_dir: str | Path) -> LegacyStateWarning | None:
    """Return a warning when a legacy checkpoint exists under ``state_dir``.

    Path existence only: the legacy file is never opened or parsed.
    """
    path = legacy_checkpoint_path(state_dir)
    if not path.exists():
        return None
    return LegacyStateWarning(
        path=str(path),
        message=(
            f"[v2] ignoring legacy checkpoint {path}: v1 run state is not "
            "migrated and will not be used; the file is left untouched "
            "(delete it yourself to reclaim space)"))


def emit_legacy_warning(state_dir: str | Path, *,
                        stream: TextIO | None = None) -> LegacyStateWarning | None:
    """Emit the v1-data warning once per run start. Returns the warning, if any."""
    warning = detect_legacy_state(state_dir)
    if warning is not None:
        print(warning.message, file=stream or sys.stderr, flush=True)
    return warning

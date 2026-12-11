#!/usr/bin/env python3
"""Regenerate or drift-check Lifecycle.tla from the lifecycle registry."""

from __future__ import annotations

import sys
from pathlib import Path

LIFECYCLE_ROOT = Path(__file__).resolve().parent / "lifecycle"
if str(LIFECYCLE_ROOT) not in sys.path:
    sys.path.insert(0, str(LIFECYCLE_ROOT))

try:
    from lifecycle_core.tla_generator import main
except ModuleNotFoundError as error:
    print(
        "cannot import lifecycle_core: install tools/lifecycle with "
        "`uv pip install -e 'tools/lifecycle[test]'`. "
        f"Import error: {error}",
        file=sys.stderr,
    )
    raise SystemExit(2) from error


if __name__ == "__main__":
    raise SystemExit(main())

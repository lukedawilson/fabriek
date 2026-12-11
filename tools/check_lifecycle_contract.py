#!/usr/bin/env python3
"""CI gate for lifecycle actions, invariants, tests, TLA+, and import guards."""

from __future__ import annotations

import sys
from pathlib import Path

LIFECYCLE_ROOT = Path(__file__).resolve().parent / "lifecycle"
if str(LIFECYCLE_ROOT) not in sys.path:
    sys.path.insert(0, str(LIFECYCLE_ROOT))

try:
    from lifecycle_core.checker import main
except ModuleNotFoundError as error:
    print(
        "cannot import lifecycle_core: install tools/lifecycle with "
        "`uv pip install -e 'tools/lifecycle[test]'` or run from the "
        f"repository checkout. Import error: {error}",
        file=sys.stderr,
    )
    raise SystemExit(2) from error


if __name__ == "__main__":
    raise SystemExit(main())

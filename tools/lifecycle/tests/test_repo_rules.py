"""Repository rules for the new lifecycle tooling folder."""

from pathlib import Path


LIFECYCLE_ROOT = Path(__file__).resolve().parents[1]


def test_lifecycle_folder_is_ascii_only():
    offenders = []
    for path in LIFECYCLE_ROOT.rglob("*"):
        if not path.is_file():
            continue
        ignored = {
            ".hypothesis",
            ".pytest_cache",
            ".tools",
            ".venv",
            "__pycache__",
        }
        if any(
            part in ignored or part.endswith(".egg-info")
            for part in path.parts
        ):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if "\u2014" in text:
            offenders.append(f"{path}: em dash")
        for number, line in enumerate(text.splitlines(), start=1):
            try:
                line.encode("ascii")
            except UnicodeEncodeError:
                offenders.append(f"{path}:{number}: non-ascii")
    assert offenders == []


def test_top_level_checker_wrapper_exists():
    wrapper = LIFECYCLE_ROOT.parent / "check_lifecycle_contract.py"
    assert wrapper.is_file()
    text = wrapper.read_text(encoding="utf-8")
    assert "lifecycle_core.checker" in text
    assert "main" in text

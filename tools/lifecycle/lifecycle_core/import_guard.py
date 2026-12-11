"""Static and runtime guards against destructive calls outside lifecycle/."""

from __future__ import annotations

import functools
import importlib
import inspect
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence


DEFAULT_DESTRUCTIVE_PATTERNS: tuple[str, ...] = (
    "from kubernetes",
    "import kubernetes",
    "kubernetes.client",
    "kubernetes_asyncio",
    "delete_namespaced_",
    "delete_collection_namespaced_",
    "patch_namespaced_",
    "replace_namespaced_",
    "transfer_to_remote",
    "archive_delete",
)

DEFAULT_SCAN_ROOTS: tuple[str, ...] = (
    "src",
    "tests",
    "tools",
    "plugins",
)

_EXCLUDED_DIRECTORIES = frozenset(
    {
        ".aidlc",
        ".claude-local",
        ".deja",
        ".fsm",
        ".git",
        ".github",
        ".hypothesis",
        ".opencode",
        ".pytest_cache",
        ".venv",
        ".venv-sandbox",
        ".tools",
        "__pycache__",
        "build",
        "dist",
        "node_modules",
        "site",
    }
)


class DestructiveCallBlocked(RuntimeError):
    """A destructive call was made outside the lifecycle folder."""


@dataclass(frozen=True)
class ImportFinding:
    path: str
    line: int
    pattern: str
    text: str

    def __str__(self) -> str:
        return (
            f"{self.path}:{self.line}: destructive call pattern "
            f"{self.pattern!r} in {self.text.strip()!r}"
        )


def _is_excluded(path: Path, root: Path) -> bool:
    try:
        parts = path.resolve().relative_to(root.resolve()).parts
    except ValueError:
        parts = path.parts
    return any(
        part in _EXCLUDED_DIRECTORIES or part.startswith(".venv")
        for part in parts
    )


def scan_destructive_imports(
    root: Path,
    *,
    allow_root: Path,
    patterns: Sequence[str] = DEFAULT_DESTRUCTIVE_PATTERNS,
    scan_roots: Sequence[str] = DEFAULT_SCAN_ROOTS,
) -> list[ImportFinding]:
    """Scan product-code Python files for destructive calls.

    Only the conventional product roots are scanned (``src``, ``tests``,
    ``tools``, ``plugins``) so vendored agent configuration and downloaded
    marketplaces cannot drown the check. ``allow_root`` is always exempt.
    """

    root = root.resolve()
    allow_root = allow_root.resolve()
    bases = [root / name for name in scan_roots if (root / name).is_dir()]
    if not bases:
        bases = [root]
    findings: list[ImportFinding] = []
    seen: set[Path] = set()
    for base in bases:
        for path in sorted(base.rglob("*.py")):
            if path in seen:
                continue
            seen.add(path)
            if _is_excluded(path, root):
                continue
            try:
                path.resolve().relative_to(allow_root)
            except ValueError:
                pass
            else:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as error:
                raise RuntimeError(
                    f"cannot scan {path} for destructive calls: {error}"
                ) from error
            for number, line in enumerate(text.splitlines(), start=1):
                for pattern in patterns:
                    if pattern in line:
                        findings.append(
                            ImportFinding(
                                path=str(path),
                                line=number,
                                pattern=pattern,
                                text=line,
                            )
                        )
    return findings


def caller_allowed(caller_file: str, allow_root: Path) -> bool:
    try:
        Path(caller_file).resolve().relative_to(allow_root.resolve())
    except ValueError:
        return False
    return True


def _caller_file() -> str:
    frame = inspect.currentframe()
    if frame is None:
        raise DestructiveCallBlocked(
            "cannot determine the caller of a protected destructive call"
        )
    current = frame.f_back
    guard_file = __file__
    while current is not None:
        filename = current.f_code.co_filename
        if filename != guard_file:
            return filename
        current = current.f_back
    raise DestructiveCallBlocked(
        "cannot determine the caller of a protected destructive call"
    )


def protect_callable(
    function: Callable[..., object],
    *,
    allow_root: Path,
    name: str | None = None,
) -> Callable[..., object]:
    """Wrap ``function`` so callers outside ``allow_root`` are rejected."""

    label = name or getattr(function, "__qualname__", repr(function))

    @functools.wraps(function)
    def guarded(*args: object, **kwargs: object) -> object:
        caller = _caller_file()
        if not caller_allowed(caller, allow_root):
            raise DestructiveCallBlocked(
                f"destructive call to {label} from {caller} is outside the "
                f"lifecycle folder {allow_root}"
            )
        return function(*args, **kwargs)

    return guarded


@dataclass(frozen=True)
class ProtectedCall:
    module: str
    attribute: str


def install_import_guard(
    protected: Iterable[ProtectedCall],
    *,
    allow_root: Path,
) -> None:
    """Patch external destructive entry points at import time.

    A missing module or attribute is an error, never a silent skip.
    """

    for call in protected:
        try:
            module = importlib.import_module(call.module)
        except ImportError as error:
            raise ImportError(
                f"cannot install lifecycle import guard: module "
                f"{call.module!r} is not importable: {error}"
            ) from error
        if not hasattr(module, call.attribute):
            raise AttributeError(
                f"cannot install lifecycle import guard: {call.module!r} "
                f"has no attribute {call.attribute!r}"
            )
        original = getattr(module, call.attribute)
        setattr(
            module,
            call.attribute,
            protect_callable(
                original,
                allow_root=allow_root,
                name=f"{call.module}.{call.attribute}",
            ),
        )

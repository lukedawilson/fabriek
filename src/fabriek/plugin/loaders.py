"""The public document-loader contract.

A pipeline may declare document loaders that inject task context (a doc map
plus a subject) into a run. Loaders and backend providers share one public
package, ``fabriek.plugin``; this leaf module is the loader-facing half of it.

Like the rest of ``fabriek.plugin`` it uses the Python standard library only
and is versioned with the ``fabriek`` distribution.
"""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

_SLUG_INVALID = re.compile(r"[^A-Za-z0-9._-]+")


class PluginUsageError(Exception):
    """A loud plugin usage error - the CLI maps it to exit code 2."""

    code = "plugin-usage"


def default_slug(value: str) -> str:
    """Sanitize any string into a git-safe worktree/branch name segment."""
    slug = _SLUG_INVALID.sub("-", str(value))
    while ".." in slug:
        slug = slug.replace("..", ".")
    slug = slug.strip(".-")
    if not slug:
        raise ValueError(
            f"cannot derive a git-safe slug from {value!r} - it has no "
            "usable characters")
    return slug


@dataclass(frozen=True)
class FanoutEntry:
    """One document source: a git-safe slug, a table label, and the argv
    fragment that selects this source on a stock single-run invocation."""

    slug: str
    label: str
    invocation: tuple[str, ...]


class DocumentLoader(Protocol):
    """Supplies the pipeline's doc bundle and subject.

    A loader is selected by its CLI flag at invocation; a ``defaultable``
    loader may also run with no flag. The optional hooks ``default_source_slug``
    (the source slug for a zero-source run) and ``sources`` (a source path per
    doc key) are probed at runtime when a loader provides them.
    """

    name: str
    defaultable: bool

    def add_cli_args(self, parser: argparse.ArgumentParser, *,
                     multi: bool = False) -> None: ...

    def resolve(self, args: argparse.Namespace) -> tuple[dict[str, str], str]:
        """Return (docs, subject). Empty docs fail fast at the call site."""
        ...


class FanoutCapableLoader(DocumentLoader, Protocol):
    """A loader that can launch one run per document source."""

    def fanout_entries(self, args: argparse.Namespace) -> list[FanoutEntry] | None:
        """One entry per parsed value, or None when its flags were absent."""
        ...


@runtime_checkable
class DocumentLoaderRegistry(Protocol):
    """The registration surface a document loader receives."""

    def add_document_loader(self, loader: DocumentLoader) -> None: ...

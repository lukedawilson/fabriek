"""AI-DLC document-loader extension. Loading IS choosing: name
`fabriek.engine.extensions.aidlc:AidlcExtension` in the pipeline's
`extensions:` list and the pipeline gains `--aidlc-unit` - the unit
directory name under `aidlc-docs/construction/` (e.g. `unit-3`,
`support-for-windows`), matched verbatim - plus bare-run autodetect of
the current unit from the Current Stage line of
`aidlc-docs/aidlc-state.md`.

No input mangling. AI-DLC's own ruleset imposes no naming convention on
unit directories (`{unit-name}` is a free placeholder), so the extension
imposes none either: the slug is the directory name, exactly. `U3`, `3`,
`004` and friends are NOT accepted unless a directory is literally named
that. The Current Stage line names the unit as its directory name
("Unit unit-3", "Unit support-for-windows") for autodetect.
"""

import argparse
import re
from pathlib import Path

_DOC_SUFFIXES = (".md", ".yaml", ".yml", ".txt")


def _contained_source(path: Path, containment_root: Path | None) -> Path:
    """Require an AI-DLC source to resolve inside the cluster clone.

    Local calls pass ``None`` and keep their existing path behavior. Cluster
    calls pass the clone root so a symlink inside ``aidlc-docs`` cannot read
    a worker file outside it.
    """
    if containment_root is None:
        return path
    root = Path(containment_root).resolve()
    try:
        Path(path).resolve().relative_to(root)
    except ValueError as exc:
        raise RuntimeError(
            f"AI-DLC source {path} escapes the cluster clone {root}") from exc
    return path


def resolve_unit_docs_with_sources(
        docs_dir: Path | str, unit_slug: str, *,
        containment_root: Path | None = None,
        ) -> tuple[dict[str, str], dict[str, Path]]:
    """Resolve one AI-DLC unit into (docs, sources). ``docs`` maps each
    doc's workspace-relative key to its content; ``sources`` maps the same
    key to its on-disk file so the brief regeneration gate can re-read it
    (033 D4)."""
    docs: dict[str, str] = {}
    sources: dict[str, Path] = {}
    docs_dir = Path(docs_dir)
    unit_slug = unit_slug.strip()
    if containment_root is not None and (
            not unit_slug or "/" in unit_slug or "\\" in unit_slug
            or unit_slug in (".", "..")):
        raise RuntimeError(
            f"AI-DLC unit {unit_slug!r} must be one path component")

    construction_dir = docs_dir / "construction"
    unit_dir: Path | None = None
    if construction_dir.is_dir():
        for entry in sorted(construction_dir.iterdir()):
            if entry.is_dir() and entry.name == unit_slug:
                unit_dir = entry
                break

    if unit_dir is None:
        available = ""
        if construction_dir.is_dir():
            names = sorted(p.name for p in construction_dir.iterdir() if p.is_dir())
            available = f" (available: {', '.join(names)})"
        raise FileNotFoundError(
            f"No unit directory named '{unit_slug}' under {construction_dir}"
            f"{available or ' (no unit directories found)'}")

    for file in sorted(unit_dir.rglob("*")):
        if file.is_file() and file.suffix in _DOC_SUFFIXES:
            _contained_source(file, containment_root)
            key = file.relative_to(unit_dir).as_posix()
            docs[key] = file.read_text(encoding="utf-8")
            sources[key] = file

    # At this point docs holds only unit-dir files - an empty load means the
    # pipeline would build context from inception docs alone (the 2026-07-19
    # U3 silent-degradation bug). Fail fast instead.
    if not any(not k.startswith("inception/") for k in docs):
        raise RuntimeError(
            f"Unit dir {unit_dir} matched but yielded no docs - "
            "refusing to build context from inception docs alone")

    # Namespaced keys so an inception doc can never silently overwrite a
    # unit doc with the same filename.
    inception = docs_dir / "inception" / "application-design"
    if inception.is_dir():
        for file in sorted(inception.iterdir()):
            if file.is_file() and file.suffix in (".md", ".txt"):
                _contained_source(file, containment_root)
                docs[f"inception/{file.name}"] = file.read_text(encoding="utf-8")
                sources[f"inception/{file.name}"] = file

    # The unit's code-generation plans are the build spec - absent is fine,
    # present is how the spec reaches agents. Two shapes are in the wild:
    # bare (`unit-3-code-generation-plan.md`) and infixed
    # (`unit-3-scan-core-types-code-generation-plan.md`); the bare shape must
    # not be lost, and neither pattern may leak into a slug that merely
    # extends this one (unit-3 must not match a unit-30 plan).
    plans_dir = docs_dir / "construction" / "plans"
    if plans_dir.is_dir():
        for pattern in (f"{unit_slug}-code-generation-plan.md",
                        f"{unit_slug}-*-code-generation-plan.md"):
            for file in sorted(plans_dir.glob(pattern)):
                _contained_source(file, containment_root)
                docs[f"plans/{file.name}"] = file.read_text(encoding="utf-8")
                sources[f"plans/{file.name}"] = file

    return docs, sources


def resolve_unit_docs(docs_dir: Path | str, unit_slug: str, *,
                      containment_root: Path | None = None
                      ) -> dict[str, str]:
    docs, _ = resolve_unit_docs_with_sources(
        docs_dir, unit_slug, containment_root=containment_root)
    return docs


def get_current_unit(docs_dir: Path | str, *,
                     containment_root: Path | None = None) -> str:
    """Read the current unit slug from the aidlc-state.md Current Stage line.

    The stage line must name the unit as its directory name ("Unit unit-3",
    "Unit support-for-windows"); the slug is returned verbatim for a direct
    directory match.
    """
    state_file = Path(docs_dir) / "aidlc-state.md"
    if not state_file.is_file():
        raise FileNotFoundError(f"aidlc-state file not found: {state_file}")
    _contained_source(state_file, containment_root)
    # Anchor to the Current Stage line - the file accumulates history, so an
    # unanchored search could silently pick up an earlier "Unit N" mention.
    match = re.search(r"Current Stage[^\n]*Unit ([\w-]+(?:\.[\w-]+)*)", state_file.read_text(encoding="utf-8"))
    if not match:
        raise RuntimeError(
            f"Could not determine current unit from {state_file} "
            "(no 'Unit <slug>' in the Current Stage line)")
    return match.group(1)


class AidlcDocumentLoader:
    """`--aidlc-unit` (a unit directory name, matched verbatim), or bare-run
    autodetect from the Current Stage line of aidlc-state.md."""

    name = "ai-dlc"
    defaultable = True

    def __init__(self, docs_dir: Path | str = "aidlc-docs", *,
                 containment_root: Path | None = None):
        self.docs_dir = Path(docs_dir)
        self.containment_root = containment_root

    def default_source_slug(self) -> str | None:
        """The current unit's slug for a zero-source run, or None when the
        state file or Current Stage line cannot be resolved."""
        try:
            return get_current_unit(
                self.docs_dir, containment_root=self.containment_root)
        except (FileNotFoundError, RuntimeError):
            return None

    def add_cli_args(self, parser: argparse.ArgumentParser, *,
                     multi: bool = False) -> None:
        help_text = ("AI-DLC unit: the unit directory name under "
                     "aidlc-docs/construction/ (e.g. unit-3 or "
                     "support-for-windows), matched verbatim; "
                     "defaults to the current unit in "
                     "aidlc-docs/aidlc-state.md")
        if multi:
            parser.add_argument("--aidlc-unit", metavar="SLUG",
                                action="append", default=None,
                                help=help_text + "; repeatable: one run per unit")
        else:
            parser.add_argument("--aidlc-unit", metavar="SLUG", default=None,
                                help=help_text)

    def fanout_entries(self, args: argparse.Namespace):
        """One entry per repeated --aidlc-unit value (None when absent). The
        child resolves unit docs inside its own worktree."""
        from fabriek.engine.fanout import FanoutEntry, default_slug
        values = getattr(args, "aidlc_unit", None)
        if not values:
            return None
        if not isinstance(values, list):
            values = [values]
        return [
            FanoutEntry(slug=default_slug(value), label=f"unit {value}",
                        invocation=("--aidlc-unit", value))
            for value in values
        ]

    def resolve(self, args: argparse.Namespace) -> tuple[dict[str, str], str]:
        unit = args.aidlc_unit or get_current_unit(
            self.docs_dir, containment_root=self.containment_root)
        return resolve_unit_docs(
            self.docs_dir, unit,
            containment_root=self.containment_root), f"unit {unit}"

    def sources(self, args: argparse.Namespace) -> dict[str, Path]:
        """Source path for every resolved doc key (033): the regeneration
        gate re-reads these from disk so a mid-run unit-plan edit is detected."""
        unit = args.aidlc_unit or get_current_unit(
            self.docs_dir, containment_root=self.containment_root)
        _, sources = resolve_unit_docs_with_sources(
            self.docs_dir, unit, containment_root=self.containment_root)
        return sources

    def unit_dir(self, args: argparse.Namespace) -> Path:
        """The active unit directory (036): where the engine lane boundary
        looks for ``engine-allowlist.yaml``."""
        unit = (getattr(args, "aidlc_unit", None)
                or get_current_unit(self.docs_dir,
                                    containment_root=self.containment_root))
        unit_dir = Path(self.docs_dir) / "construction" / unit
        _contained_source(unit_dir, self.containment_root)
        return unit_dir


class AidlcExtension:
    name = "ai-dlc"

    def register(self, registry) -> None:
        registry.add_document_loader(AidlcDocumentLoader())

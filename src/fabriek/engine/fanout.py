"""The unified worktree orchestrator - launch one independent pipeline run
per document source, each in its own git worktree and branch.

Every `fabriek` run takes this path unless it is already a child (the token
env is set) or is running inside a loop worktree (it then runs in place). The
planner is a pure function of the collected entries plus the git facts (base
commit, repo root, re-rooted pipeline and document paths); the executor is two
phases so a worktree-creation failure never strands a running child: create or
reuse every worktree first, then spawn children for the entries that are
ready. An existing worktree and branch are reused, never recreated.

Children are stock single-run CLI invocations (`python -m fabriek`)
started in their worktree. Completion is detected from a per-run token the
child echoes as a machine line (`FABRIEK_FANOUT_OUTCOME:<token>:...`), not
from exit codes, because a child with viz keeps serving after its run
finishes; matching an exact token rather than a human sentence keeps
arbitrary child output from being mistaken for a terminal signal. Every
repo-to-parent machine line carries the parent token before its payload
(``<prefix><token>:<json>``), so output an LLM or document source can
influence cannot impersonate protocol state. Nothing
here pushes, merges, rebases, or lands: the operator merges each branch by
hand.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TextIO

from .companions import CompanionError, resolve_companions
from .fanout_progress import (
    ABORTED,
    FAILED,
    PASSED,
    SKIPPED,
    _utc_now,
)
from .registry import DocumentLoader, Registry

DEFAULT_SOURCE_SLUG = "run"

TOKEN_ENV = "FABRIEK_FANOUT_TOKEN"
PARENT_TOKEN_ENV = "FABRIEK_FANOUT_PARENT_TOKEN"
RUNS_ENV = "FABRIEK_FANOUT_RUNS"
OUTCOME_PREFIX = "FABRIEK_FANOUT_OUTCOME:"
ENTRY_PREFIX = "FABRIEK_FANOUT_ENTRY:"
PLANNED_PREFIX = "FABRIEK_FANOUT_PLANNED:"
ENTRY_STARTED_PREFIX = "FABRIEK_FANOUT_ENTRY_STARTED:"
REPO_OUTCOME_PREFIX = "FABRIEK_FANOUT_REPO_OUTCOME:"
FANOUT_ID_ENV = "FABRIEK_FANOUT_ID"
FANOUT_LANDING_ENV = "FABRIEK_FANOUT_LANDING_URL"
FANOUT_AUTO_OPEN_ENV = "FABRIEK_FANOUT_AUTO_OPEN"
FANOUT_REPO_ENV = "FABRIEK_FANOUT_REPO"
FANOUT_REPO_ID_ENV = "FABRIEK_FANOUT_REPO_ID"
FANOUT_BRANCH_ENV = "FABRIEK_FANOUT_BRANCH"
FANOUT_SLUG_ENV = "FABRIEK_FANOUT_SLUG"
_VIZ_URL = re.compile(r"Live graph viz: (http://\S+)")
_SLUG_INVALID = re.compile(r"[^A-Za-z0-9._-]+")

_SIGTERM_GRACE_SECONDS = 10.0
_CHILD_EOF_WAIT_SECONDS = 30


class FanoutUsageError(Exception):
    """A loud usage error - the caller maps it to exit code 2."""


@dataclass(frozen=True)
class FanoutEntry:
    """One document source: a git-safe slug, a table label, and the argv
    fragment that selects this source on a stock single-run invocation."""

    slug: str
    label: str
    invocation: tuple[str, ...]


@dataclass(frozen=True)
class FanoutPlanEntry:
    entry: FanoutEntry
    branch: str
    worktree: Path
    pipeline: Path
    argv: tuple[str, ...]


@dataclass(frozen=True)
class FanoutPlan:
    repo_root: Path
    base_ref: str
    base_commit: str
    worktree_root: Path
    entries: tuple[FanoutPlanEntry, ...]


@dataclass(frozen=True)
class FanoutStatus:
    slug: str
    branch: str
    worktree: Path
    viz_url: str | None
    outcome: str
    started_at: str = ""
    finished_at: str = ""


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


def validate_worktree_prefix(prefix: str) -> str:
    """Reject a prefix that could escape ``--worktree-root``.

    The prefix is operator input, so an unsafe value is refused loudly rather
    than silently normalized: a silent rewrite of ``foo/../bar`` would hide a
    path escape attempt.
    """
    if not prefix:
        raise FanoutUsageError("--worktree-prefix must not be empty")
    if "/" in prefix or "\\" in prefix:
        raise FanoutUsageError(
            f"--worktree-prefix {prefix!r} must not contain a path separator")
    if "\x00" in prefix:
        raise FanoutUsageError(
            "--worktree-prefix must not contain a NUL character")
    if ".." in prefix:
        raise FanoutUsageError(
            f"--worktree-prefix {prefix!r} must not contain '..'")
    if prefix.startswith("-"):
        raise FanoutUsageError(
            f"--worktree-prefix {prefix!r} must not start with '-'")
    if prefix.endswith(".") or prefix.endswith("-"):
        raise FanoutUsageError(
            f"--worktree-prefix {prefix!r} must not end with '.' or '-'")
    if Path(prefix).is_absolute():
        raise FanoutUsageError(
            f"--worktree-prefix {prefix!r} must not be an absolute path")
    if default_slug(prefix) != prefix:
        raise FanoutUsageError(
            f"--worktree-prefix {prefix!r} is not a git-safe name segment "
            f"(expected {default_slug(prefix)!r})")
    return prefix


def worktree_name(slug: str, prefix: str | None = None) -> str:
    """The worktree directory name. A cross-repo child namespaces its
    worktrees with ``fanout-<repo>@<slug>``; ``@`` cannot appear in either
    normalized slug, so the boundary is unambiguous. Single-repo runs keep
    the legacy ``fanout-<slug>`` name."""
    if prefix:
        validate_worktree_prefix(prefix)
        return f"fanout-{prefix}@{slug}"
    return f"fanout-{slug}"


def build_fanout_parser(registry: Registry,
                        argv: Sequence[str]) -> argparse.ArgumentParser:
    """The full fanout parser: fanout flags plus each fanout-capable loader's
    flags registered with ``multi=True``. A loader that cannot register
    multi-value flags, or that lacks ``fanout_entries``, contributes nothing;
    if its flag is present the invocation is refused before any worktree
    exists."""
    parser = _fanout_parser()
    for loader in registry.document_loaders:
        try:
            loader.add_cli_args(parser, multi=True)
        except TypeError:
            _refuse_non_capable(registry, loader, argv)
            continue
        if not callable(getattr(loader, "fanout_entries", None)):
            _refuse_non_capable(registry, loader, argv)
    return parser


def collect_fanout_entries(registry: Registry,
                           args: argparse.Namespace) -> list[FanoutEntry]:
    """Entry order: loaders in registry order, values in argv order within a
    loader. Deterministic and semantically irrelevant - every entry launches
    independently."""
    entries: list[FanoutEntry] = []
    for loader in registry.document_loaders:
        factory = getattr(loader, "fanout_entries", None)
        if not callable(factory):
            continue
        found = factory(args)
        if found:
            entries.extend(found)
    return entries


def validate_entries(entries: Sequence[FanoutEntry]) -> None:
    seen: dict[str, str] = {}
    for entry in entries:
        other = seen.get(entry.slug)
        if other is not None:
            raise FanoutUsageError(
                f"duplicate fanout slug {entry.slug!r} from {other!r} and "
                f"{entry.label!r}")
        seen[entry.slug] = entry.label


def resolve_default_entries(registry: Registry) -> list[FanoutEntry]:
    """A zero-source run resolves the sole defaultable loader's source slug;
    ``run`` is the fallback when no loader (or hook) resolves one."""
    defaultable = [loader for loader in registry.document_loaders
                   if getattr(loader, "defaultable", False)]
    if len(defaultable) == 1:
        hook = getattr(defaultable[0], "default_source_slug", None)
        resolved = hook() if callable(hook) else None
        if resolved:
            return [FanoutEntry(slug=default_slug(resolved),
                                label=f"{defaultable[0].name} {resolved}",
                                invocation=())]
    return [FanoutEntry(slug=DEFAULT_SOURCE_SLUG, label=DEFAULT_SOURCE_SLUG,
                        invocation=())]


def in_loop_worktree(cwd: Path) -> bool:
    """True when ``cwd`` is a checkout whose branch is under ``loop/`` - a
    loop worktree, where the engine runs in place instead of nesting one."""
    result = _git("rev-parse", "--abbrev-ref", "HEAD", cwd=Path(cwd))
    if result.returncode != 0:
        return False
    return result.stdout.strip().startswith("loop/")


def resolve_repo_root(cwd: Path) -> Path:
    """The main checkout root. A non-repo cwd is a loud usage error."""
    result = _git("rev-parse", "--show-toplevel", cwd=Path(cwd))
    top = result.stdout.strip()
    if result.returncode != 0 or not top:
        detail = result.stderr.strip() or result.stdout.strip()
        raise FanoutUsageError(
            f"{cwd} is not a git repository: {detail or 'git rev-parse failed'}")
    return Path(top)


def plan_fanout(entries: Sequence[FanoutEntry], *, pipeline: Path,
                repo_root: Path, base_ref: str, worktree_root: Path,
                shared_flags: Sequence[str],
                worktree_prefix: str | None = None) -> FanoutPlan:
    """Resolve the base commit once, re-root the pipeline into each worktree,
    and compute every child argv. Git reads only - no mutation happens here."""
    repo_root = Path(repo_root).resolve()
    base_commit = _resolve_commit(repo_root, base_ref)
    pipeline_abs = Path(pipeline).resolve()
    try:
        pipeline_rel = pipeline_abs.relative_to(repo_root)
    except ValueError:
        raise FanoutUsageError(
            f"pipeline file {pipeline_abs} must be inside the git repository "
            f"{repo_root} so it can be re-rooted into each worktree")
    tracked = _git("cat-file", "-e", f"{base_commit}:{pipeline_rel.as_posix()}",
                   cwd=repo_root)
    if tracked.returncode != 0:
        raise FanoutUsageError(
            f"pipeline file {pipeline_rel} is not tracked in {base_ref} "
            f"({base_commit}); commit it before running fanout")
    root = Path(worktree_root).expanduser()
    if not root.is_absolute():
        root = Path.cwd() / root
    root = root.resolve()
    planned: list[FanoutPlanEntry] = []
    for entry in entries:
        worktree = root / worktree_name(entry.slug, worktree_prefix)
        child_pipeline = worktree / pipeline_rel
        child_invocation = _re_root_document_paths(
            entry.invocation, repo_root, worktree)
        argv = (sys.executable, "-P", "-m", "fabriek",
                str(child_pipeline), *child_invocation, *shared_flags)
        planned.append(FanoutPlanEntry(
            entry=entry, branch=f"loop/fanout/{entry.slug}",
            worktree=worktree, pipeline=child_pipeline, argv=argv))
    return FanoutPlan(repo_root=repo_root, base_ref=base_ref,
                      base_commit=base_commit, worktree_root=root,
                      entries=tuple(planned))


def _re_root_document_paths(invocation: Sequence[str], repo_root: Path,
                            worktree: Path) -> tuple[str, ...]:
    """Re-root document-source paths inside the repo into the worktree, so the
    child reads and stamps the worktree's own tracked copy."""
    out: list[str] = []
    for token in invocation:
        path = Path(token)
        if path.is_absolute():
            try:
                rel = path.relative_to(repo_root)
            except ValueError:
                pass
            else:
                out.append(str(worktree / rel))
                continue
        out.append(token)
    return tuple(out)


def _worktree_branch_map(repo_root: Path) -> dict[str, Path]:
    """Parse ``git worktree list --porcelain`` into branch -> checkout path."""
    result = _git("worktree", "list", "--porcelain", cwd=Path(repo_root))
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        raise FanoutUsageError(
            "git worktree list --porcelain failed: "
            f"{detail or f'exit {result.returncode}'}")
    mapping: dict[str, Path] = {}
    path: Path | None = None
    for line in result.stdout.splitlines():
        if line.startswith("worktree "):
            path = Path(line[len("worktree "):])
        elif line.startswith("branch refs/heads/") and path is not None:
            mapping[line[len("branch refs/heads/"):]] = path
    return mapping


def branch_checkout_path(repo_root: Path, branch: str) -> Path | None:
    """Where ``branch`` is currently checked out, or None."""
    return _worktree_branch_map(repo_root).get(branch)


def _existing_worktree_error(repo_root: Path, worktree: Path,
                             branch: str) -> str | None:
    """The usage error for an existing target directory, or None when the
    directory is the registered checkout for ``branch``. Shared by
    ``create_worktree`` and the dry-run preflight so both enforce the same
    ownership and branch rules."""
    target = Path(worktree)
    if not target.exists():
        return None
    if not _branch_exists(repo_root, branch):
        return (
            f"worktree {target} exists but branch {branch} is missing; "
            f"remove it with `git worktree remove {target}` and retry")
    registered = branch_checkout_path(repo_root, branch)
    if registered is None:
        return (
            f"worktree {target} exists but this repository does not "
            f"register branch {branch} there; the directory belongs to "
            f"another repository. Remove that checkout with "
            f"`git worktree remove {target}` from the owning "
            f"repository (or delete the directory), then rerun")
    if registered.resolve() != target.resolve():
        return (
            f"worktree {target} exists but branch {branch} is "
            f"registered at {registered}; remove that checkout with "
            f"`git worktree remove {registered}` or move it with "
            f"`git worktree move {registered} {target}`, then rerun")
    return None


def worktree_conflict(repo_root: Path, worktree: Path, branch: str) -> str | None:
    """An operator-procedure message when ``branch`` conflicts with an
    existing checkout: either the target directory exists but is not this
    branch's registered worktree, or the branch is checked out somewhere
    else. The engine never switches, moves, or removes an existing checkout
    implicitly."""
    target = Path(worktree)
    if target.exists():
        return _existing_worktree_error(repo_root, target, branch)
    checked_out = branch_checkout_path(repo_root, branch)
    if checked_out is None:
        return None
    slug = branch.rsplit("/", 1)[-1]
    legacy = Path(repo_root).parent / f"fanout-{slug}"
    if checked_out.resolve() == legacy.resolve():
        return (
            f"branch {branch} is already checked out at the legacy worktree "
            f"{checked_out}; move it with "
            f"`git worktree move {checked_out} {target}` or discard it with "
            f"`git worktree remove {checked_out}`, then rerun")
    return (
        f"branch {branch} is already checked out at {checked_out}; switch "
        f"that checkout to another branch or remove that worktree with "
        f"`git worktree remove {checked_out}`, then rerun")


def check_plan_conflicts(plan: FanoutPlan) -> None:
    """Dry-run preflight: a held entry branch is a usage error naming the
    actual checkout and operator procedure."""
    for item in plan.entries:
        conflict = worktree_conflict(plan.repo_root, item.worktree,
                                     item.branch)
        if conflict is not None:
            raise FanoutUsageError(conflict)


def translate_manifest_runs(registry: Registry, raw: str) -> tuple[str, ...]:
    """Turn the parent's ``FABRIEK_FANOUT_RUNS`` JSON into raw argv flags.

    Loader-owned options resolve through ``registry.cli_option_owners``;
    unknown keys and orchestration options (which no loader owns) are usage
    errors, never forwarded.
    """
    try:
        items = json.loads(raw)
    except (TypeError, ValueError):
        raise FanoutUsageError(f"{RUNS_ENV} is not valid JSON")
    if not isinstance(items, list):
        raise FanoutUsageError(f"{RUNS_ENV} must be a JSON list")
    flags: list[str] = []
    for item in items:
        if not isinstance(item, dict) or len(item) != 1:
            raise FanoutUsageError(
                f"each {RUNS_ENV} item must be a one-key mapping")
        key, value = next(iter(item.items()))
        if not isinstance(value, str):
            raise FanoutUsageError(
                f"{RUNS_ENV} value for {key!r} must be a string")
        option = f"--{key}"
        if option not in registry.cli_option_owners:
            raise FanoutUsageError(
                f"unknown run option {key!r} in {RUNS_ENV}; it is not a "
                "document-loader option")
        flags.extend([option, value])
    return tuple(flags)


def validate_entry_containment(entries: Sequence[FanoutEntry],
                               repo_root: Path) -> None:
    """Manifest mode: every absolute document path must resolve inside the
    repo, so two repos never silently share and modify one external file."""
    root = Path(repo_root).resolve()
    for entry in entries:
        for token in entry.invocation:
            path = Path(token)
            if not path.is_absolute():
                continue
            try:
                path.resolve().relative_to(root)
            except ValueError:
                raise FanoutUsageError(
                    f"document path {token} for {entry.label!r} resolves "
                    f"outside the repo {root}")


def _branch_exists(repo_root: Path, branch: str) -> bool:
    result = _git("show-ref", "--verify", "--quiet", f"refs/heads/{branch}",
                  cwd=Path(repo_root))
    return result.returncode == 0


def create_worktree(repo_root: Path, worktree: Path, branch: str,
                    base_commit: str) -> str | None:
    """Create or reuse one entry's worktree. Returns an error message or None;
    an existing directory without its branch is a loud usage error."""
    worktree = Path(worktree)
    if worktree.exists():
        conflict = _existing_worktree_error(repo_root, worktree, branch)
        if conflict is not None:
            raise FanoutUsageError(conflict)
        return None
    conflict = worktree_conflict(repo_root, worktree, branch)
    if conflict is not None:
        return conflict
    try:
        worktree.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return str(exc)
    if _branch_exists(repo_root, branch):
        args = ("worktree", "add", str(worktree), branch)
    else:
        args = ("worktree", "add", str(worktree), "-b", branch, base_commit)
    result = _git(*args, cwd=Path(repo_root))
    if result.returncode == 0:
        return None
    return (result.stderr.strip() or result.stdout.strip()
            or f"git worktree add exited {result.returncode}")


def render_plan(plan: FanoutPlan) -> str:
    lines = [
        f"fanout plan: {len(plan.entries)} entries",
        f"repo: {plan.repo_root}",
        f"base-ref: {plan.base_ref} -> {plan.base_commit}",
        f"worktree-root: {plan.worktree_root}",
        "",
    ]
    for item in plan.entries:
        lines.extend([
            f"slug:     {item.entry.slug}",
            f"  label:    {item.entry.label}",
            f"  branch:   {item.branch}",
            f"  worktree: {_display_path(item.worktree, plan.repo_root)}",
            f"  pipeline: {_display_path(item.pipeline, plan.repo_root)}",
            "  argv:     " + " ".join(shlex.quote(part) for part in item.argv),
            "",
        ])
    return "\n".join(lines).rstrip("\n") + "\n"


def render_table(rows: Sequence[FanoutStatus], repo_root: Path) -> str:
    """The final status table - a pure function of the rows."""
    headers = ["slug", "branch", "worktree", "viz URL", "outcome"]
    cells = [
        [row.slug, row.branch, _display_path(row.worktree, repo_root),
         row.viz_url or "-", row.outcome]
        for row in rows
    ]
    widths = [len(header) for header in headers]
    for row in cells:
        for index, value in enumerate(row):
            widths[index] = max(widths[index], len(value))
    header = "  ".join(value.ljust(width)
                       for value, width in zip(headers, widths))
    rule = "  ".join("-" * width for width in widths)
    body = ["  ".join(value.ljust(width)
                      for value, width in zip(row, widths)) for row in cells]
    return "\n".join([header, rule, *body]) + "\n"


def aggregate_exit_code(rows: Sequence[FanoutStatus]) -> int:
    if rows and all(row.outcome == PASSED for row in rows):
        return 0
    return 1


def extract_viz_url(line: str) -> str | None:
    match = _VIZ_URL.search(line)
    return match.group(1) if match else None


def match_outcome_line(line: str, token: str) -> str | None:
    prefix = f"{OUTCOME_PREFIX}{token}:"
    if line.startswith(prefix):
        status = line[len(prefix):]
        if status in ("SUCCESS", "FAILURE"):
            return status
    return None


def _child_env(token: str, *, branch: str | None = None,
               slug: str | None = None,
               fanout_id: str | None = None,
               landing_url: str | None = None,
               auto_open: bool | None = None,
               repo: str | None = None,
               repo_id: str | None = None) -> dict[str, str]:
    """The child environment, with ``None`` preserving the inherited value.

    A page-active top-level run passes explicit values (and ``auto_open``
    ``False`` to suppress an inherited auto-open); a nested repo orchestrator
    passes ``None`` everywhere so its grandchildren inherit the outer page's
    id, back link, auto-open flag, and manifest repo alias unchanged.
    """
    env = {**os.environ}
    env.pop(PARENT_TOKEN_ENV, None)
    env.pop(RUNS_ENV, None)
    if branch is not None:
        env[FANOUT_BRANCH_ENV] = branch
    if slug is not None:
        env[FANOUT_SLUG_ENV] = slug
    if fanout_id is not None:
        env[FANOUT_ID_ENV] = fanout_id
    if landing_url is not None:
        env[FANOUT_LANDING_ENV] = landing_url
    if auto_open is not None:
        if auto_open:
            env[FANOUT_AUTO_OPEN_ENV] = "1"
        else:
            env.pop(FANOUT_AUTO_OPEN_ENV, None)
    if repo is not None:
        env[FANOUT_REPO_ENV] = repo
    if repo_id is not None:
        env[FANOUT_REPO_ID_ENV] = repo_id
    env[TOKEN_ENV] = token
    return env


def classify_outcome(*, finished: bool, failed: bool,
                     returncode: int | None) -> str:
    """Token-protocol classification with the dead-process fallback for
    `--no-viz` children (which exit on their own without a SUCCESS line)."""
    if failed:
        return FAILED
    if finished:
        return PASSED
    if returncode == 0:
        return PASSED
    return ABORTED


@dataclass
class StreamResult:
    viz_url: str | None = None
    finished: bool = False
    failed: bool = False
    eof: bool = False


def consume_stream(stream: Iterable[str], slug: str, out: TextIO,
                   token: str,
                   on_viz_url: Callable[[str], None] | None = None,
                   ) -> StreamResult:
    """Prefix each child line into the parent's stdout and capture the URL and
    token-protocol outcome. A SUCCESS line for this run's token stops the read:
    the child is idle at its keep-alive, so waiting for EOF would block
    forever. A FAILURE line is recorded and reading continues."""
    result = StreamResult()
    for raw in stream:
        line = raw.rstrip("\n")
        print(f"[{slug}] {line}", file=out, flush=True)
        url = extract_viz_url(line)
        if url is not None:
            first = result.viz_url is None
            result.viz_url = url
            if first and on_viz_url is not None:
                on_viz_url(url)
        status = match_outcome_line(line, token)
        if status == "FAILURE":
            result.failed = True
        elif status == "SUCCESS":
            result.finished = True
            return result
    result.eof = True
    return result


@dataclass
class _ChildState:
    proc: subprocess.Popen
    viz_url: str | None = None
    finished: bool = False
    failed: bool = False
    outcome: str | None = None
    finished_at: str = ""
    done: threading.Event = field(default_factory=threading.Event)


def _emit_entry_started(slug: str, viz_url: str, token: str) -> None:
    """Report a child viz URL to the cross-repo parent as a structured line.

    The line is bound to the repo child's parent token; a plain single-repo
    fanout stays on the human "Live graph viz:" line.
    """
    if not token:
        return
    print(f"{ENTRY_STARTED_PREFIX}{token}:" + json.dumps(
        {"slug": slug, "viz_url": viz_url},
        separators=(",", ":"), ensure_ascii=True), flush=True)


def _pump(proc: subprocess.Popen, slug: str, out: TextIO,
          state: _ChildState, token: str,
          progress: "FanoutProgress | None" = None,
          progress_repo: str = "") -> None:
    parent_token = os.environ.get(PARENT_TOKEN_ENV, "")

    def on_viz_url(url: str) -> None:
        _emit_entry_started(slug, url, parent_token)
        if progress is not None:
            progress.entry_started(
                progress_repo, {"slug": slug, "viz_url": url})

    try:
        result = consume_stream(
            proc.stdout, slug, out, token, on_viz_url=on_viz_url)
        state.viz_url = result.viz_url
        state.finished = result.finished
        state.failed = result.failed
        if result.finished:
            returncode = None
        else:
            try:
                returncode = proc.wait(timeout=_CHILD_EOF_WAIT_SECONDS)
            except subprocess.TimeoutExpired:
                returncode = None
        state.outcome = classify_outcome(
            finished=result.finished, failed=result.failed,
            returncode=returncode)
    except (OSError, ValueError):
        state.outcome = ABORTED
    finally:
        state.finished_at = _utc_now()
        state.done.set()


def _live_states(states) -> list[_ChildState]:
    """Resolve the current child states, so a child spawned after the handler
    was installed is still included in the signal path."""
    if callable(states):
        return list(states())
    if isinstance(states, dict):
        return list(states.values())
    return list(states)


def _make_sigterm_handler(states):
    def handler(signum, frame):
        live = _live_states(states)
        for state in live:
            if state.proc.poll() is None:
                try:
                    state.proc.terminate()
                except OSError:
                    pass
        deadline = time.monotonic() + _SIGTERM_GRACE_SECONDS
        while (time.monotonic() < deadline
               and any(state.proc.poll() is None for state in live)):
            time.sleep(0.05)
        for state in live:
            if state.proc.poll() is None:
                try:
                    state.proc.kill()
                except OSError:
                    pass
        raise SystemExit(143)
    return handler


def _should_keep_alive(rows: Sequence[FanoutStatus], *, no_viz: bool,
                       interrupted: bool, has_children: bool,
                       has_page: bool = False) -> bool:
    """Keep the process alive for a live child graph or an active parent page.

    A page-active run must stay up even when every entry failed or was skipped
    before reporting a viz URL, so the operator can inspect the landing page.
    A nested repo orchestrator has no page of its own and keeps its document
    children alive for the outer parent through their viz URLs.
    """
    if no_viz or interrupted:
        return False
    if has_page:
        return True
    return bool(has_children and any(row.viz_url for row in rows))


def _terminate_children(states: dict[str, "_ChildState"]) -> None:
    """Stop and reap any child still alive, bounded by the SIGTERM grace.

    ``_execute`` owns child cleanup so an interrupt during spawn or any
    exception cannot leave a child graph server behind.
    """
    live = list(states.values())
    for state in live:
        if state.proc.poll() is None:
            try:
                state.proc.terminate()
            except OSError:
                pass
    deadline = time.monotonic() + _SIGTERM_GRACE_SECONDS
    while (time.monotonic() < deadline
           and any(state.proc.poll() is None for state in live)):
        time.sleep(0.05)
    for state in live:
        if state.proc.poll() is None:
            try:
                state.proc.kill()
            except OSError:
                pass


def _execute(plan: FanoutPlan, *, no_viz: bool, out: TextIO | None = None,
             err: TextIO | None = None,
             progress: "FanoutProgress | None" = None,
             fanout_id: str | None = None,
             landing_url: str | None = None,
             auto_open: bool | None = None,
             repo: str | None = None,
             repo_id: str | None = None) -> int:
    out = out or sys.stdout
    err = err or sys.stderr
    labels = {item.entry.slug: item.entry.label for item in plan.entries}
    emitted: dict[str, FanoutStatus] = {}
    created: list[FanoutPlanEntry] = []
    started_at: dict[str, str] = {}
    progress_repo = plan.repo_root.name

    def emit(row: FanoutStatus) -> None:
        emitted[row.slug] = row
        _emit_entry_protocol(row, plan.repo_root, labels)
        if progress is not None:
            progress.entry_final(progress_repo, {
                "slug": row.slug,
                "label": labels.get(row.slug, row.slug),
                "branch": row.branch,
                "viz_url": row.viz_url or "",
                "outcome": row.outcome,
                "started_at": row.started_at,
                "finished_at": row.finished_at,
            })

    if progress is not None:
        progress.repo_started(progress_repo)
    _emit_planned_protocol(plan)
    if progress is not None:
        for item in plan.entries:
            progress.entry_planned(progress_repo, {
                "slug": item.entry.slug,
                "label": item.entry.label,
                "branch": item.branch,
            })
    for item in plan.entries:
        slug = item.entry.slug
        started_at[slug] = _utc_now()
        error: str | None
        try:
            error = create_worktree(plan.repo_root, item.worktree,
                                    item.branch, plan.base_commit)
        except (OSError, FanoutUsageError) as exc:
            error = str(exc)
        if error is None and not item.pipeline.is_file():
            error = (f"pipeline file missing from the worktree: {item.pipeline}"
                     " (is it tracked in the base commit?)")
        if error is not None:
            print(f"fanout: {slug}: SKIPPED: {error}", file=err, flush=True)
            emit(FanoutStatus(
                slug, item.branch, item.worktree, None, SKIPPED,
                started_at[slug], started_at[slug]))
            continue
        print(f"fanout: {slug}: worktree {item.worktree} "
              f"(branch {item.branch})", file=out, flush=True)
        created.append(item)

    token = uuid.uuid4().hex
    states: dict[str, _ChildState] = {}
    previous = None
    if created:
        previous = signal.signal(signal.SIGTERM,
                                 _make_sigterm_handler(states))
    interrupted = False
    try:
        for item in created:
            slug = item.entry.slug
            try:
                proc = subprocess.Popen(
                    list(item.argv), cwd=str(item.worktree),
                    env=_child_env(
                        token, branch=item.branch, slug=slug,
                        fanout_id=fanout_id, landing_url=landing_url,
                        auto_open=auto_open, repo=repo, repo_id=repo_id),
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, encoding="utf-8", errors="replace", bufsize=1)
            except OSError as exc:
                print(f"fanout: {slug}: ABORTED: cannot spawn: {exc}",
                      file=err, flush=True)
                emit(FanoutStatus(
                    slug, item.branch, item.worktree, None, ABORTED,
                    started_at[slug], _utc_now()))
                continue
            state = _ChildState(proc=proc)
            states[slug] = state
            threading.Thread(
                target=_pump,
                args=(proc, slug, out, state, token, progress, progress_repo),
                daemon=True).start()

        def emit_finished() -> None:
            for item in created:
                slug = item.entry.slug
                if slug in emitted:
                    continue
                state = states[slug]
                if not state.done.is_set():
                    continue
                emit(FanoutStatus(
                    slug, item.branch, item.worktree, state.viz_url,
                    state.outcome if state.outcome else ABORTED,
                    started_at.get(slug, ""), state.finished_at))

        try:
            while not all(state.done.is_set() for state in states.values()):
                emit_finished()
                time.sleep(0.05)
            emit_finished()
        except KeyboardInterrupt:
            interrupted = True

        rows: list[FanoutStatus] = []
        for item in plan.entries:
            slug = item.entry.slug
            row = emitted.get(slug)
            if row is None:
                state = states.get(slug)
                row = FanoutStatus(
                    slug, item.branch, item.worktree,
                    state.viz_url if state else None,
                    (state.outcome if state and state.outcome else ABORTED),
                    started_at.get(slug, ""),
                    state.finished_at if state else _utc_now())
                emit(row)
            rows.append(row)

        exit_code = aggregate_exit_code(rows)
        if progress is not None:
            progress.repo_outcome(
                progress_repo, "SUCCESS" if exit_code == 0 else "FAILURE")
            progress.finish(exit_code, interrupted)
        _emit_repo_outcome(rows)
        print(render_table(rows, plan.repo_root), file=out, end="",
              flush=True)
        if _should_keep_alive(
                rows, no_viz=no_viz, interrupted=interrupted,
                has_children=bool(states),
                has_page=progress is not None):
            print("Fanout finished: press ctrl+c to exit", file=out,
                  flush=True)
            try:
                _wait_for_interrupt()
            except KeyboardInterrupt:
                pass
        return exit_code
    finally:
        _terminate_children(states)
        if previous is not None:
            signal.signal(signal.SIGTERM, previous)


def _emit_planned_protocol(plan: FanoutPlan) -> None:
    """Announce the planned entries before any worktree is created.

    The cross-repo parent uses these lines to fill its live landing page with
    a row and branch within the first seconds of a run. A plan emitted here
    carries no worktree: the row is intended, not yet materialized.
    """
    token = os.environ.get(PARENT_TOKEN_ENV)
    if not token:
        return
    for item in plan.entries:
        print(f"{PLANNED_PREFIX}{token}:" + json.dumps(
            {
                "slug": item.entry.slug,
                "label": item.entry.label,
                "branch": item.branch,
            },
            separators=(",", ":"), ensure_ascii=True), flush=True)


def _emit_entry_protocol(row: FanoutStatus, repo_root: Path,
                         labels: dict[str, str] | None = None) -> None:
    """Emit one entry's final machine line when a parent token is set."""
    token = os.environ.get(PARENT_TOKEN_ENV)
    if not token:
        return
    payload = {
        "slug": row.slug,
        "label": (labels or {}).get(row.slug, row.slug),
        "branch": row.branch,
        "worktree": _display_path(row.worktree, repo_root),
        "viz_url": row.viz_url or "",
        "outcome": row.outcome,
        "started_at": row.started_at,
        "finished_at": row.finished_at,
    }
    print(f"{ENTRY_PREFIX}{token}:" + json.dumps(
        payload, separators=(",", ":"), ensure_ascii=True), flush=True)


def _emit_repo_outcome(rows: Sequence[FanoutStatus]) -> None:
    """Emit the aggregate repo outcome once every entry row is out."""
    token = os.environ.get(PARENT_TOKEN_ENV)
    if not token:
        return
    status = "SUCCESS" if aggregate_exit_code(rows) == 0 else "FAILURE"
    print(f"{REPO_OUTCOME_PREFIX}{token}:{status}", flush=True)


def _emit_repo_protocol(rows: Sequence[FanoutStatus], repo_root: Path,
                        labels: dict[str, str] | None = None) -> None:
    """Emit every entry row and then the repo outcome.

    Entry rows carry the final per-entry state; the repo outcome is SUCCESS
    only when the existing aggregate exit code is 0. No parent token means a
    plain single-repo run and no new lines.
    """
    for row in rows:
        _emit_entry_protocol(row, repo_root, labels)
    _emit_repo_outcome(rows)


def _print_companion_preflight(cfg, pipeline: Path, workspace: Path) -> None:
    """Resolve declared companions for the top-level ``--dry-run``.

    The fanout dry run is the documented preflight, so it fails on the
    same companion path errors as a run instead of only rendering the
    worktree plan.
    """
    from .isolation import isolation_state_dir

    base = pipeline.resolve().parent
    run_state_dir = Path(cfg.state_dir).expanduser()
    if not run_state_dir.is_absolute():
        run_state_dir = base / run_state_dir
    companions = resolve_companions(
        cfg, base, workspace=workspace,
        state_dirs=[run_state_dir, isolation_state_dir(cfg)])
    if not companions:
        return
    print("Companions:")
    for companion in companions.companions:
        print(f"  - {companion.name}: {companion.host_path} -> "
              f"{companion.container_path} (ro)")


def run_fanout(argv: list[str]) -> int:
    """The unified run entry point. Usage errors exit 2."""
    try:
        return _run_fanout(list(argv))
    except FanoutUsageError as exc:
        print(f"fabriek: {exc}", file=sys.stderr)
        return 2
    except CompanionError as exc:
        print(f"fabriek: {exc}", file=sys.stderr)
        return 1


def _run_fanout(argv: list[str]) -> int:
    from .cli import _DEFAULT_PIPELINE, _load_env_file, _registry_for

    if argv and argv[0] in ("-h", "--help"):
        _fanout_parser().print_help()
        return 0
    explicit = Path(argv[0]) if argv and not argv[0].startswith("-") else None
    pipeline = explicit if explicit is not None else _DEFAULT_PIPELINE
    if not pipeline.is_file():
        if explicit is None:
            raise FanoutUsageError(f"no pipeline at {pipeline} and none given")
        raise FanoutUsageError(f"pipeline file not found: {pipeline}")

    registry, cfg = _registry_for(pipeline)
    runs_json = os.environ.get(RUNS_ENV)
    if runs_json:
        argv = [*argv, *translate_manifest_runs(registry, runs_json)]
    parser = build_fanout_parser(registry, argv)
    args = parser.parse_args(argv)
    if args.worktree_prefix is not None:
        validate_worktree_prefix(args.worktree_prefix)
    if explicit is None and args.pipeline is not None:
        raise FanoutUsageError(
            "PIPELINE must come before document-source options")
    args.pipeline = pipeline

    if args.env is not None:
        error = _load_env_file(Path(args.env))
        if error is not None:
            print(f"fabriek: {error}", file=sys.stderr)
            return 1

    entries = collect_fanout_entries(registry, args)
    if not entries:
        entries = resolve_default_entries(registry)
    validate_entries(entries)

    repo_root = resolve_repo_root(Path.cwd())
    if PARENT_TOKEN_ENV in os.environ:
        validate_entry_containment(entries, repo_root)
    if getattr(args, "cluster", False):
        return _submit_cluster(entries, pipeline=pipeline, repo_root=repo_root,
                               args=args)
    page_active = (not args.no_viz and not args.dry_run
                   and PARENT_TOKEN_ENV not in os.environ)
    worktree_root = args.worktree_root or repo_root.parent
    plan = plan_fanout(entries, pipeline=pipeline, repo_root=repo_root,
                       base_ref=args.base_ref, worktree_root=worktree_root,
                       shared_flags=_child_shared_flags(
                           args, page_active=page_active),
                       worktree_prefix=args.worktree_prefix)
    if args.dry_run:
        check_plan_conflicts(plan)
        print(render_plan(plan))
        _print_companion_preflight(cfg, pipeline, repo_root)
        return 0
    if not page_active:
        return _execute(plan, no_viz=args.no_viz)

    from .fanout_progress import (
        FanoutProgress,
        ProgressRepo,
        new_fanout_id,
        start_fanout_browser,
        start_history,
    )
    fanout_id = new_fanout_id()
    progress = FanoutProgress(
        fanout_id, [ProgressRepo(repo_root.name, repo_root)])
    parent_port = args.viz_port if args.viz_port is not None else 8321
    history = start_history(parent_port, fanout=progress)
    try:
        httpd, _thread = history
        port = httpd.server_address[1]
        fanout_url = f"http://127.0.0.1:{port}/fanout/{fanout_id}"
        print(f"Fanout: {fanout_url}")
        print(f"Analytics: http://127.0.0.1:{port}/history?fanout={fanout_id}")
        auto_open = len(plan.entries) == 1
        if not auto_open:
            start_fanout_browser(fanout_url)
        return _execute(
            plan, no_viz=args.no_viz, progress=progress,
            fanout_id=fanout_id, landing_url=fanout_url,
            auto_open=auto_open, repo=repo_root.name,
            repo_id=str(repo_root))
    finally:
        history[0].shutdown()


def _submit_cluster(entries, *, pipeline: Path, repo_root: Path,
                    args) -> int:
    """Cluster dispatch: submit N runs, create no local worktrees (FR-6.9)."""
    import os
    from fabriek.cluster.submit import (build_submissions, pipeline_overrides,
                                        repo_url_from, submit_all)
    from fabriek.cluster.workers import ApiClient

    tenant = getattr(args, "tenant", None) or os.environ.get("FABRIEK_TENANT_ID")
    owner = getattr(args, "owner", None) or os.environ.get("FABRIEK_OWNER_ID")
    author_name = args.git_author_name or os.environ.get(
        "FABRIEK_GIT_AUTHOR_NAME")
    author_email = args.git_author_email or os.environ.get(
        "FABRIEK_GIT_AUTHOR_EMAIL")
    git_token_ref = args.git_token_ref or os.environ.get(
        "FABRIEK_GIT_TOKEN_REF")
    github_token_ref = args.github_token_ref or os.environ.get(
        "FABRIEK_GITHUB_TOKEN_REF")
    teams_webhook_ref = args.teams_webhook_ref or os.environ.get(
        "FABRIEK_TEAMS_WEBHOOK_REF")

    def build_submissions_for_dispatch():
        try:
            repo_url = args.repo_url or repo_url_from(repo_root)
            git_sha = _resolve_commit(repo_root, args.base_ref)
            overrides = pipeline_overrides(pipeline, repo_root=repo_root,
                                           git_sha=git_sha)
            if getattr(args, "max_attempts", None) is not None:
                overrides["max_attempts"] = args.max_attempts
            return build_submissions(
                entries, pipeline=pipeline, repo_url=repo_url,
                git_ref=_resolve_branch(repo_root, args.base_ref),
                git_sha=git_sha,
                git_author_name=author_name, git_author_email=author_email,
                tenant_id=tenant, owner_id=owner,
                git_token_ref=git_token_ref, github_token_ref=github_token_ref,
                teams_webhook_ref=teams_webhook_ref,
                pipeline_overrides=overrides,
                repo_root=repo_root)
        except ValueError as exc:
            raise FanoutUsageError(str(exc)) from exc

    # A cluster dry run builds the exact submissions a real dispatch would and
    # prints them; it must never POST, so the API requirements live below it.
    if getattr(args, "dry_run", False):
        for submission in build_submissions_for_dispatch():
            payload = submission.payload
            overrides = payload.get("overrides") or {}
            print(
                f"{submission.slug}: pipeline={pipeline} "
                f"repo_url={payload.get('repo_url')} "
                f"git_ref={payload.get('git_ref')} "
                f"git_sha={overrides.get('git_sha')} "
                f"tenant={payload.get('tenant_id')} "
                f"owner={payload.get('owner_id')}")
        return 0

    api_url = args.api_url or os.environ.get("FABRIEK_API_URL")
    api_token = (getattr(args, "api_token", None)
                 or os.environ.get("FABRIEK_API_TOKEN"))
    if not api_url:
        raise FanoutUsageError("cluster mode requires --api-url (or "
                               "FABRIEK_API_URL)")
    if not api_token:
        raise FanoutUsageError("cluster mode requires --api-token (or "
                               "FABRIEK_API_TOKEN)")
    submissions = build_submissions_for_dispatch()
    runs = submit_all(ApiClient(api_url, token=api_token), submissions)
    for submission, run in zip(submissions, runs):
        print(f"{submission.slug}: submitted {run['run_id']}")
    return 0


def _fanout_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fabriek",
        description="Launch one run per document source in its own worktree.")
    parser.add_argument("pipeline", type=Path, nargs="?", default=None,
                        help="path to the pipeline YAML (defaults to "
                             "fabriek/pipeline.yaml); it must come "
                             "before the document-source flags")
    parser.add_argument("--base-ref", default="HEAD",
                        help="git ref every worktree branches from "
                             "(default: HEAD)")
    parser.add_argument("--worktree-root", type=Path, default=None,
                        help="parent directory for the per-entry worktrees "
                             "(each named fanout-<slug>; default: the repo "
                             "root's parent directory)")
    parser.add_argument("--worktree-prefix", default=None,
                        help="namespace each worktree as "
                             "fanout-<prefix>@<slug> (cross-repo fanout)")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the computed plan without touching git or "
                             "spawning any child")
    parser.add_argument("--max-attempts", type=int, default=None,
                        help="forwarded to every child run")
    parser.add_argument("--no-viz", action="store_true",
                        help="start no landing page; forwarded to every "
                             "child run so children exit on their own")
    parser.add_argument("--viz-port", type=int, default=None,
                        help="preferred landing-page port (0 picks any free "
                             "port); page-active children get an ephemeral "
                             "port of their own")
    parser.add_argument("--env", metavar="FILE", default=None,
                        help="host env file forwarded to every child run")
    parser.add_argument("--cluster", action="store_true",
                        help="submit one run per entry to the cluster "
                             "submission API instead of creating worktrees")
    parser.add_argument("--api-token", default=None,
                        help="bearer token for submitted runs (cluster mode; "
                             "default: FABRIEK_API_TOKEN)")
    parser.add_argument("--api-url", default=None,
                        help="submission API base URL (cluster mode)")
    parser.add_argument("--repo-url", default=None,
                        help="consumer repo URL for submitted runs (default: "
                             "git remote.origin.url)")
    parser.add_argument("--tenant", default=None,
                        help="tenant id for submitted runs (cluster mode)")
    parser.add_argument("--owner", default=None,
                        help="owner id for submitted runs (cluster mode)")
    parser.add_argument("--git-author-name", default=None,
                        help="commit author name (cluster mode; default "
                             "FABRIEK_GIT_AUTHOR_NAME)")
    parser.add_argument("--git-author-email", default=None,
                        help="commit author email (cluster mode; default "
                             "FABRIEK_GIT_AUTHOR_EMAIL)")
    parser.add_argument("--git-token-ref", default=None,
                        help="secret ref holding the git HTTPS token "
                             "(cluster mode)")
    parser.add_argument("--github-token-ref", default=None,
                        help="secret ref holding the GitHub API token "
                             "(cluster mode)")
    parser.add_argument("--teams-webhook-ref", default=None,
                        help="secret ref holding the Teams webhook "
                             "(cluster mode)")
    return parser


def _shared_flags(args: argparse.Namespace) -> tuple[str, ...]:
    flags: list[str] = []
    if getattr(args, "max_attempts", None) is not None:
        flags.extend(["--max-attempts", str(args.max_attempts)])
    if getattr(args, "env", None) is not None:
        flags.extend(["--env", str(Path(args.env).expanduser().resolve())])
    if getattr(args, "no_viz", False):
        flags.append("--no-viz")
    if getattr(args, "viz_port", None) is not None:
        flags.extend(["--viz-port", str(args.viz_port)])
    return tuple(flags)


def _child_shared_flags(args: argparse.Namespace, *,
                        page_active: bool) -> tuple[str, ...]:
    """The flags forwarded to every entry child.

    A page-active parent hands each child ``--viz-port 0`` so the child graph
    server takes an ephemeral port instead of colliding with the parent's
    landing page or falling back through the listener sweep.
    """
    flags = list(_shared_flags(args))
    if not page_active:
        return tuple(flags)
    stripped: list[str] = []
    index = 0
    while index < len(flags):
        if flags[index] == "--viz-port":
            index += 2
            continue
        stripped.append(flags[index])
        index += 1
    stripped.extend(["--viz-port", "0"])
    return tuple(stripped)


def _refuse_non_capable(registry: Registry, loader: DocumentLoader,
                        argv: Sequence[str]) -> None:
    options = [option for option, owner in registry.cli_option_owners.items()
               if owner == loader.name]
    found = next(
        (option for token in argv for option in options
         if token == option or token.startswith(option + "=")), None)
    if found is not None:
        raise FanoutUsageError(
            f"document loader {loader.name!r} does not support fanout "
            f"(option {found})")


def _resolve_branch(repo_root: Path, base_ref: str) -> str:
    """The PR base branch: ``HEAD`` resolves to the checked-out branch.

    ``HEAD`` is never a valid PR base, so it is resolved at submission time;
    a detached checkout has no branch and fails loudly rather than sending
    ``HEAD`` to the worker.
    """
    if base_ref != "HEAD":
        return base_ref
    result = _git("rev-parse", "--abbrev-ref", "HEAD", cwd=repo_root)
    branch = result.stdout.strip()
    if result.returncode != 0 or not branch or branch == "HEAD":
        raise FanoutUsageError(
            f"cannot resolve HEAD to a branch in {repo_root}; pass --base-ref "
            "explicitly for a detached checkout")
    return branch


def _resolve_commit(repo_root: Path, base_ref: str) -> str:
    result = _git("rev-parse", "--verify", f"{base_ref}^{{commit}}",
                  cwd=repo_root)
    commit = result.stdout.strip()
    if result.returncode != 0 or not commit:
        detail = result.stderr.strip() or result.stdout.strip()
        raise FanoutUsageError(
            f"cannot resolve base ref {base_ref!r} in {repo_root}: "
            f"{detail or 'git rev-parse failed'}")
    return commit


def _git(*args: str, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(cwd), *args],
                          capture_output=True, text=True)


def _display_path(path: Path, root: Path) -> str:
    try:
        return os.path.relpath(Path(path), Path(root))
    except ValueError:
        return str(path)


def _wait_for_interrupt() -> None:
    idle = threading.Event()
    while not idle.wait(1.0):
        pass

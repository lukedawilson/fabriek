"""Cross-repo fanout: one manifest, one nested single-repo orchestrator per
locally checked-out sibling repo, one flat presentation.

The parent never imports repo extension code. It validates the manifest,
spawns a stock ``python -m fabriek`` in each repo's working directory, forwards
the declared run items as JSON, and consumes only the token-bound
repo-to-parent machine lines (``FABRIEK_FANOUT_ENTRY:<token>:``,
``FABRIEK_FANOUT_PLANNED:<token>:``,
``FABRIEK_FANOUT_ENTRY_STARTED:<token>:``, and
``FABRIEK_FANOUT_REPO_OUTCOME:<token>:``). A repo
that fails before reporting entries gets one synthetic ``(orchestrator)`` row;
the parent never invents document entries.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TextIO

import yaml
from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from fabriek.core.execution.companions import CompanionError, expand_env
from .fanout import (
    ABORTED,
    ENTRY_PREFIX,
    ENTRY_STARTED_PREFIX,
    FANOUT_AUTO_OPEN_ENV,
    FANOUT_BRANCH_ENV,
    FANOUT_ID_ENV,
    FANOUT_LANDING_ENV,
    FANOUT_REPO_ENV,
    FANOUT_REPO_ID_ENV,
    FANOUT_SLUG_ENV,
    FAILED,
    PARENT_TOKEN_ENV,
    PASSED,
    parse_step_line,
    PLANNED_PREFIX,
    REPO_OUTCOME_PREFIX,
    RUNS_ENV,
    SKIPPED,
    TOKEN_ENV,
    default_slug,
)
from .fanout_progress import (
    RUNNING,
    STARTING,
    FanoutProgress,
    ProgressRepo,
    _format_age,
    _utc_now,
    new_fanout_id,
    open_fanout_page,
    start_fanout_browser,
    start_history,
)
from fabriek.core.fanout import (
    Fanout,
    FanoutEntry,
)

RESERVED_CHILD_ENV = frozenset({
    TOKEN_ENV, PARENT_TOKEN_ENV, RUNS_ENV, FANOUT_ID_ENV, FANOUT_LANDING_ENV,
    FANOUT_AUTO_OPEN_ENV, FANOUT_REPO_ENV, FANOUT_REPO_ID_ENV,
    FANOUT_BRANCH_ENV, FANOUT_SLUG_ENV,
})

SIGTERM_GRACE_SECONDS = 10.0
# The parent outwaits its repo orchestrator: the orchestrator starts later and
# needs its own 10 second budget to reap entry children before the parent acts.
PARENT_SIGTERM_GRACE_SECONDS = 30.0



class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate keys in every mapping, recursively.

    ``yaml.safe_load`` silently keeps the last value for a duplicate key, so
    a manifest that repeats a repo name would drop the earlier repo before
    validation ever sees it.
    """

    def construct_mapping(self, node, deep=False):
        if not isinstance(node, yaml.MappingNode):
            raise yaml.constructor.ConstructorError(
                None, None, "expected a mapping node", node.start_mark)
        self.flatten_mapping(node)
        mapping = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            try:
                hash(key)
            except TypeError:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping", node.start_mark,
                    "found unhashable key", key_node.start_mark)
            if key in mapping:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping", node.start_mark,
                    f"found duplicate key {key!r}", key_node.start_mark)
            mapping[key] = self.construct_object(value_node, deep=deep)
        return mapping


class RepoFanoutUsageError(Exception):
    """A loud manifest or invocation usage error.

    Carries the CLI exit code: 2 for a bad invocation or manifest, 1 for an
    unreadable env file (preserving the pre-existing run path exit code).
    """

    def __init__(self, message: str = "", *, exit_code: int = 2) -> None:
        super().__init__(message)
        self.exit_code = exit_code


class _RepoSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    pipeline: str = "fabriek/pipeline.yaml"
    runs: list[dict[str, str]] | None = None

    @field_validator("runs")
    @classmethod
    def _validate_runs(cls, value):
        if value is None:
            return value
        if not value:
            raise ValueError(
                "'runs' must not be empty; omit it to use the repo's default "
                "source")
        for item in value:
            if len(item) != 1:
                raise ValueError(
                    "each 'runs' item must be a one-key mapping of loader flag "
                    "to scalar string")
        return value


class _Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repos: dict[str, _RepoSpec]

    @model_validator(mode="after")
    def _validate_repos(self):
        if not self.repos:
            raise ValueError("manifest must declare at least one repo")
        return self


@dataclass(frozen=True)
class ResolvedRepo:
    name: str
    prefix: str
    path: Path
    pipeline: str
    runs: tuple[dict[str, str], ...] | None = None


@dataclass(frozen=True)
class RepoEntry:
    repo: str
    slug: str
    label: str
    branch: str
    worktree: str
    viz_url: str
    outcome: str
    started_at: str
    finished_at: str


@dataclass
class RepoRun:
    repo: ResolvedRepo
    token: str
    entries: list[RepoEntry] = field(default_factory=list)
    outcome: str | None = None
    returncode: int | None = None
    started_at: str = ""
    finished_at: str = ""

def _git(*args: str, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(cwd), *args],
                          capture_output=True, text=True)


def _resolve_repo_path(manifest_path: Path, name: str, raw: str,
                       environ) -> Path:
    try:
        expanded = expand_env(f"repo {name!r}", raw, environ)
    except CompanionError as exc:
        raise RepoFanoutUsageError(str(exc))
    candidate = Path(expanded).expanduser()
    if not candidate.is_absolute():
        candidate = manifest_path.parent / candidate
    candidate = candidate.resolve()
    if not candidate.exists():
        raise RepoFanoutUsageError(
            f"repo {name!r}: path {candidate} does not exist")
    if not candidate.is_dir():
        raise RepoFanoutUsageError(
            f"repo {name!r}: path {candidate} is not a directory")
    top = _git("rev-parse", "--show-toplevel", cwd=candidate)
    if top.returncode != 0 or Path(top.stdout.strip()).resolve() != candidate:
        raise RepoFanoutUsageError(
            f"repo {name!r}: {candidate} is not a git worktree root")
    return candidate


def load_manifest(path: Path | str,
                  environ=None) -> list[ResolvedRepo]:
    """Parse and validate the manifest; every error is a usage error raised
    before any child starts."""
    env = os.environ if environ is None else environ
    manifest_path = Path(path).expanduser()
    if not manifest_path.is_file():
        raise RepoFanoutUsageError(f"manifest file not found: {manifest_path}")
    manifest_path = manifest_path.resolve()
    try:
        raw = yaml.load(manifest_path.read_text(encoding="utf-8"),
                        Loader=_UniqueKeyLoader)
    except yaml.YAMLError as exc:
        raise RepoFanoutUsageError(f"invalid manifest YAML: {exc}")
    if not isinstance(raw, dict):
        raise RepoFanoutUsageError("manifest must be a mapping with 'repos'")
    try:
        manifest = _Manifest.model_validate(raw)
    except Exception as exc:  # pydantic ValidationError
        raise RepoFanoutUsageError(f"invalid manifest: {exc}")

    resolved: list[ResolvedRepo] = []
    seen_paths: dict[Path, str] = {}
    seen_prefixes: dict[str, str] = {}
    for name, spec in manifest.repos.items():
        try:
            prefix = default_slug(name)
        except ValueError as exc:
            raise RepoFanoutUsageError(f"repo key {name!r}: {exc}")
        if prefix in seen_prefixes:
            raise RepoFanoutUsageError(
                f"repo keys {seen_prefixes[prefix]!r} and {name!r} both "
                f"normalize to worktree prefix {prefix!r}")
        seen_prefixes[prefix] = name
        repo_path = _resolve_repo_path(manifest_path, name, spec.path, env)
        if repo_path in seen_paths:
            raise RepoFanoutUsageError(
                f"repo keys {seen_paths[repo_path]!r} and {name!r} both "
                f"resolve to {repo_path}")
        seen_paths[repo_path] = name
        pipeline = Path(spec.pipeline)
        if pipeline.is_absolute():
            raise RepoFanoutUsageError(
                f"repo {name!r}: pipeline {spec.pipeline!r} must be "
                "repo-relative")
        try:
            (repo_path / pipeline).resolve().relative_to(repo_path)
        except ValueError:
            raise RepoFanoutUsageError(
                f"repo {name!r}: pipeline {spec.pipeline!r} escapes the repo")
        runs = tuple(spec.runs) if spec.runs is not None else None
        resolved.append(ResolvedRepo(
            name=name, prefix=prefix, path=repo_path,
            pipeline=pipeline.as_posix(), runs=runs))
    return resolved


def build_child_argv(repo: ResolvedRepo, *, base_ref: str,
                     worktree_root: Path | None,
                     shared_flags: tuple[str, ...]) -> list[str]:
    argv = [sys.executable, "-P", "-m", "fabriek", repo.pipeline,
            "--base-ref", base_ref, "--worktree-prefix", repo.prefix]
    if worktree_root is not None:
        argv.extend(["--worktree-root", str(worktree_root)])
    argv.extend(shared_flags)
    return argv


def build_child_env(repo: ResolvedRepo, *, fanout_id: str,
                    token: str,
                    landing_url: str | None = None,
                    auto_open: bool = False,
                    extra_env: Mapping[str, str] | None = None,
                    ) -> dict[str, str]:
    reserved = RESERVED_CHILD_ENV.intersection(extra_env or ())
    if reserved:
        names = ", ".join(sorted(reserved))
        raise RepoFanoutUsageError(
            f"extra_env may not set reserved fanout protocol variables: {names}")
    env = {**os.environ}
    if extra_env:
        env.update(extra_env)
    env.pop(TOKEN_ENV, None)
    env[PARENT_TOKEN_ENV] = token
    env[FANOUT_ID_ENV] = fanout_id
    env[FANOUT_REPO_ENV] = repo.name
    env[FANOUT_REPO_ID_ENV] = str(repo.path)
    if landing_url is None:
        env.pop(FANOUT_LANDING_ENV, None)
    else:
        env[FANOUT_LANDING_ENV] = landing_url
    if auto_open:
        env[FANOUT_AUTO_OPEN_ENV] = "1"
    else:
        env.pop(FANOUT_AUTO_OPEN_ENV, None)
    if repo.runs is None:
        env.pop(RUNS_ENV, None)
    else:
        env[RUNS_ENV] = json.dumps(list(repo.runs), separators=(",", ":"),
                                   ensure_ascii=True)
    return env


def _parse_entry_line(line: str, token: str) -> dict | None:
    prefix = f"{ENTRY_PREFIX}{token}:"
    if not token or not line.startswith(prefix):
        return None
    try:
        payload = json.loads(line[len(prefix):])
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def _parse_planned_line(line: str, token: str) -> dict | None:
    prefix = f"{PLANNED_PREFIX}{token}:"
    if not token or not line.startswith(prefix):
        return None
    try:
        payload = json.loads(line[len(prefix):])
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def _parse_entry_started_line(line: str, token: str) -> dict | None:
    prefix = f"{ENTRY_STARTED_PREFIX}{token}:"
    if not token or not line.startswith(prefix):
        return None
    try:
        payload = json.loads(line[len(prefix):])
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def _parse_repo_outcome(line: str, token: str) -> str | None:
    prefix = f"{REPO_OUTCOME_PREFIX}{token}:"
    if line.startswith(prefix):
        status = line[len(prefix):].strip()
        if status in ("SUCCESS", "FAILURE"):
            return status
    return None


def _pump_repo(proc: subprocess.Popen, run: RepoRun, out: TextIO,
               progress: FanoutProgress | None = None) -> None:
    try:
        for raw in proc.stdout:
            line = raw.rstrip("\n")
            print(f"[{run.repo.name}] {line}", file=out, flush=True)
            planned = _parse_planned_line(line, run.token)
            if planned is not None:
                if progress is not None:
                    progress.entry_planned(run.repo.name, planned)
                continue
            started = _parse_entry_started_line(line, run.token)
            if started is not None:
                if progress is not None and not progress.entry_started(
                        run.repo.name, started):
                    slug = started.get("slug", "")
                    print(f"[{run.repo.name}] protocol: entry-started for "
                          f"unknown entry {slug!r} ignored", file=out,
                          flush=True)
                continue
            step = parse_step_line(line, run.token)
            if step is not None:
                if progress is not None:
                    progress.entry_step(run.repo.name, step)
                continue
            entry = _parse_entry_line(line, run.token)
            if entry is not None:
                run.entries.append(RepoEntry(
                    repo=run.repo.name,
                    slug=str(entry.get("slug", "")),
                    label=str(entry.get("label", "")),
                    branch=str(entry.get("branch", "")),
                    worktree=str(entry.get("worktree", "")),
                    viz_url=str(entry.get("viz_url", "")),
                    outcome=str(entry.get("outcome", ABORTED)),
                    started_at=str(entry.get("started_at", "")),
                    finished_at=str(entry.get("finished_at", "")),
                ))
                if progress is not None:
                    progress.entry_final(run.repo.name, entry)
                continue
            status = _parse_repo_outcome(line, run.token)
            if status is not None:
                run.outcome = status
                if progress is not None:
                    progress.repo_outcome(run.repo.name, status)
                # The repo child keeps serving its run viz servers after its
                # outcome; the final machine line is the completion signal,
                # so the parent must not wait for EOF.
                break
        run.returncode = proc.poll()
    except (OSError, ValueError):
        run.returncode = -1
    finally:
        run.finished_at = _utc_now()


def _terminate(procs: list[subprocess.Popen], *,
               grace: float = SIGTERM_GRACE_SECONDS) -> None:
    for proc in procs:
        if proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass
    deadline = time.monotonic() + grace
    while (time.monotonic() < deadline
           and any(proc.poll() is None for proc in procs)):
        time.sleep(0.05)
    for proc in procs:
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
        wait = getattr(proc, "wait", None)
        if wait is not None:
            try:
                wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                pass


class LocalFanoutLauncher:
    """The local parent/child process farm for one cross-repo fanout.

    ``run`` starts every repo child and returns the flat rows; ``cancel``
    stops any child still owed a shutdown. The shared ``Fanout`` aggregate
    records entry state and the final outcome; this class decides neither.
    """

    def __init__(self) -> None:
        self.procs: list[subprocess.Popen] = []

    def run(self, repos, *, base_ref: str, worktree_root: Path | None,
            shared_flags: tuple[str, ...], fanout_id: str, progress=None,
            landing_url: str | None = None, auto_open: bool = False,
            out=None, install_signal: bool = True, cancel_event=None,
            extra_env: Mapping[str, str] | None = None):
        rows, exit_code, _children, interrupted = execute_repos(
            repos, base_ref=base_ref, worktree_root=worktree_root,
            shared_flags=shared_flags, fanout_id=fanout_id,
            out=out, progress=progress, landing_url=landing_url,
            auto_open=auto_open, install_signal=install_signal,
            procs_out=self.procs, cancel_event=cancel_event,
            extra_env=extra_env)
        return rows, exit_code, interrupted

    def cancel(self, reason: str) -> None:
        _terminate(self.procs, grace=PARENT_SIGTERM_GRACE_SECONDS)


def _make_sigterm_handler(procs: list[subprocess.Popen], *,
                          grace: float = SIGTERM_GRACE_SECONDS):
    """Terminate and reap every repo child, then exit like a SIGTERM."""
    def handler(signum, frame):
        _terminate(procs, grace=grace)
        raise SystemExit(143)
    return handler


def execute_repos(repos: list[ResolvedRepo], *, base_ref: str,
                  worktree_root: Path | None,
                  shared_flags: tuple[str, ...], fanout_id: str,
                  out: TextIO | None = None,
                  progress: FanoutProgress | None = None,
                  landing_url: str | None = None,
                  auto_open: bool = False,
                  install_signal: bool = True,
                  procs_out: list[subprocess.Popen] | None = None,
                  cancel_event: threading.Event | None = None,
                  extra_env: Mapping[str, str] | None = None,
                  ) -> tuple[list[RepoRun], int, list[subprocess.Popen], bool]:
    """Spawn every repo child concurrently and consume its machine lines.

    ``install_signal=True`` (the default for direct callers) installs a
    SIGTERM handler and therefore requires the main thread. ``False`` never
    touches signal handlers, so a worker thread may call this. ``procs_out``
    lets a caller share its process list so cancellation sees each child the
    moment it is spawned; ``cancel_event`` stops new spawns and terminates
    in-flight children.
    """
    out = out or sys.stdout
    runs = [RepoRun(repo=repo, token=uuid.uuid4().hex) for repo in repos]
    procs: list[subprocess.Popen] = procs_out if procs_out is not None else []
    threads: list[threading.Thread] = []

    if install_signal and threading.current_thread() is not threading.main_thread():
        raise RuntimeError(
            "execute_repos(install_signal=True) must run on the main thread; "
            "pass install_signal=False from a worker")

    if cancel_event is not None and cancel_event.is_set():
        for run in runs:
            run.outcome = "FAILURE"
            run.finished_at = _utc_now()
            if progress is not None:
                progress.repo_outcome(run.repo.name, "FAILURE")
        return runs, 1, procs, True

    previous = None
    if install_signal:
        previous = signal.signal(
            signal.SIGTERM,
            _make_sigterm_handler(procs, grace=PARENT_SIGTERM_GRACE_SECONDS))
    try:
        for run in runs:
            if cancel_event is not None and cancel_event.is_set():
                break
            argv = build_child_argv(run.repo, base_ref=base_ref,
                                    worktree_root=worktree_root,
                                    shared_flags=shared_flags)
            env = build_child_env(run.repo, fanout_id=fanout_id,
                                  token=run.token,
                                  landing_url=landing_url,
                                  auto_open=auto_open,
                                  extra_env=extra_env)
            run.started_at = _utc_now()
            try:
                proc = subprocess.Popen(
                    argv, cwd=str(run.repo.path), env=env,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                    encoding="utf-8", errors="replace", bufsize=1)
            except OSError as exc:
                print(f"[{run.repo.name}] cannot spawn: {exc}", file=out,
                      flush=True)
                run.outcome = "FAILURE"
                run.finished_at = _utc_now()
                if progress is not None:
                    progress.repo_outcome(run.repo.name, "FAILURE")
                continue
            procs.append(proc)
            if progress is not None:
                progress.repo_started(run.repo.name)
            if cancel_event is not None and cancel_event.is_set():
                _terminate([proc], grace=PARENT_SIGTERM_GRACE_SECONDS)
                break
            thread = threading.Thread(
                target=_pump_repo, args=(proc, run, out, progress),
                daemon=True)
            threads.append(thread)
            thread.start()

        interrupted = False
        try:
            while any(thread.is_alive() for thread in threads):
                if cancel_event is not None and cancel_event.is_set():
                    interrupted = True
                    _terminate(procs, grace=PARENT_SIGTERM_GRACE_SECONDS)
                    for thread in threads:
                        thread.join(timeout=PARENT_SIGTERM_GRACE_SECONDS)
                    break
                time.sleep(0.05)
        except KeyboardInterrupt:
            interrupted = True
            _terminate(procs, grace=PARENT_SIGTERM_GRACE_SECONDS)
            for thread in threads:
                thread.join(timeout=PARENT_SIGTERM_GRACE_SECONDS)

        if cancel_event is not None and cancel_event.is_set():
            interrupted = True
            _terminate(procs, grace=PARENT_SIGTERM_GRACE_SECONDS)
            for thread in threads:
                thread.join(timeout=PARENT_SIGTERM_GRACE_SECONDS)

        rows: list[RepoRun] = []
        for run in runs:
            if run.outcome is None:
                run.outcome = "FAILURE"
                if progress is not None:
                    progress.repo_outcome(run.repo.name, "FAILURE")
            rows.append(run)
        exit_code = _aggregate_repo_exit(rows)
        if interrupted:
            exit_code = 1
        return rows, exit_code, procs, interrupted
    except BaseException:
        _terminate(procs, grace=PARENT_SIGTERM_GRACE_SECONDS)
        raise
    finally:
        if install_signal:
            signal.signal(signal.SIGTERM, previous)


def _aggregate_repo_exit(runs: list[RepoRun]) -> int:
    ok = True
    for run in runs:
        if run.outcome != "SUCCESS" or not run.entries:
            ok = False
        if any(entry.outcome != PASSED for entry in run.entries):
            ok = False
    return 0 if ok else 1


def flat_rows(runs: list[RepoRun]) -> list[dict[str, str]]:
    """Flatten repo entries in manifest order then repo entry order. A repo
    that failed before reporting any entry gets one synthetic row."""
    rows: list[dict[str, str]] = []
    for run in runs:
        if run.entries:
            for entry in run.entries:
                rows.append({
                    "repo": run.repo.name,
                    "source": entry.slug,
                    "branch": entry.branch,
                    "state": entry.outcome,
                    "age": _format_age(entry.started_at, entry.finished_at),
                    "viz": entry.viz_url or "-",
                })
            continue
        if run.outcome != "SUCCESS":
            rows.append({
                "repo": run.repo.name,
                "source": "(orchestrator)",
                "branch": "",
                "state": FAILED,
                "age": _format_age(run.started_at, run.finished_at),
                "viz": "-",
            })
    return rows


def render_table(rows: list[dict[str, str]]) -> str:
    headers = ["Repo", "Source", "Branch", "State", "Age", "Viz"]
    keys = ["repo", "source", "branch", "state", "age", "viz"]
    widths = [len(header) for header in headers]
    for row in rows:
        for index, key in enumerate(keys):
            widths[index] = max(widths[index], len(row[key]))
    header = "  ".join(value.ljust(width)
                       for value, width in zip(headers, widths))
    rule = "  ".join("-" * width for width in widths)
    body = ["  ".join(row[key].ljust(width)
                      for key, width in zip(keys, widths)) for row in rows]
    return "\n".join([header, rule, *body]) + "\n"


def render_summary(runs: list[RepoRun], exit_code: int) -> str:
    rows = flat_rows(runs)
    repos = len(runs)
    passed = sum(1 for row in rows if row["state"] == PASSED)
    failed = len(rows) - passed
    parts = [f"{len(rows)} run" + ("" if len(rows) == 1 else "s"),
             f"across {repos} repo" + ("" if repos == 1 else "s") + ":"]
    parts.append(f"{passed} passed")
    parts.append(f"{failed} failed")
    return " ".join(parts) + f". Exit {exit_code}."


def _dry_run(repos: list[ResolvedRepo], *, base_ref: str,
             worktree_root: Path | None, shared_flags: tuple[str, ...],
             out: TextIO, err: TextIO) -> int:
    worst = 0
    for repo in repos:
        argv = build_child_argv(repo, base_ref=base_ref,
                                worktree_root=worktree_root,
                                shared_flags=(*shared_flags, "--dry-run"))
        env = {**os.environ}
        env.pop(TOKEN_ENV, None)
        env[PARENT_TOKEN_ENV] = uuid.uuid4().hex
        if repo.runs is not None:
            env[RUNS_ENV] = json.dumps(list(repo.runs), separators=(",", ":"),
                                       ensure_ascii=True)
        else:
            env.pop(RUNS_ENV, None)
        proc = subprocess.run(argv, cwd=str(repo.path), env=env,
                              capture_output=True, text=True)
        for line in (proc.stdout + proc.stderr).splitlines():
            print(f"[{repo.name}] {line}", file=out, flush=True)
        if proc.returncode == 2:
            worst = 2
        elif proc.returncode != 0 and worst == 0:
            worst = 1
    return worst


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fabriek fanout",
        description="Fan out across locally checked-out sibling repos using "
                    "an explicit manifest.")
    parser.add_argument("manifest", type=Path,
                        help="path to the fanout manifest YAML")
    parser.add_argument("--base-ref", default="HEAD",
                        help="git ref every repo's worktrees branch from "
                             "(default: HEAD)")
    parser.add_argument("--worktree-root", type=Path, default=None,
                        help="parent directory for every repo's worktrees "
                             "(default: each repo's own parent)")
    parser.add_argument("--dry-run", action="store_true",
                        help="validate each repo sequentially without creating "
                             "worktrees or starting a history server")
    parser.add_argument("--max-attempts", type=int, default=None,
                        help="forwarded to every repo child")
    parser.add_argument("--no-viz", action="store_true",
                        help="forwarded to every child and start no parent "
                             "history server")
    parser.add_argument("--viz-port", type=int, default=8321,
                        help="preferred parent landing-page port (0 picks "
                             "any free port); page-active children get an "
                             "ephemeral port of their own")
    parser.add_argument("--env", metavar="FILE", default=None,
                        help="host env file forwarded to every repo child")
    parser.add_argument("--backend", metavar="NAME", default=None,
                        help="select one registered backend for the whole "
                             "fanout invocation")
    return parser


def _shared_flags(args: argparse.Namespace) -> tuple[str, ...]:
    from .fanout import _shared_flags as fanout_shared_flags
    return fanout_shared_flags(args)


def _child_flags(flags: list[str], *, page_active: bool,
                 backend: str | None = None) -> tuple[str, ...]:
    """Transform shared child flags for a page-active parent.

    A page-active parent hands each child ``--viz-port 0`` so the child graph
    server takes an ephemeral port instead of colliding with the parent's
    history server or falling back through the listener sweep.
    """
    flags = list(flags)
    if backend and backend != "docker" and "--backend" not in flags:
        flags.extend(["--backend", backend])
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


def _child_shared_flags(args: argparse.Namespace, *,
                        page_active: bool,
                        backend: str | None = None) -> tuple[str, ...]:
    """The flags forwarded to every repo child, built from parsed CLI args."""
    return _child_flags(list(_shared_flags(args)),
                        page_active=page_active, backend=backend)


def _shared_flags_for_options(options, backend: str) -> tuple[str, ...]:
    """Build the child flags from API options through the CLI flag builder.

    Reusing ``fanout._shared_flags`` keeps the five forwarded flags in one
    place so the API and CLI paths cannot drift. ``no_viz`` mirrors
    ``start_page`` so a caller that disabled the phase page also disables the
    child graph servers.
    """
    from .fanout import _shared_flags as fanout_shared_flags
    env_file = None
    if (getattr(options, "env", None) is None
            and getattr(options, "env_file", None) is not None):
        env_file = str(options.env_file)
    namespace = argparse.Namespace(
        max_attempts=getattr(options, "max_attempts", None),
        env=env_file,
        no_viz=not getattr(options, "start_page", True),
        viz_port=getattr(options, "viz_port", None),
        backend=backend,
    )
    return fanout_shared_flags(namespace)


def _pipeline_default_backend(path: Path) -> str:
    """Read only the pipeline's backend default.

    The child process validates the full pipeline. The parent only needs the
    declared backend before it records the fanout aggregate, so a partial
    fixture pipeline must not fail here for unrelated missing fields.
    """
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("pipeline config must be a mapping")
    name = data.get("backend")
    if name is None:
        return "docker"
    if not isinstance(name, str) or not name:
        raise ValueError("pipeline backend must be a non-empty string")
    return name


def _resolve_repo_backend(repos: list[ResolvedRepo],
                           cli_backend: str | None) -> str:
    """One backend for the whole invocation, from the CLI or every pipeline.

    A child inherits its own pipeline's ``backend`` default when the parent
    forwards no flag, so the parent must resolve the same default before it
    records the fanout aggregate. Mixed defaults are rejected instead of
    silently producing a fanout that spans backends.
    """
    if cli_backend:
        return cli_backend
    selected: dict[str, list[str]] = {}
    for repo in repos:
        try:
            name = _pipeline_default_backend(repo.path / repo.pipeline)
        except (OSError, yaml.YAMLError, ValueError) as exc:
            raise RepoFanoutUsageError(
                f"repo {repo.name!r}: cannot load pipeline "
                f"{repo.pipeline!r}: {exc}") from exc
        selected.setdefault(name, []).append(repo.name)
    if len(selected) > 1:
        detail = "; ".join(
            f"{name}: {', '.join(names)}"
            for name, names in sorted(selected.items()))
        raise RepoFanoutUsageError(
            "repos select different backends (" + detail + "); pass "
            "--backend NAME to choose one")
    return next(iter(selected), "docker")


def _manifest_entry_count(repos: list[ResolvedRepo]) -> int:
    """The number of document entries the manifest will launch.

    Exact for the bundled loaders: one entry per declared ``runs`` item, or
    one default source when ``runs`` is absent. A custom loader that expands
    one item into several entries is outside the single-entry guarantee.
    """
    return sum(len(repo.runs) if repo.runs else 1 for repo in repos)


def _start_fanout_browser(url: str) -> threading.Thread:
    return start_fanout_browser(url, opener=_open_fanout_page)


def _open_fanout_page(url: str) -> None:
    open_fanout_page(url)


def run_repo_fanout(argv: list[str]) -> int:
    try:
        return _run_repo_fanout(list(argv))
    except RepoFanoutUsageError as exc:
        print(f"fabriek: {exc}", file=sys.stderr)
        return exc.exit_code
    except CompanionError as exc:
        print(f"fabriek: {exc}", file=sys.stderr)
        return 2


def _make_cancel_sigterm_handler(run):
    """Cancel a live handle and exit like a SIGTERM (the CLI owns signals)."""
    def handler(signum, frame):
        run.cancel("SIGTERM")
        raise SystemExit(143)
    return handler


def _run_repo_fanout(argv: list[str]) -> int:
    if argv and argv[0] in ("-h", "--help"):
        _parser().print_help()
        return 0
    args = _parser().parse_args(argv)

    if args.dry_run:
        repos = load_manifest(args.manifest)
        if args.env is not None:
            from .cli import _load_env_file
            error = _load_env_file(
                Path(args.env), workspaces=[repo.path for repo in repos])
            if error is not None:
                raise RepoFanoutUsageError(error, exit_code=1)
        worktree_root = (Path(args.worktree_root).expanduser().resolve()
                         if args.worktree_root is not None else None)
        backend = _resolve_repo_backend(repos, args.backend)
        shared = _child_shared_flags(args, page_active=False, backend=backend)
        return _dry_run(repos, base_ref=args.base_ref,
                        worktree_root=worktree_root, shared_flags=shared,
                        out=sys.stdout, err=sys.stderr)

    from ..api import ManifestFanoutOptions, ManifestFanoutRun

    options = ManifestFanoutOptions(
        manifest=args.manifest,
        base_ref=args.base_ref,
        worktree_root=args.worktree_root,
        env_file=Path(args.env) if args.env is not None else None,
        backend=args.backend,
        max_attempts=args.max_attempts,
        viz_port=args.viz_port,
        start_page=not args.no_viz,
        open_browser=None,
        keep_alive=not args.no_viz,
        fanout_id=new_fanout_id(),
    )
    run = ManifestFanoutRun(options)
    previous = signal.signal(
        signal.SIGTERM, _make_cancel_sigterm_handler(run))
    try:
        def on_ready(viz_url, analytics_url):
            print(f"Fanout: {viz_url}")
            print(f"Analytics: {analytics_url}")

        run.start(on_ready=on_ready)
        result = run.wait()
        print(flush=True)
        print(render_table([dict(row) for row in result.rows]), end="",
              flush=True)
        print(flush=True)
        print(result.summary, flush=True)
        if not result.interrupted and not args.no_viz:
            print("Fanout finished: press ctrl+c to exit", flush=True)
            try:
                _wait_for_interrupt()
            except KeyboardInterrupt:
                pass
        return result.exit_code
    finally:
        run.close()
        signal.signal(signal.SIGTERM, previous)


def _wait_for_interrupt() -> None:
    idle = threading.Event()
    while not idle.wait(1.0):
        pass

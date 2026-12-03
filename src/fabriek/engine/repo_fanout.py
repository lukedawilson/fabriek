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
import webbrowser
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TextIO

import yaml
from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from .companions import CompanionError, expand_env
from .fanout import (
    ABORTED,
    ENTRY_PREFIX,
    ENTRY_STARTED_PREFIX,
    FANOUT_ID_ENV,
    FANOUT_LANDING_ENV,
    FANOUT_REPO_ENV,
    FANOUT_REPO_ID_ENV,
    FAILED,
    PARENT_TOKEN_ENV,
    PASSED,
    PLANNED_PREFIX,
    REPO_OUTCOME_PREFIX,
    RUNS_ENV,
    SKIPPED,
    TOKEN_ENV,
    default_slug,
)

SIGTERM_GRACE_SECONDS = 10.0
# The parent outwaits its repo orchestrator: the orchestrator starts later and
# needs its own 10 second budget to reap entry children before the parent acts.
PARENT_SIGTERM_GRACE_SECONDS = 30.0

STARTING = "STARTING"
RUNNING = "RUNNING"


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
    """A loud manifest or invocation usage error - exit code 2."""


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

@dataclass
class _ProgressRow:
    repo: str
    source: str
    branch: str = ""
    state: str = STARTING
    started_at: str = ""
    finished_at: str = ""
    live: str = ""


class FanoutProgress:
    """Thread-safe live state behind the fanout landing page.

    The parent's ``_pump_repo`` threads report planned, started, and final
    entries here; the HTTP server reads ``snapshot`` from its own thread. This
    object owns the pending-row store and is its only writer, so a poll never
    reads a list the pump is mutating. ``flat_rows`` stays the final CLI table
    builder; planned rows live only here.
    """

    def __init__(self, fanout_id: str, repos: list[ResolvedRepo]) -> None:
        self.fanout_id = fanout_id
        self.runs = [RepoRun(repo=repo, token="") for repo in repos]
        self._lock = threading.Lock()
        now = _utc_now()
        self._created_at = now
        self._started_at = now
        self._finished_at = ""
        self._state = "starting"
        self._interrupted = False
        self._exit_code: int | None = None
        self._outcomes: dict[str, str] = {}
        self._rows: dict[str, list[_ProgressRow]] = {}
        for run in self.runs:
            self._rows[run.repo.name] = [
                _ProgressRow(repo=run.repo.name, source="(resolving)",
                             state=STARTING, started_at=now)]

    def repo_started(self, repo: str) -> None:
        with self._lock:
            self._state = "running"
            for run in self.runs:
                if run.repo.name == repo and not run.started_at:
                    run.started_at = _utc_now()

    def entry_planned(self, repo: str, payload: dict[str, str]) -> None:
        with self._lock:
            rows = self._rows.setdefault(repo, [])
            row = _ProgressRow(
                repo=repo,
                source=str(payload.get("slug", "")),
                branch=str(payload.get("branch", "")),
                state=STARTING,
                started_at=_utc_now(),
            )
            if not self._replace_placeholder(rows, row):
                rows.append(row)

    def entry_started(self, repo: str, payload: dict[str, str]) -> bool:
        with self._lock:
            slug = str(payload.get("slug", ""))
            for row in self._rows.get(repo, []):
                if row.source == slug:
                    row.state = RUNNING
                    row.live = str(payload.get("viz_url", ""))
                    if not row.started_at:
                        row.started_at = _utc_now()
                    return True
            return False

    def entry_final(self, repo: str, payload: dict[str, str]) -> None:
        with self._lock:
            rows = self._rows.setdefault(repo, [])
            slug = str(payload.get("slug", ""))
            outcome = str(payload.get("outcome", "") or ABORTED)
            for row in rows:
                if row.source == slug:
                    row.state = outcome
                    row.branch = str(payload.get("branch", "")) or row.branch
                    row.live = str(payload.get("viz_url", "")) or row.live
                    row.finished_at = (
                        str(payload.get("finished_at", "")) or _utc_now())
                    if not row.started_at:
                        row.started_at = (
                            str(payload.get("started_at", "")) or _utc_now())
                    return
            row = _ProgressRow(
                repo=repo,
                source=slug,
                branch=str(payload.get("branch", "")),
                state=outcome,
                started_at=str(payload.get("started_at", "")) or _utc_now(),
                finished_at=(str(payload.get("finished_at", ""))
                             or _utc_now()),
                live=str(payload.get("viz_url", "")),
            )
            if not self._replace_placeholder(rows, row):
                rows.append(row)

    def repo_outcome(self, repo: str, outcome: str) -> None:
        with self._lock:
            if repo in self._outcomes:
                return
            self._outcomes[repo] = outcome
            rows = self._rows.setdefault(repo, [])
            placeholder_start = rows[0].started_at if rows else self._created_at
            now = _utc_now()
            for row in rows:
                if (row.source != "(resolving)"
                        and row.state in (STARTING, RUNNING)):
                    row.state = ABORTED
                    if not row.finished_at:
                        row.finished_at = now
            if outcome == "SUCCESS":
                return
            if not any(r.source != "(resolving)" for r in rows):
                self._rows[repo] = [_ProgressRow(
                    repo=repo, source="(orchestrator)", state=FAILED,
                    started_at=placeholder_start, finished_at=now)]

    def finish(self, exit_code: int, interrupted: bool) -> None:
        with self._lock:
            self._state = "finished"
            self._finished_at = _utc_now()
            self._interrupted = bool(interrupted)
            self._exit_code = exit_code

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            now = _utc_now()
            rows_out: list[dict[str, str]] = []
            runs_count = passed = failed = 0
            for run in self.runs:
                for row in self._rows.get(run.repo.name, []):
                    if row.source != "(resolving)":
                        runs_count += 1
                        if row.state == PASSED:
                            passed += 1
                        elif row.state in (FAILED, ABORTED, SKIPPED):
                            failed += 1
                    rows_out.append({
                        "repo": row.repo,
                        "source": row.source,
                        "branch": row.branch,
                        "state": row.state.lower(),
                        "age": _format_age(row.started_at, row.finished_at),
                        "live": row.live,
                    })
            start = _parse_iso(self._started_at)
            end = (_parse_iso(self._finished_at) or _parse_iso(now))
            elapsed = 0
            if start is not None and end is not None:
                elapsed = int(max((end - start).total_seconds(), 0.0))
            return {
                "fanout_id": self.fanout_id,
                "state": self._state,
                "started_at": self._started_at,
                "finished_at": self._finished_at,
                "interrupted": self._interrupted,
                "summary": {
                    "repos": len(self.runs),
                    "runs": runs_count,
                    "passed": passed,
                    "failed": failed,
                    "elapsed_seconds": elapsed,
                },
                "rows": rows_out,
            }

    @staticmethod
    def _replace_placeholder(rows: list[_ProgressRow],
                             row: _ProgressRow) -> bool:
        if len(rows) == 1 and rows[0].source == "(resolving)":
            rows[0] = row
            return True
        return False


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


def new_fanout_id(now: datetime | None = None, pid: int | None = None) -> str:
    """A per-invocation id: ``<UTC timestamp>-<parent pid>``."""
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    return f"{stamp}-{os.getpid() if pid is None else pid}"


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
                    landing_url: str | None = None) -> dict[str, str]:
    env = {**os.environ}
    env.pop(TOKEN_ENV, None)
    env[PARENT_TOKEN_ENV] = token
    env[FANOUT_ID_ENV] = fanout_id
    env[FANOUT_REPO_ENV] = repo.name
    env[FANOUT_REPO_ID_ENV] = str(repo.path)
    if landing_url is None:
        env.pop(FANOUT_LANDING_ENV, None)
    else:
        env[FANOUT_LANDING_ENV] = landing_url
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


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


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
                  ) -> tuple[list[RepoRun], int, list[subprocess.Popen], bool]:
    """Spawn every repo child concurrently and consume its machine lines."""
    out = out or sys.stdout
    if progress is not None:
        runs = progress.runs
        for run in runs:
            run.token = uuid.uuid4().hex
    else:
        runs = [RepoRun(repo=repo, token=uuid.uuid4().hex)
                for repo in repos]
    procs: list[subprocess.Popen] = []
    threads: list[threading.Thread] = []
    previous = signal.signal(
        signal.SIGTERM,
        _make_sigterm_handler(procs, grace=PARENT_SIGTERM_GRACE_SECONDS))
    try:
        for run in runs:
            argv = build_child_argv(run.repo, base_ref=base_ref,
                                    worktree_root=worktree_root,
                                    shared_flags=shared_flags)
            env = build_child_env(run.repo, fanout_id=fanout_id,
                                  token=run.token,
                                  landing_url=landing_url)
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
            thread = threading.Thread(
                target=_pump_repo, args=(proc, run, out, progress),
                daemon=True)
            threads.append(thread)
            thread.start()

        interrupted = False
        try:
            while any(thread.is_alive() for thread in threads):
                time.sleep(0.05)
        except KeyboardInterrupt:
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
        return rows, _aggregate_repo_exit(rows), procs, interrupted
    except BaseException:
        _terminate(procs, grace=PARENT_SIGTERM_GRACE_SECONDS)
        raise
    finally:
        signal.signal(signal.SIGTERM, previous)


def _aggregate_repo_exit(runs: list[RepoRun]) -> int:
    ok = True
    for run in runs:
        if run.outcome != "SUCCESS" or not run.entries:
            ok = False
        if any(entry.outcome != PASSED for entry in run.entries):
            ok = False
    return 0 if ok else 1


def _format_age(started_at: str, finished_at: str) -> str:
    start = _parse_iso(started_at)
    end = _parse_iso(finished_at) or datetime.now(timezone.utc)
    if start is None:
        return "-"
    seconds = max((end - start).total_seconds(), 0.0)
    if seconds < 60:
        return "<1m"
    if seconds < 3600:
        return f"{int(seconds // 60)}m"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h"
    return f"{int(seconds // 86400)}d"


def _parse_iso(value: str) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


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
                        help="preferred parent history port and every child's "
                             "preferred live port")
    parser.add_argument("--env", metavar="FILE", default=None,
                        help="host env file forwarded to every repo child")
    return parser


def _shared_flags(args: argparse.Namespace) -> tuple[str, ...]:
    from .fanout import _shared_flags as fanout_shared_flags
    return fanout_shared_flags(args)


def _start_history(args: argparse.Namespace,
                   progress: FanoutProgress | None = None) -> tuple | None:
    if args.no_viz or args.dry_run:
        return None
    from fabriek.viz import serve_history
    return serve_history(args.viz_port, fanout=progress)


def _start_fanout_browser(url: str) -> threading.Thread:
    """Open the landing page off the main thread.

    A console browser that blocks must not delay child spawn, so the opener
    runs on a daemon thread and its outcome never affects the run.
    """
    thread = threading.Thread(target=_open_fanout_page, args=(url,),
                              daemon=True)
    thread.start()
    return thread


def _open_fanout_page(url: str) -> None:
    try:
        opened = webbrowser.open(url)
    except Exception:
        opened = False
    if not opened:
        print(f"Could not open the fanout page automatically; open {url}",
              flush=True)


def run_repo_fanout(argv: list[str]) -> int:
    try:
        return _run_repo_fanout(list(argv))
    except RepoFanoutUsageError as exc:
        print(f"fabriek: {exc}", file=sys.stderr)
        return 2
    except CompanionError as exc:
        print(f"fabriek: {exc}", file=sys.stderr)
        return 2


def _run_repo_fanout(argv: list[str]) -> int:
    if argv and argv[0] in ("-h", "--help"):
        _parser().print_help()
        return 0
    args = _parser().parse_args(argv)
    repos = load_manifest(args.manifest)
    if args.env is not None:
        from .cli import _load_env_file
        error = _load_env_file(
            Path(args.env), workspaces=[repo.path for repo in repos])
        if error is not None:
            print(f"fabriek: {error}", file=sys.stderr)
            return 1
    worktree_root = (Path(args.worktree_root).expanduser().resolve()
                     if args.worktree_root is not None else None)
    shared = _shared_flags(args)

    if args.dry_run:
        return _dry_run(repos, base_ref=args.base_ref,
                        worktree_root=worktree_root, shared_flags=shared,
                        out=sys.stdout, err=sys.stderr)

    fanout_id = new_fanout_id()
    progress = FanoutProgress(fanout_id, repos)
    procs: list[subprocess.Popen] = []
    history = None
    fanout_url = None
    previous = signal.signal(
        signal.SIGTERM,
        _make_sigterm_handler(procs, grace=PARENT_SIGTERM_GRACE_SECONDS))
    try:
        history = _start_history(args, progress)
        if history is not None:
            httpd, _thread = history
            port = httpd.server_address[1]
            fanout_url = f"http://127.0.0.1:{port}/fanout/{fanout_id}"
            print(f"Fanout: {fanout_url}")
            print(f"Analytics: http://127.0.0.1:{port}/history?fanout={fanout_id}")
            _start_fanout_browser(fanout_url)

        runs, exit_code, children, interrupted = execute_repos(
            repos, base_ref=args.base_ref, worktree_root=worktree_root,
            shared_flags=shared, fanout_id=fanout_id, progress=progress,
            landing_url=fanout_url)
        progress.finish(exit_code, interrupted)
        procs.extend(children)
        rows = flat_rows(runs)
        print(flush=True)
        print(render_table(rows), end="", flush=True)
        print(flush=True)
        print(render_summary(runs, exit_code), flush=True)
        if not interrupted and history is not None and not args.no_viz:
            print("Fanout finished: press ctrl+c to exit", flush=True)
            try:
                _wait_for_interrupt()
            except KeyboardInterrupt:
                pass
        return exit_code
    finally:
        _terminate(procs, grace=PARENT_SIGTERM_GRACE_SECONDS)
        if history is not None:
            history[0].shutdown()
        signal.signal(signal.SIGTERM, previous)


def _wait_for_interrupt() -> None:
    idle = threading.Event()
    while not idle.wait(1.0):
        pass

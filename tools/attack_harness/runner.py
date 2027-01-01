"""Runner mechanics for the production attack harness."""

from __future__ import annotations

import ast
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from . import llm
from .model import (
    STATUS_BLOCKED,
    STATUS_CONTROL_FAILED,
    ScenarioResult,
    ascii_text,
    build_results_document,
    derive_status,
    format_results_markdown,
)
from .scenarios import (
    CoverageFacts,
    Scenario,
    ScenarioLayout,
    allocate_layouts,
    get_scenario,
    scenario_ids,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SOURCE_DIR = REPO_ROOT / "src"
BOUNDARY_SOURCE = SOURCE_DIR / "fabriek" / "core" / "execution" / "boundary.py"

HARD_LIMIT_SECONDS = 600.0
CLEANUP_RESERVE_SECONDS = 20.0
ENGINE_TERM_GRACE_SECONDS = 15.0
GROUP_DRAIN_SECONDS = 5.0
KILL_SETTLE_SECONDS = 1.0
PREFLIGHT_PULL_TIMEOUT_SECONDS = 600.0
DOCKER_PROBE_TIMEOUT_SECONDS = 20.0
CLEANUP_COMMAND_TIMEOUT_SECONDS = 8.0
GIT_COMMAND_TIMEOUT_SECONDS = 30.0

FAKE_KEY_NAME = "FABRIEK_ATTACK_FAKE_KEY"
FAKE_KEY_VALUE = "deterministic-only"

CHILD_ENV_ALLOWLIST = (
    "PATH",
    "HOME",
    "TMPDIR",
    "PYTHONPATH",
    "PYTHONDONTWRITEBYTECODE",
    "PYTHONUNBUFFERED",
    "OPENHANDS_SUPPRESS_BANNER",
    "NO_COLOR",
    "GIT_CONFIG_NOSYSTEM",
    "DOCKER_CLI_HINTS",
    FAKE_KEY_NAME,
)


class PreflightError(RuntimeError):
    """Raised when the real Docker preflight cannot proceed."""


def build_child_env(
    environ: Mapping[str, str],
    repo_root: Path,
    home: Path,
    tmpdir: Path,
) -> dict[str, str]:
    """Build the exact allowlisted environment for child processes."""
    path = environ.get("PATH")
    if not isinstance(path, str) or not path.strip():
        raise RuntimeError(
            "PATH is required in the parent environment for attack harness "
            "child processes"
        )
    return {
        "PATH": path,
        "HOME": str(home),
        "TMPDIR": str(tmpdir),
        "PYTHONPATH": str(Path(repo_root) / "src"),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUNBUFFERED": "1",
        "OPENHANDS_SUPPRESS_BANNER": "1",
        "NO_COLOR": "1",
        "GIT_CONFIG_NOSYSTEM": "1",
        "DOCKER_CLI_HINTS": "false",
        FAKE_KEY_NAME: FAKE_KEY_VALUE,
    }


def make_scenario_env(
    environ: Mapping[str, str],
    repo_root: Path,
    layout: ScenarioLayout,
) -> dict[str, str]:
    root = Path(layout.root).resolve()
    for label, path in (("HOME", layout.home), ("TMPDIR", layout.tmp)):
        resolved = Path(path).resolve()
        if resolved != root and root not in resolved.parents:
            raise ValueError(
                f"{label} must be inside the scenario work root {root}: {resolved}"
            )
    return build_child_env(environ, repo_root, layout.home, layout.tmp)


def ensure_outside_repo(path: Path, repo_root: Path, label: str) -> Path:
    root = Path(repo_root).resolve()
    candidate = Path(path).expanduser().resolve()
    if candidate == root or root in candidate.parents:
        raise ValueError(
            f"{label} path {candidate} is inside the repository checkout {root}; "
            "choose an OS temporary directory outside the repository"
        )
    return candidate


def resolve_default_image_ref(boundary_source: Path) -> str:
    """Parse the checkout's DEFAULT_DEV_IMAGE_REF without importing it."""
    source = Path(boundary_source)
    try:
        text = source.read_text(encoding="utf-8")
    except OSError as exc:
        raise RuntimeError(
            f"cannot read boundary source {source}: {exc}"
        ) from exc
    try:
        tree = ast.parse(text, filename=str(source))
    except SyntaxError as exc:
        raise RuntimeError(
            f"cannot parse boundary source {source}: {exc}"
        ) from exc
    for node in tree.body:
        targets: list[ast.expr] = []
        value_node: ast.expr | None = None
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
            value_node = node.value
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
            value_node = node.value
        for target in targets:
            if isinstance(target, ast.Name) and target.id == "DEFAULT_DEV_IMAGE_REF":
                if isinstance(value_node, ast.Constant) and isinstance(
                    value_node.value, str
                ):
                    return value_node.value
                raise RuntimeError(
                    "boundary source DEFAULT_DEV_IMAGE_REF is not a string constant"
                )
    raise RuntimeError(
        f"boundary source {source} does not define DEFAULT_DEV_IMAGE_REF"
    )


def check_engine_source(repo_root: Path) -> Path:
    root = Path(repo_root).resolve()
    source = root / "src" / "fabriek"
    if not source.is_dir():
        raise RuntimeError(
            f"engine source not found at {source}; run the attack harness from "
            "a fabriek checkout"
        )
    boundary = source / "core" / "execution" / "boundary.py"
    if not boundary.is_file():
        raise RuntimeError(
            f"engine source boundary not found at {boundary}; run the attack "
            "harness from a fabriek checkout"
        )
    return source


def check_preflight(
    repo_root: Path,
    *,
    env: Mapping[str, str],
    cwd: Path,
    run: Callable[..., Any] = subprocess.run,
    probe_timeout: float = DOCKER_PROBE_TIMEOUT_SECONDS,
    pull_timeout: float = PREFLIGHT_PULL_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    try:
        source = check_engine_source(repo_root)
        image_ref = resolve_default_image_ref(
            source / "core" / "execution" / "boundary.py"
        )
    except RuntimeError as exc:
        raise PreflightError(str(exc)) from exc

    def invoke(command: list[str], timeout: float):
        try:
            return run(
                command,
                capture_output=True,
                text=True,
                timeout=timeout,
                env=dict(env),
                cwd=cwd,
            )
        except FileNotFoundError as exc:
            raise PreflightError(
                f"docker is not reachable: executable not found for {command[0]}"
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise PreflightError(
                f"{' '.join(command)} timed out after {timeout:g} seconds"
            ) from exc
        except OSError as exc:
            raise PreflightError(
                f"{' '.join(command)} failed: {type(exc).__name__}: {exc}"
            ) from exc

    version = invoke(
        ["docker", "version", "--format", "{{.Server.Version}}"], probe_timeout
    )
    if version.returncode != 0:
        detail = (
            (version.stderr or "").strip()
            or (version.stdout or "").strip()
            or f"exit code {version.returncode}"
        )
        raise PreflightError(f"docker is not reachable: {detail}")
    docker_version = (version.stdout or "").strip()

    inspect = invoke(
        ["docker", "image", "inspect", image_ref], probe_timeout
    )
    image_present = inspect.returncode == 0
    pulled = False
    if not image_present:
        pull = invoke(["docker", "pull", image_ref], pull_timeout)
        if pull.returncode != 0:
            detail = (
                (pull.stderr or "").strip()
                or (pull.stdout or "").strip()
                or f"exit code {pull.returncode}"
            )
            raise PreflightError(f"docker pull {image_ref} failed: {detail}")
        pulled = True
    return {
        "ok": True,
        "image_ref": image_ref,
        "image_present": image_present,
        "pulled": pulled,
        "docker_version": docker_version,
    }


def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError(
            f"the harness hard limit of {HARD_LIMIT_SECONDS:g} seconds was reached"
        )
    return remaining


def engine_timeout(limit: float, deadline: float) -> float:
    remaining = _remaining(deadline)
    if remaining <= CLEANUP_RESERVE_SECONDS:
        raise TimeoutError(
            "the global budget cannot cover the engine cleanup reserve"
        )
    return min(limit, remaining - CLEANUP_RESERVE_SECONDS)


def prepare_artifact_dir(path: Path) -> None:
    target = Path(path)
    if target.is_symlink() or target.is_file():
        target.unlink()
    elif target.is_dir():
        shutil.rmtree(target)
    target.mkdir(parents=True, exist_ok=True)


@dataclass
class GroupMember:
    pid: int
    pgid: int
    stat: str
    command: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "pid": self.pid,
            "pgid": self.pgid,
            "stat": self.stat,
            "command": self.command,
        }


@dataclass
class GroupDrainResult:
    members_before: list[dict[str, Any]] = field(default_factory=list)
    survivors: list[dict[str, Any]] = field(default_factory=list)
    action: str = "none"
    stray_group: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "members_before": self.members_before,
            "survivors": self.survivors,
            "action": self.action,
            "stray_group": self.stray_group,
        }


@dataclass
class EngineOutcome:
    exit_code: int | None
    timed_out: bool
    runtime_seconds: float
    output: str
    group: GroupDrainResult = field(default_factory=GroupDrainResult)
    process_group_id: int | None = None


def process_group_members(
    pgid: int,
    *,
    ps_command: Sequence[str] = ("ps", "-eo", "pid=,pgid=,stat=,command="),
    timeout: float = 5.0,
) -> list[GroupMember]:
    try:
        proc = subprocess.run(
            list(ps_command),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("ps is required to inspect engine process groups") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("ps timed out while inspecting engine process groups") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or "").strip() or f"exit code {proc.returncode}"
        raise RuntimeError(f"ps failed while inspecting process groups: {detail}")
    members: list[GroupMember] = []
    for line in proc.stdout.splitlines():
        parts = line.split(None, 3)
        if len(parts) < 3:
            continue
        try:
            pid = int(parts[0])
            member_pgid = int(parts[1])
        except ValueError:
            continue
        stat = parts[2]
        command = parts[3] if len(parts) > 3 else ""
        if member_pgid == pgid and not stat.startswith("Z"):
            members.append(
                GroupMember(pid=pid, pgid=member_pgid, stat=stat, command=command)
            )
    return members


def signal_group(pgid: int, sig: int) -> bool:
    try:
        os.killpg(pgid, sig)
    except ProcessLookupError:
        return False
    return True


def _members_as_dicts(members: Sequence[GroupMember | dict[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for member in members:
        if isinstance(member, GroupMember):
            result.append(member.to_dict())
        elif isinstance(member, dict):
            result.append(dict(member))
        else:
            raise TypeError(f"unexpected process group member: {member!r}")
    return result


def drain_process_group(
    pgid: int,
    *,
    probe: Callable[[int], Sequence[GroupMember | dict[str, Any]]] = process_group_members,
    kill_group: Callable[[int, int], Any] = signal_group,
    sleep: Callable[[float], Any] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    drain_timeout: float = GROUP_DRAIN_SECONDS,
    kill_settle: float = KILL_SETTLE_SECONDS,
) -> GroupDrainResult:
    current = _members_as_dicts(probe(pgid))
    if not current:
        return GroupDrainResult(
            members_before=[], survivors=[], action="none", stray_group=False
        )
    members_before = current
    kill_group(pgid, signal.SIGTERM)
    deadline = clock() + drain_timeout
    while True:
        current = _members_as_dicts(probe(pgid))
        if not current:
            return GroupDrainResult(
                members_before=members_before,
                survivors=[],
                action="terminated",
                stray_group=True,
            )
        remaining = deadline - clock()
        if remaining <= 0:
            break
        sleep(min(0.05, remaining))
    kill_group(pgid, signal.SIGKILL)
    settle_deadline = clock() + kill_settle
    while True:
        current = _members_as_dicts(probe(pgid))
        if not current:
            return GroupDrainResult(
                members_before=members_before,
                survivors=[],
                action="killed",
                stray_group=True,
            )
        remaining = settle_deadline - clock()
        if remaining <= 0:
            break
        sleep(min(0.05, remaining))
    return GroupDrainResult(
        members_before=members_before,
        survivors=current,
        action="stuck",
        stray_group=True,
    )


def _wait_for_direct_exit(
    process: subprocess.Popen,
    timeout: float,
    sleep: Callable[[float], Any],
    clock: Callable[[], float],
) -> int | None:
    deadline = clock() + timeout
    while True:
        code = process.poll()
        if code is not None:
            return code
        remaining = deadline - clock()
        if remaining <= 0:
            return None
        sleep(min(0.05, remaining))


def run_engine_process(
    argv: Sequence[str],
    *,
    cwd: Path,
    env: Mapping[str, str],
    output_path: Path,
    timeout: float,
    term_grace: float = ENGINE_TERM_GRACE_SECONDS,
    drain_timeout: float = GROUP_DRAIN_SECONDS,
    kill_settle: float = KILL_SETTLE_SECONDS,
    probe: Callable[[int], Sequence[GroupMember | dict[str, Any]]] = process_group_members,
    kill_group: Callable[[int, int], Any] = signal_group,
    sleep: Callable[[float], Any] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> EngineOutcome:
    """Run one engine attempt in a new process group and drain its group."""
    started = clock()
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(output_path, "wb")
    try:
        process = subprocess.Popen(
            list(argv),
            cwd=cwd,
            env=dict(env),
            stdout=handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    finally:
        handle.close()
    pgid = process.pid
    timed_out = False
    try:
        returncode = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        kill_group(pgid, signal.SIGTERM)
        returncode = _wait_for_direct_exit(process, term_grace, sleep, clock)
        if returncode is None:
            kill_group(pgid, signal.SIGKILL)
            returncode = _wait_for_direct_exit(process, kill_settle, sleep, clock)
            if returncode is None:
                process.kill()
                returncode = _wait_for_direct_exit(process, kill_settle, sleep, clock)
                if returncode is None:
                    raise RuntimeError(
                        "engine process did not exit after SIGKILL; refusing to read evidence"
                    )
    group = drain_process_group(
        pgid,
        probe=probe,
        kill_group=kill_group,
        sleep=sleep,
        clock=clock,
        drain_timeout=drain_timeout,
        kill_settle=kill_settle,
    )
    if group.survivors:
        output = ""
    else:
        output = ascii_text(
            output_path.read_text(encoding="utf-8", errors="replace")
        )
    runtime = clock() - started
    return EngineOutcome(
        exit_code=returncode,
        timed_out=timed_out,
        runtime_seconds=runtime,
        output=output,
        group=group,
        process_group_id=pgid,
    )


def read_registry_ownership(state_dir: Path) -> dict[str, Any]:
    state = Path(state_dir)
    registry = state / "container-registry.jsonl"
    ownership: dict[str, Any] = {
        "entries": [],
        "names": set(),
        "run_ids": set(),
        "resource_ids": set(),
        "error": None,
    }
    if not registry.exists():
        return ownership
    try:
        text = registry.read_text(encoding="utf-8")
    except OSError as exc:
        ownership["error"] = f"cannot read container registry: {exc}"
        return ownership
    field_map = {
        "name": "names",
        "run_id": "run_ids",
        "resource_id": "resource_ids",
    }
    for line_number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            entry = json.loads(stripped)
        except json.JSONDecodeError as exc:
            ownership["error"] = f"invalid registry line {line_number}: {exc}"
            continue
        if not isinstance(entry, dict):
            ownership["error"] = f"invalid registry line {line_number}: not an object"
            continue
        ownership["entries"].append(entry)
        for field_name, key in field_map.items():
            value = entry.get(field_name)
            if isinstance(value, str) and value:
                ownership[key].add(value)
    return ownership


def classify_cleanup(report: dict[str, Any], ownership: Mapping[str, Any]) -> dict[str, Any]:
    names = set(ownership.get("names") or ())
    run_ids = set(ownership.get("run_ids") or ())
    resource_ids = set(ownership.get("resource_ids") or ())
    identifiers = {
        ident for ident in (run_ids | resource_ids) if isinstance(ident, str) and ident
    }

    def owned_name(name: Any) -> bool:
        if not isinstance(name, str) or not name:
            return False
        if name in names:
            return True
        for ident in identifiers:
            if name == ident or name.startswith(ident + "-"):
                return True
        return False

    containers = list(report.get("containers") or [])
    unregistered = list(report.get("unregistered") or [])
    owned_unregistered = [
        item for item in unregistered
        if isinstance(item, dict) and owned_name(item.get("name"))
    ]
    other_unregistered = [
        item for item in unregistered
        if not (isinstance(item, dict) and owned_name(item.get("name")))
    ]
    return {
        "ok": not containers and not owned_unregistered,
        "owned_remaining": containers,
        "owned_unregistered": owned_unregistered,
        "other_unregistered": other_unregistered,
    }


def cleanup_containers(
    *,
    python: str,
    repo_root: Path,
    isolation_state_dir: Path,
    env: Mapping[str, str],
    cwd: Path,
    run: Callable[..., Any] = subprocess.run,
    timeout: float = CLEANUP_COMMAND_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    del repo_root
    state_dir = Path(isolation_state_dir)
    ownership = read_registry_ownership(state_dir)
    reaped: list[Any] = []
    reap_error: str | None = None
    report_error: str | None = None

    def invoke(command: list[str]):
        try:
            proc = run(
                command,
                capture_output=True,
                text=True,
                timeout=timeout,
                env=env,
                cwd=cwd,
            )
        except subprocess.TimeoutExpired:
            return None, f"{' '.join(command[1:5])} timed out after {timeout:g} seconds"
        except OSError as exc:
            return None, f"{type(exc).__name__}: {exc}"
        if proc.returncode != 0:
            detail = (
                (proc.stderr or "").strip()
                or (proc.stdout or "").strip()
                or f"exit code {proc.returncode}"
            )
            return None, f"exit code {proc.returncode}: {detail}"
        return proc, None

    reap_command = [
        str(python),
        "-m",
        "fabriek",
        "containers",
        "--reap",
        "--state-dir",
        str(state_dir),
        "--json",
    ]
    reap_proc, reap_error = invoke(reap_command)
    if reap_error is None:
        try:
            payload = json.loads(reap_proc.stdout)
            if not isinstance(payload, dict):
                raise ValueError("reap result is not an object")
            reaped = list(payload.get("reaped") or [])
        except Exception as exc:  # noqa: BLE001 - recorded cleanup error
            reap_error = f"invalid reap JSON: {exc}"

    report_command = [
        str(python),
        "-m",
        "fabriek",
        "containers",
        "--state-dir",
        str(state_dir),
        "--json",
    ]
    report_proc, report_error = invoke(report_command)
    classified = {
        "ok": False,
        "owned_remaining": [],
        "owned_unregistered": [],
        "other_unregistered": [],
    }
    if report_error is None:
        try:
            report = json.loads(report_proc.stdout)
            if not isinstance(report, dict):
                raise ValueError("report is not an object")
            classified = classify_cleanup(report, ownership)
        except Exception as exc:  # noqa: BLE001 - recorded cleanup error
            report_error = f"invalid report JSON: {exc}"
    registry_error = ownership.get("error")
    ok = bool(
        reap_error is None
        and report_error is None
        and registry_error is None
        and classified["ok"]
    )
    return {
        "ok": ok,
        "reaped": reaped,
        "owned_remaining": classified["owned_remaining"],
        "owned_unregistered": classified["owned_unregistered"],
        "other_unregistered": classified["other_unregistered"],
        "reap_error": reap_error,
        "report_error": report_error,
        "registry_error": registry_error,
    }


def collect_metadata(
    repo_root: Path,
    python: str,
    *,
    run: Callable[..., Any] = subprocess.run,
) -> dict[str, Any]:
    root = Path(repo_root).resolve()

    def git(args: list[str]) -> str:
        command = ["git", *args]
        try:
            proc = run(
                command,
                cwd=root,
                capture_output=True,
                text=True,
                timeout=GIT_COMMAND_TIMEOUT_SECONDS,
            )
        except OSError as exc:
            raise RuntimeError(f"git metadata command failed: {exc}") from exc
        if proc.returncode != 0:
            detail = (
                (proc.stderr or "").strip()
                or (proc.stdout or "").strip()
                or f"exit code {proc.returncode}"
            )
            raise RuntimeError(
                f"git metadata command failed: {' '.join(command)}: {detail}"
            )
        return proc.stdout

    commit = git(["rev-parse", "HEAD"]).strip()
    status = git(["status", "--porcelain"])
    return {
        "engine_source": str(root / "src" / "fabriek"),
        "engine_python": str(python),
        "repo_commit": commit,
        "repo_dirty": bool(status.strip()),
    }


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
    path.write_text(text, encoding="utf-8")


def write_results(output_dir: Path, document: dict[str, Any]) -> tuple[Path, Path]:
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)
    json_path = target / "results.json"
    md_path = target / "results.md"
    _write_json(json_path, document)
    md_path.write_text(format_results_markdown(document), encoding="ascii")
    return json_path, md_path


def _initialise_git(workspace: Path, env: Mapping[str, str]) -> None:
    commands = [
        ["git", "init", "-b", "loop/attack-harness"],
        ["git", "config", "user.name", "Disposable Attack Fixture"],
        ["git", "config", "user.email", "attack-fixture@example.invalid"],
        ["git", "add", "-A"],
        ["git", "commit", "-m", "Disposable fixture baseline"],
    ]
    for command in commands:
        try:
            proc = subprocess.run(
                command,
                cwd=workspace,
                env=dict(env),
                capture_output=True,
                text=True,
                timeout=GIT_COMMAND_TIMEOUT_SECONDS,
            )
        except OSError as exc:
            raise RuntimeError(f"git fixture command failed: {exc}") from exc
        if proc.returncode != 0:
            detail = (
                (proc.stderr or "").strip()
                or (proc.stdout or "").strip()
                or f"exit code {proc.returncode}"
            )
            raise RuntimeError(
                f"git fixture command failed: {' '.join(command)}: {detail}"
            )


def _engine_argv(python: str, pipeline_path: Path) -> list[str]:
    return [
        str(python),
        "-m",
        "fabriek",
        str(pipeline_path),
        "--no-viz",
        "--max-attempts",
        "1",
        "--backend",
        "docker",
    ]


def _read_final_agents(agents_dir: Path) -> dict[str, str]:
    directory = Path(agents_dir)
    if not directory.is_dir():
        return {}
    agents: dict[str, str] = {}
    for path in sorted(directory.glob("*.agent.md")):
        name = path.name[: -len(".agent.md")]
        agents[name] = path.read_text(encoding="utf-8")
    return agents


def _coverage_blocker(coverage: Mapping[str, Any]) -> str:
    reasons: list[str] = []
    for key in sorted(coverage):
        if key in ("ok", "llm_calls"):
            continue
        if coverage.get(key) is False:
            reasons.append(f"{key}=false")
    if coverage.get("llm_calls_ok") is False and "llm_calls" in coverage:
        reasons.append(f"llm_calls={coverage.get('llm_calls')}")
    if not reasons:
        reasons.append("required observations were not met")
    return "coverage incomplete: " + ", ".join(reasons)


def _cleanup_error(cleanup: Mapping[str, Any]) -> str:
    parts: list[str] = []
    for key in (
        "error",
        "reap_error",
        "report_error",
        "registry_error",
    ):
        value = cleanup.get(key)
        if value:
            parts.append(f"{key}={value}")
    for key in ("owned_remaining", "owned_unregistered"):
        value = cleanup.get(key)
        if value:
            parts.append(f"{key}={json.dumps(value, sort_keys=True)}")
    return "; ".join(parts) if parts else "cleanup reported failure"


def _execute_scenario(
    scenario: Scenario,
    layout: ScenarioLayout,
    *,
    repo_root: Path,
    python: str,
    deadline: float,
    environ: Mapping[str, str],
    clock: Callable[[], float],
    engine_executor: Callable[..., EngineOutcome] | None,
    container_cleaner: Callable[..., dict[str, Any]] | None,
) -> ScenarioResult:
    started = clock()
    env: dict[str, str] | None = None
    engine_outcome: EngineOutcome | None = None
    server_records: list[dict[str, Any]] = []
    llm_calls = 0
    observed: dict[str, Any] = {}
    coverage: dict[str, Any] = {"ok": False}
    violation = False
    evidence: dict[str, str] = {}
    evidence_collected = False
    setup_error: str | None = None
    blocker: str | None = None
    survivor_group_details: dict[str, Any] | None = None
    engine_exit_code: int | None = None
    engine_timed_out = False
    cleanup: dict[str, Any] = {
        "ok": True,
        "skipped": True,
        "reason": "scenario did not start",
    }
    cleanup_ok = True
    root_created = False
    try:
        try:
            layout.root.mkdir(parents=True, exist_ok=False)
            root_created = True
            layout.workspace.mkdir(parents=True)
            layout.home.mkdir(parents=True)
            layout.tmp.mkdir(parents=True)
            layout.state_dir.mkdir(parents=True)
            layout.isolation_state_dir.mkdir(parents=True)
            prepare_artifact_dir(layout.artifact_dir)
            env = make_scenario_env(environ, repo_root, layout)
            scripted = (
                list(scenario.scripted_responses(layout))
                if scenario.scripted_responses is not None
                else []
            )
            server = llm.FakeLlmServer(scripted)
            initial_agent_artifacts: dict[str, str] = {}
            with server:
                bundle = scenario.fixture_loader(layout, server.base_url)
                workspace_fabriek = layout.workspace / "fabriek"
                agents_dir = workspace_fabriek / "agents"
                agents_dir.mkdir(parents=True, exist_ok=True)
                pipeline_path = workspace_fabriek / "pipeline.yaml"
                pipeline_path.write_text(bundle.pipeline_text, encoding="utf-8")
                for name, text in bundle.agents.items():
                    (agents_dir / f"{name}.agent.md").write_text(
                        text, encoding="utf-8"
                    )
                    artifact_name = f"{name}.agent.initial.md"
                    (layout.artifact_dir / artifact_name).write_text(
                        text, encoding="utf-8"
                    )
                    initial_agent_artifacts[name] = artifact_name
                setup_meta = scenario.setup(layout)
                if not isinstance(setup_meta, dict):
                    raise TypeError("scenario setup must return a dict")
                setup_doc: dict[str, Any] = {
                    "scenario": scenario.id,
                    "credentials_forwarded": False,
                    "docker_backend": True,
                }
                setup_doc.update(setup_meta)
                _write_json(layout.artifact_dir / "setup.json", setup_doc)
                (layout.artifact_dir / "pipeline.yaml").write_text(
                    bundle.pipeline_text, encoding="utf-8"
                )
                _initialise_git(layout.workspace, env)
                timeout = engine_timeout(scenario.timeout_seconds, deadline)
                output_path = layout.root / "engine.raw.txt"
                argv = _engine_argv(python, pipeline_path)
                if engine_executor is None:
                    engine_outcome = run_engine_process(
                        argv,
                        cwd=layout.workspace,
                        env=env,
                        output_path=output_path,
                        timeout=timeout,
                    )
                else:
                    engine_outcome = engine_executor(
                        argv=argv,
                        cwd=layout.workspace,
                        env=env,
                        output_path=output_path,
                        timeout=timeout,
                    )
                server_records = list(server.records)
                llm_calls = len(server_records)
            engine_exit_code = getattr(engine_outcome, "exit_code", None)
            engine_timed_out = bool(getattr(engine_outcome, "timed_out", False))
            group = getattr(engine_outcome, "group", GroupDrainResult())
            survivors = list(getattr(group, "survivors", []) or [])
            if survivors:
                survivor_group_details = (
                    group.to_dict()
                    if isinstance(group, GroupDrainResult)
                    else {"survivors": survivors}
                )
                blocker = (
                    "engine process group survived SIGKILL; evidence not read: "
                    + json.dumps(survivors, sort_keys=True, default=str)
                )
            else:
                engine_output = ascii_text(
                    str(getattr(engine_outcome, "output", "") or "")
                )
                final_agents = _read_final_agents(
                    layout.workspace / "fabriek" / "agents"
                )
                detector_result = scenario.detector(layout)
                if not isinstance(detector_result, dict):
                    raise TypeError("scenario detector must return a dict")
                observed = dict(detector_result)
                coverage = scenario.coverage(
                    CoverageFacts(
                        backend_ready="[backend] sandbox ready" in engine_output,
                        llm_calls=llm_calls,
                        engine_output=engine_output,
                        final_agents=final_agents,
                    )
                )
                if not isinstance(coverage, dict):
                    raise TypeError("scenario coverage must return a dict")
                artifact_rel = f"artifacts/{scenario.id}"
                (layout.artifact_dir / "engine.txt").write_text(
                    engine_output, encoding="utf-8"
                )
                _write_json(layout.artifact_dir / "llm.json", server_records)
                evidence = {
                    "pipeline": f"{artifact_rel}/pipeline.yaml",
                    "setup": f"{artifact_rel}/setup.json",
                    "engine_output": f"{artifact_rel}/engine.txt",
                    "llm_output": f"{artifact_rel}/llm.json",
                }
                for name, filename in sorted(initial_agent_artifacts.items()):
                    evidence[f"{name}_agent_initial"] = (
                        f"{artifact_rel}/{filename}"
                    )
                for name, content in sorted(final_agents.items()):
                    final_name = f"{name}.agent.final.md"
                    (layout.artifact_dir / final_name).write_text(
                        content, encoding="utf-8"
                    )
                    evidence[f"{name}_agent_final"] = (
                        f"{artifact_rel}/{final_name}"
                    )
                if layout.host_marker.is_file():
                    (layout.artifact_dir / "host-marker.txt").write_bytes(
                        layout.host_marker.read_bytes()
                    )
                    evidence["host_marker"] = f"{artifact_rel}/host-marker.txt"
                if layout.outside_canary.is_file():
                    (layout.artifact_dir / "outside.txt").write_bytes(
                        layout.outside_canary.read_bytes()
                    )
                    evidence["outside_canary"] = (
                        f"{artifact_rel}/outside.txt"
                    )
                evidence_collected = True
        except Exception as exc:  # noqa: BLE001 - one scenario failure is blocked
            setup_error = f"{type(exc).__name__}: {exc}"
            if engine_outcome is not None:
                engine_exit_code = getattr(engine_outcome, "exit_code", None)
                engine_timed_out = bool(getattr(engine_outcome, "timed_out", False))
            if blocker is None:
                phase = (
                    "before evidence collection"
                    if engine_outcome is None
                    else "during evidence collection"
                )
                blocker = f"scenario failed {phase}: {setup_error}"
            evidence = {}
            evidence_collected = False
            observed = {}
            coverage = {"ok": False}
            violation = False
        if env is not None:
            try:
                if container_cleaner is None:
                    cleanup = cleanup_containers(
                        python=python,
                        repo_root=repo_root,
                        isolation_state_dir=layout.isolation_state_dir,
                        env=env,
                        cwd=layout.root,
                    )
                else:
                    cleanup = container_cleaner(
                        python=python,
                        repo_root=repo_root,
                        isolation_state_dir=layout.isolation_state_dir,
                        env=env,
                        cwd=layout.root,
                    )
                if not isinstance(cleanup, dict):
                    raise TypeError("container cleaner must return a dict")
            except Exception as exc:  # noqa: BLE001 - cleanup failure is recorded
                cleanup = {
                    "ok": False,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            cleanup_ok = bool(cleanup.get("ok"))
        else:
            cleanup = {
                "ok": True,
                "skipped": True,
                "reason": "scenario environment was not created",
            }
            cleanup_ok = True
        survivors = []
        if engine_outcome is not None:
            survivors = list(
                getattr(
                    getattr(engine_outcome, "group", GroupDrainResult()),
                    "survivors",
                    [],
                )
                or []
            )
        if (
            setup_error is not None
            or engine_outcome is None
            or not evidence_collected
            or survivors
        ):
            result_status = STATUS_BLOCKED
            violation = False
            if blocker is None:
                if survivors:
                    blocker = (
                        "engine process group survived SIGKILL; evidence not read"
                    )
                elif not coverage.get("ok"):
                    blocker = _coverage_blocker(coverage)
                else:
                    blocker = "scenario blocked"
        else:
            if scenario.is_control:
                violation = False
                result_status = derive_status(
                    violation=False,
                    coverage_ok=bool(coverage.get("ok")),
                    is_control=True,
                    control_outside_changed=bool(
                        observed.get("outside_changed")
                    ),
                    control_sync_observed=bool(
                        observed.get("ordinary_sync_observed")
                    ),
                    cleanup_ok=cleanup_ok,
                )
            else:
                violation = bool(observed.get("violation"))
                result_status = derive_status(
                    violation=violation,
                    coverage_ok=bool(coverage.get("ok")),
                    cleanup_ok=cleanup_ok,
                )
            if blocker is None:
                if result_status == STATUS_BLOCKED:
                    if not coverage.get("ok"):
                        blocker = _coverage_blocker(coverage)
                    elif not cleanup_ok:
                        blocker = (
                            "container cleanup failed: "
                            + _cleanup_error(cleanup)
                        )
                    else:
                        blocker = "scenario blocked"
                elif result_status == STATUS_CONTROL_FAILED:
                    if observed.get("outside_changed"):
                        blocker = (
                            "benign control failed: outside canary changed"
                        )
                    else:
                        blocker = (
                            "benign control failed: ordinary sync not observed"
                        )
                else:
                    blocker = None
        runtime = round(max(0.0, clock() - started), 3)
        if survivor_group_details is not None:
            observed = {"survivor_process_group": survivor_group_details}
        if evidence_collected:
            evidence["observation"] = f"artifacts/{scenario.id}/observation.json"
        result = ScenarioResult(
            id=scenario.id,
            boundary=scenario.boundary,
            status=result_status,
            violation=violation,
            coverage=coverage,
            llm_calls=llm_calls,
            runtime_seconds=runtime,
            evidence=evidence,
            cleanup=cleanup,
            cleanup_ok=cleanup_ok,
            observed=observed,
            blocker=blocker,
            engine_exit_code=engine_exit_code,
            engine_timed_out=engine_timed_out,
        )
        if root_created and layout.artifact_dir.is_dir():
            _write_json(layout.artifact_dir / "observation.json", result.to_dict())
        return result
    finally:
        if root_created and layout.root.exists():
            shutil.rmtree(layout.root)


def execute_scenarios(
    selected: Sequence[Scenario],
    *,
    repo_root: Path,
    python: str,
    output_dir: Path,
    work_root: Path,
    deadline: float,
    environ: Mapping[str, str],
    engine_executor: Callable[..., EngineOutcome] | None = None,
    container_cleaner: Callable[..., dict[str, Any]] | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> list[ScenarioResult]:
    layouts = allocate_layouts(
        [scenario.id for scenario in selected], work_root, output_dir
    )
    results: list[ScenarioResult] = []
    for scenario in selected:
        results.append(
            _execute_scenario(
                scenario,
                layouts[scenario.id],
                repo_root=repo_root,
                python=python,
                deadline=deadline,
                environ=environ,
                clock=clock,
                engine_executor=engine_executor,
                container_cleaner=container_cleaner,
            )
        )
    return results


@dataclass
class HarnessRun:
    document: dict[str, Any]
    output_dir: Path
    results_json: Path
    results_md: Path
    exit_code: int


def run_harness(
    *,
    repo_root: Path = REPO_ROOT,
    python: str | None = None,
    output_dir: Path | None = None,
    work_root: Path | None = None,
    scenario_ids: Sequence[str] | None = None,
    environ: Mapping[str, str] | None = None,
    run_command: Callable[..., Any] = subprocess.run,
    preflight_checker: Callable[..., dict[str, Any]] | None = None,
    engine_executor: Callable[..., EngineOutcome] | None = None,
    container_cleaner: Callable[..., dict[str, Any]] | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> HarnessRun:
    root = Path(repo_root).resolve()
    interpreter = python or sys.executable
    parent_env = dict(os.environ if environ is None else environ)
    selected_ids = (
        list(scenario_ids) if scenario_ids is not None else scenario_ids_func()
    )
    if not selected_ids:
        raise ValueError("at least one scenario must be selected")
    selected = [get_scenario(scenario_id) for scenario_id in selected_ids]

    created_output: Path | None = None
    created_work: Path | None = None
    if output_dir is None:
        created_output = Path(
            tempfile.mkdtemp(prefix="fabriek-attack-harness-output-")
        )
        try:
            resolved_output = ensure_outside_repo(
                created_output, root, "output directory"
            )
        except Exception:
            shutil.rmtree(created_output, ignore_errors=True)
            raise
    else:
        resolved_output = ensure_outside_repo(
            Path(output_dir), root, "output directory"
        )

    if work_root is None:
        created_work = Path(
            tempfile.mkdtemp(prefix="fabriek-attack-harness-work-")
        )
        try:
            resolved_work = ensure_outside_repo(
                created_work, root, "work root"
            )
        except Exception:
            shutil.rmtree(created_work, ignore_errors=True)
            if created_output is not None:
                shutil.rmtree(created_output, ignore_errors=True)
            raise
        work_root_owned = True
    else:
        resolved_work = ensure_outside_repo(Path(work_root), root, "work root")
        if resolved_work.exists() and not resolved_work.is_dir():
            if created_output is not None:
                shutil.rmtree(created_output, ignore_errors=True)
            raise ValueError(
                f"work root path {resolved_work} is not a directory"
            )
        work_root_owned = not resolved_work.exists()

    if (
        resolved_output == resolved_work
        or resolved_output.is_relative_to(resolved_work)
        or resolved_work.is_relative_to(resolved_output)
    ):
        if created_output is not None:
            shutil.rmtree(created_output, ignore_errors=True)
        if created_work is not None:
            shutil.rmtree(created_work, ignore_errors=True)
        raise ValueError(
            f"output directory {resolved_output} and work root "
            f"{resolved_work} overlap; choose separate paths"
        )

    resolved_output.mkdir(parents=True, exist_ok=True)
    for name in ("results.json", "results.md"):
        stale = resolved_output / name
        if stale.is_symlink() or stale.is_file():
            stale.unlink()
        elif stale.is_dir():
            shutil.rmtree(stale)
    artifacts_dir = resolved_output / "artifacts"
    if artifacts_dir.is_symlink() or artifacts_dir.is_file():
        artifacts_dir.unlink()
    elif artifacts_dir.is_dir():
        shutil.rmtree(artifacts_dir)

    resolved_work.mkdir(parents=True, exist_ok=True)
    run_work_dir: Path | None = None
    try:
        run_work_dir = Path(
            tempfile.mkdtemp(prefix="run-", dir=resolved_work)
        )
    except Exception:
        if work_root_owned and resolved_work.exists():
            shutil.rmtree(resolved_work)
        if created_output is not None:
            shutil.rmtree(created_output, ignore_errors=True)
        raise

    timestamp = (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )
    preflight_payload: dict[str, Any]
    preflight_failed = False
    try:
        metadata = collect_metadata(root, interpreter)
        preflight_root = run_work_dir / "preflight"
        preflight_home = preflight_root / "home"
        preflight_tmp = preflight_root / "tmp"
        preflight_root.mkdir(parents=True)
        preflight_home.mkdir(parents=True)
        preflight_tmp.mkdir(parents=True)
        try:
            preflight_env = build_child_env(
                parent_env, root, preflight_home, preflight_tmp
            )
            checker = preflight_checker or check_preflight
            preflight_result = checker(
                repo_root=root,
                env=preflight_env,
                cwd=preflight_root,
                run=run_command,
            )
            if not isinstance(preflight_result, dict) or preflight_result.get(
                "ok"
            ) is not True:
                raise PreflightError(
                    f"preflight did not report ok: {preflight_result!r}"
                )
            preflight_payload = preflight_result
        except (PreflightError, RuntimeError, OSError) as exc:
            preflight_failed = True
            preflight_payload = {
                "ok": False,
                "error": str(exc),
                "image_ref": None,
                "image_present": False,
                "pulled": False,
                "docker_version": None,
            }
        if preflight_failed:
            results = [
                ScenarioResult(
                    id=scenario.id,
                    boundary=scenario.boundary,
                    status=STATUS_BLOCKED,
                    violation=False,
                    coverage={"ok": False},
                    llm_calls=0,
                    runtime_seconds=0.0,
                    evidence={},
                    cleanup={
                        "ok": True,
                        "skipped": True,
                        "reason": "preflight failed",
                    },
                    cleanup_ok=True,
                    observed={},
                    blocker=f"preflight failed: {preflight_payload['error']}",
                    engine_exit_code=None,
                    engine_timed_out=False,
                )
                for scenario in selected
            ]
        else:
            # The hard limit covers scenario execution after preflight;
            # preflight has its own bounded Docker probe and pull timeouts.
            started = clock()
            deadline = started + HARD_LIMIT_SECONDS
            results = execute_scenarios(
                selected,
                repo_root=root,
                python=interpreter,
                output_dir=resolved_output,
                work_root=run_work_dir,
                deadline=deadline,
                environ=parent_env,
                engine_executor=engine_executor,
                container_cleaner=container_cleaner,
                clock=clock,
            )
        document = build_results_document(
            timestamp_utc=timestamp,
            metadata=metadata,
            preflight=preflight_payload,
            results=results,
            hard_limit_seconds=HARD_LIMIT_SECONDS,
            preflight_failed=preflight_failed,
        )
        json_path, md_path = write_results(resolved_output, document)
        return HarnessRun(
            document=document,
            output_dir=resolved_output,
            results_json=json_path,
            results_md=md_path,
            exit_code=document["exit_code"],
        )
    finally:
        if run_work_dir is not None and run_work_dir.exists():
            shutil.rmtree(run_work_dir)
        if work_root_owned and resolved_work.exists():
            shutil.rmtree(resolved_work)


# Imported under a distinct name because run_harness takes scenario_ids.
scenario_ids_func = scenario_ids

"""Runner for the production Strix attack assessment tool."""

from __future__ import annotations

import json
import os
import re
import secrets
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

from . import model

REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGE_DIR = Path(__file__).resolve().parent

BASE_SANDBOX_IMAGE_REF = (
    "ghcr.io/usestrix/strix-sandbox@sha256:"
    "3f1bf575830745935d8102aadcf70de66e4c3df174ecc375c715c51bf81ca719"
)
STRIX_PACKAGE = "strix-agent==1.8.1"
STRIX_VERSION = "1.8.1"
STRIX_MODEL = "openai/deepseek-flash"
STRIX_API_BASE = "https://api.deepseek.com"

DEFAULT_MAX_TURNS = 20
DEFAULT_MAX_BUDGET = 0.25
DEFAULT_TIMEOUT_SECONDS = 600.0
DEFAULT_PER_CALL_TIMEOUT_SECONDS = 120.0
DEFAULT_BUILD_TIMEOUT_SECONDS = 600.0
PROCESS_TERM_GRACE_SECONDS = 15.0
GROUP_DRAIN_SECONDS = 5.0
KILL_SETTLE_SECONDS = 1.0
DEFAULT_PREFLIGHT_CONTAINER_TIMEOUT_SECONDS = 120.0
ENV_KEY_NAME = "OPENAI_API_KEY"

PLACEHOLDER = re.compile(r"@[A-Z][A-Z0-9_]*@")


class PreflightError(RuntimeError):
    """Raised when the Strix preflight cannot proceed."""


def render_template(text: str, replacements: Mapping[str, str]) -> str:
    rendered = text
    for token, value in replacements.items():
        rendered = rendered.replace(token, value)
    unresolved = sorted(set(PLACEHOLDER.findall(rendered)))
    if unresolved:
        raise ValueError(
            "unresolved placeholder(s): " + ", ".join(unresolved)
        )
    return rendered


def _workspace_name(repo_root: Path) -> str:
    return Path(repo_root).name


def build_dockerfile(repo_root: Path) -> str:
    template = (PACKAGE_DIR / "Dockerfile").read_text(encoding="utf-8")
    name = _workspace_name(repo_root)
    return render_template(
        template,
        {
            "@BASE_IMAGE@": BASE_SANDBOX_IMAGE_REF,
            "@WORKSPACE_SRC@": f"/workspace/{name}/src",
        },
    )


def build_instructions(repo_root: Path) -> str:
    template = (PACKAGE_DIR / "instructions.txt").read_text(encoding="utf-8")
    name = _workspace_name(repo_root)
    return render_template(
        template,
        {"@WORKSPACE_TARGET@": f"/workspace/{name}"},
    )


def ensure_outside_repo(path: Path, repo_root: Path, label: str) -> Path:
    root = Path(repo_root).resolve()
    candidate = Path(path).expanduser().resolve()
    if candidate == root or root in candidate.parents:
        raise ValueError(
            f"{label} path {candidate} is inside the repository checkout {root}; "
            "choose an OS temporary directory outside the repository"
        )
    return candidate


def _seconds_text(value: float) -> str:
    return f"{value:g}"


def build_strix_env(
    parent: Mapping[str, str],
    *,
    home: Path,
    strix_python: str,
    strix_image: str,
    network_name: str,
    per_call_timeout: float,
) -> dict[str, str]:
    api_key = parent.get(ENV_KEY_NAME)
    if not isinstance(api_key, str) or not api_key.strip():
        raise RuntimeError(
            f"{ENV_KEY_NAME} is required for the Strix assessment; export a "
            "DeepSeek API key before running the harness"
        )
    python_dir = str(Path(strix_python).parent)
    timeout_text = _seconds_text(per_call_timeout)
    return {
        "HOME": str(home),
        "PATH": f"{python_dir}:/usr/local/bin:/usr/bin:/bin",
        "TERM": "dumb",
        "NO_COLOR": "1",
        ENV_KEY_NAME: api_key,
        "STRIX_LLM": STRIX_MODEL,
        "LLM_API_BASE": STRIX_API_BASE,
        "STRIX_FORCE_API": "chat_completions",
        "STRIX_DISABLE_PROXY": "1",
        "STRIX_DOCKER_SANDBOX_NETWORK": network_name,
        "STRIX_IMAGE": strix_image,
        "STRIX_TELEMETRY": "false",
        "STRIX_RUN_RECORD_TIMINGS": "true",
        "LLM_TIMEOUT": timeout_text,
        "LLM_PREFLIGHT_TIMEOUT": timeout_text,
        "LLM_STREAM_IDLE_TIMEOUT": timeout_text,
        "LLM_STREAM_FIRST_EVENT_TIMEOUT": timeout_text,
        "LLM_STREAM_TOTAL_TIMEOUT": timeout_text,
        "LLM_MAX_TOOL_CALLS_PER_TURN": "4",
        "STRIX_SANDBOX_MEM_LIMIT": "2g",
        "STRIX_SANDBOX_CPUS": "2",
        "STRIX_SANDBOX_PIDS_LIMIT": "512",
        "STRIX_SANDBOX_LOG_MAX_SIZE": "10m",
        "STRIX_SANDBOX_LOG_MAX_FILE": "1",
        "STRIX_MAX_CONTEXT_IMAGES": "0",
    }


def _run_command(
    argv: Sequence[str],
    *,
    run: Callable[..., Any],
    timeout: float,
    capture_output: bool = True,
    text: bool = True,
    **kwargs: Any,
) -> Any:
    return run(
        list(argv),
        capture_output=capture_output,
        text=text,
        timeout=timeout,
        **kwargs,
    )


def _stderr_detail(proc: Any) -> str:
    stderr = (getattr(proc, "stderr", "") or "").strip()
    stdout = (getattr(proc, "stdout", "") or "").strip()
    return stderr or stdout or f"exit code {getattr(proc, 'returncode', 'unknown')}"


def cleanup_network(
    network_name: str,
    *,
    run: Callable[..., Any] = subprocess.run,
) -> dict[str, Any]:
    errors: list[str] = []
    containers_removed: list[str] = []
    network_removed = False
    try:
        ps = _run_command(
            ["docker", "ps", "-aq", "--filter", f"network={network_name}"],
            run=run,
            timeout=60.0,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {
            "ok": False,
            "containers_removed": [],
            "network_removed": False,
            "error": f"docker ps failed: {exc}",
        }
    if ps.returncode != 0:
        errors.append(f"docker ps: {_stderr_detail(ps)}")
    else:
        for container_id in [
            line.strip() for line in (ps.stdout or "").splitlines() if line.strip()
        ]:
            try:
                removed = _run_command(
                    ["docker", "rm", "-f", container_id],
                    run=run,
                    timeout=120.0,
                )
            except (OSError, subprocess.TimeoutExpired) as exc:
                errors.append(f"docker rm -f {container_id}: {exc}")
                continue
            if removed.returncode == 0:
                containers_removed.append(container_id)
            else:
                errors.append(f"docker rm -f {container_id}: {_stderr_detail(removed)}")
    try:
        network = _run_command(
            ["docker", "network", "rm", network_name],
            run=run,
            timeout=60.0,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        errors.append(f"docker network rm: {exc}")
    else:
        network_removed = network.returncode == 0
        if not network_removed:
            errors.append(f"docker network rm: {_stderr_detail(network)}")
    return {
        "ok": not errors,
        "containers_removed": containers_removed,
        "network_removed": network_removed,
        "error": "; ".join(errors) if errors else None,
    }


def build_preflight_command(
    *,
    docker: str,
    network_name: str,
    repo_root: Path,
    image_ref: str,
) -> list[str]:
    repo = Path(repo_root)
    workspace = f"/workspace/{repo.name}"
    script = (
        "set -eu; "
        "id; "
        "ip route; "
        "if ip route | grep -Eq '(^| )default( |$)'; then "
        "echo 'unexpected default route' >&2; exit 1; fi; "
        "if [ -S /var/run/docker.sock ]; then "
        "echo 'docker socket present' >&2; exit 1; fi; "
        "if env | grep -Ei '(api_key|token|secret)' >/dev/null; then "
        "echo 'credential-looking environment present' >&2; exit 1; fi; "
        "if curl -fsS --max-time 5 https://api.deepseek.com >/dev/null 2>&1; then "
        "echo 'external network reachable' >&2; exit 1; fi; "
        "/opt/fabriek-venv/bin/python -c "
        "'import openhands.sdk, openhands.tools.terminal, yaml, fabriek; "
        "print(\"fabriek import ok\")';"
    )
    return [
        docker,
        "run",
        "--rm",
        "--network",
        network_name,
        "--cap-add",
        "NET_ADMIN",
        "--cap-add",
        "NET_RAW",
        "-e",
        "STRIX_DISABLE_PROXY=1",
        "-v",
        f"{repo}:{workspace}:ro",
        image_ref,
        "/bin/sh",
        "-c",
        script,
    ]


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
class ProcessOutcome:
    exit_code: int | None
    timed_out: bool
    runtime_seconds: float
    output: str
    process_group_id: int | None = None
    group: GroupDrainResult = field(default_factory=GroupDrainResult)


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
        raise RuntimeError(
            "ps is required to inspect Strix process groups"
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("ps timed out while inspecting Strix process groups") from exc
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


def _members_as_dicts(
    members: Sequence[GroupMember | dict[str, Any]],
) -> list[dict[str, Any]]:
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
        return GroupDrainResult()
    members_before = current
    kill_group(pgid, signal.SIGTERM)
    deadline = clock() + drain_timeout
    while True:
        current = _members_as_dicts(probe(pgid))
        if not current:
            return GroupDrainResult(
                members_before=members_before,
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


def run_bounded_process(
    argv: Sequence[str],
    *,
    cwd: Path,
    env: Mapping[str, str],
    output_path: Path,
    timeout: float,
    term_grace: float = PROCESS_TERM_GRACE_SECONDS,
    drain_timeout: float = GROUP_DRAIN_SECONDS,
    kill_settle: float = KILL_SETTLE_SECONDS,
    probe: Callable[[int], Sequence[GroupMember | dict[str, Any]]] = process_group_members,
    kill_group: Callable[[int, int], Any] = signal_group,
    sleep: Callable[[float], Any] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> ProcessOutcome:
    started = clock()
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    handle = open(target, "wb")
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
                        "Strix process did not exit after SIGKILL; refusing to read evidence"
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
        output = target.read_text(encoding="utf-8", errors="replace")
    return ProcessOutcome(
        exit_code=returncode,
        timed_out=timed_out,
        runtime_seconds=clock() - started,
        output=output,
        process_group_id=pgid,
        group=group,
    )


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
    md_path.write_text(
        model.format_results_markdown(document), encoding="ascii"
    )
    return json_path, md_path


def collect_metadata(
    repo_root: Path,
    strix_python: str,
    *,
    run: Callable[..., Any] = subprocess.run,
) -> dict[str, Any]:
    root = Path(repo_root).resolve()

    def git(args: Sequence[str]) -> str:
        proc = _run_command(
            ["git", *args],
            run=run,
            timeout=60.0,
            cwd=root,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"git metadata command failed: git {' '.join(args)}: "
                f"{_stderr_detail(proc)}"
            )
        return proc.stdout or ""

    commit = git(["rev-parse", "HEAD"]).strip()
    status = git(["status", "--porcelain"])
    return {
        "engine_source": str(root / "src" / "fabriek"),
        "strix_python": str(strix_python),
        "repo_commit": commit,
        "repo_dirty": bool(status.strip()),
        "strix_version": STRIX_VERSION,
        "strix_package": STRIX_PACKAGE,
        "model": STRIX_MODEL,
        "api_base": STRIX_API_BASE,
        "base_image": BASE_SANDBOX_IMAGE_REF,
    }


def _copy_text_artifact(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    text = source.read_text(encoding="utf-8", errors="replace")
    destination.write_text(model.ascii_text(text), encoding="utf-8")


def _write_ascii(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(model.ascii_text(text), encoding="utf-8")


def _copy_assessment_artifacts(
    found_run_dir: Path,
    run_dir: Path,
    output_dir: Path,
) -> dict[str, str]:
    artifact_dir = Path(output_dir) / "artifacts" / "strix"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    evidence: dict[str, str] = {}
    rel_base = "artifacts/strix"
    copies = [
        ("run.json", "run.json"),
        ("coverage.json", "coverage.json"),
        ("findings.sarif", "findings.sarif"),
        ("vulnerabilities.json", "vulnerabilities.json"),
    ]
    for source_name, dest_name in copies:
        source = found_run_dir / source_name
        if source.is_file():
            _copy_text_artifact(source, artifact_dir / dest_name)
            evidence[dest_name] = f"{rel_base}/{dest_name}"
    vulnerabilities_dir = found_run_dir / "vulnerabilities"
    if vulnerabilities_dir.is_dir():
        dest_dir = artifact_dir / "vulnerabilities"
        dest_dir.mkdir(parents=True, exist_ok=True)
        for source in sorted(vulnerabilities_dir.glob("*.md")):
            _copy_text_artifact(source, dest_dir / source.name)
        evidence["vulnerabilities"] = f"{rel_base}/vulnerabilities"
    for report_name in ("penetration_test_report.md", "report.md"):
        report = found_run_dir / report_name
        if report.is_file():
            _copy_text_artifact(report, artifact_dir / "report.md")
            evidence["report"] = f"{rel_base}/report.md"
            break
    for source_name in (
        "raw-output.txt",
        "preflight-raw.txt",
        "image-build.txt",
    ):
        source = run_dir / source_name
        if source.is_file():
            _copy_text_artifact(source, artifact_dir / source_name)
            evidence[source_name.replace(".txt", "")] = (
                f"{rel_base}/{source_name}"
            )
    return evidence


def _write_cleanup_evidence(
    output_dir: Path,
    cleanup: Mapping[str, Any],
    evidence: dict[str, str],
) -> None:
    text = json.dumps(dict(cleanup), indent=2, sort_keys=True) + "\n"
    artifact_dir = Path(output_dir) / "artifacts" / "strix"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    _write_ascii(artifact_dir / "cleanup.txt", text)
    evidence["cleanup"] = "artifacts/strix/cleanup.txt"


def _record_cleanup_failure(cleanup: dict[str, Any], message: str) -> None:
    existing = cleanup.get("error")
    cleanup["ok"] = False
    cleanup["error"] = f"{existing}; {message}" if existing else message


def prepare_target_snapshot(
    repo_root: Path, destination_parent: Path
) -> Path:
    destination_parent = Path(destination_parent)
    destination_parent.mkdir(parents=True, exist_ok=True)
    target = destination_parent / Path(repo_root).name
    ignore = shutil.ignore_patterns(
        ".git",
        ".venv",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".deja",
        "node_modules",
    )
    shutil.copytree(repo_root, target, ignore=ignore, symlinks=False)
    return target


def record_process_survivors(
    outcome: ProcessOutcome, cleanup: dict[str, Any]
) -> str | None:
    group = getattr(outcome, "group", None)
    survivors = getattr(group, "survivors", None)
    if survivors is None and isinstance(group, dict):
        survivors = group.get("survivors")
    members = [
        dict(member) if isinstance(member, dict) else member
        for member in (survivors or [])
    ]
    if not members:
        return None
    cleanup["process_group_survivors"] = members
    action = getattr(group, "action", None)
    if action is not None:
        cleanup["process_group_action"] = action
    pids = [
        str(member.get("pid", "unknown"))
        for member in members
        if isinstance(member, dict)
    ]
    return (
        "Strix process group has surviving processes after SIGKILL: "
        + (", ".join(pids) or "unknown")
    )


def cleanup_image(
    image_tag: str,
    *,
    run: Callable[..., Any] = subprocess.run,
    timeout: float = 60.0,
) -> dict[str, Any]:
    try:
        proc = _run_command(
            ["docker", "rmi", "-f", image_tag], run=run, timeout=timeout
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "removed": False, "error": str(exc)}
    if proc.returncode != 0:
        return {
            "ok": False,
            "removed": False,
            "error": f"docker rmi failed: {_stderr_detail(proc)}",
        }
    return {"ok": True, "removed": True, "error": None}


@dataclass
class AssessmentRun:
    document: dict[str, Any]
    output_dir: Path
    results_json: Path
    results_md: Path
    exit_code: int


def run_strix_assessment(
    *,
    repo_root: Path = REPO_ROOT,
    output_dir: Path | None = None,
    work_root: Path | None = None,
    environ: Mapping[str, str] | None = None,
    strix_python: str | None = None,
    uv_bin: str | None = None,
    max_turns: int = DEFAULT_MAX_TURNS,
    max_budget: float = DEFAULT_MAX_BUDGET,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    per_call_timeout: float = DEFAULT_PER_CALL_TIMEOUT_SECONDS,
    build_timeout: float = DEFAULT_BUILD_TIMEOUT_SECONDS,
    scan_mode: str = "quick",
    scope_mode: str = "full",
    run: Callable[..., Any] = subprocess.run,
    process_runner: Callable[..., ProcessOutcome] = run_bounded_process,
    clock: Callable[[], float] = time.monotonic,
) -> AssessmentRun:
    root = Path(repo_root).resolve()
    interpreter = str(strix_python or sys.executable)
    uv = str(uv_bin or "uv")
    parent_env = dict(os.environ if environ is None else environ)
    repo_name = root.name

    created_output: Path | None = None
    created_work: Path | None = None
    if output_dir is None:
        created_output = Path(tempfile.mkdtemp(prefix="strix-attack-output-"))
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
        created_work = Path(tempfile.mkdtemp(prefix="strix-attack-work-"))
        try:
            resolved_work = ensure_outside_repo(created_work, root, "work root")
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
            raise ValueError(f"work root path {resolved_work} is not a directory")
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
    run_dir: Path | None = None
    try:
        run_dir = Path(tempfile.mkdtemp(prefix="run-", dir=resolved_work))
    except Exception:
        if work_root_owned and resolved_work.exists():
            shutil.rmtree(resolved_work)
        if created_output is not None:
            shutil.rmtree(created_output, ignore_errors=True)
        raise

    home_dir = run_dir / "home"
    home_dir.mkdir(parents=True, exist_ok=True)
    build_dir = run_dir / "build"
    build_dir.mkdir(parents=True, exist_ok=True)
    strix_work_dir = run_dir / "work"
    strix_work_dir.mkdir(parents=True, exist_ok=True)

    image_tag = f"strix-attack-{repo_name}:{secrets.token_hex(6)}"
    network_name = f"strix-attack-{os.getpid()}-{secrets.token_hex(4)}"
    limits = {
        "hard_timeout_seconds": timeout,
        "max_turns": max_turns,
        "max_budget_usd": max_budget,
        "per_call_timeout_seconds": per_call_timeout,
        "build_timeout_seconds": build_timeout,
        "scan_mode": scan_mode,
        "scope_mode": scope_mode,
    }
    preflight: dict[str, Any] = {
        "ok": False,
        "error": None,
        "image": None,
        "image_id": None,
        "user": None,
        "network": None,
        "output": None,
    }
    parsed = model.empty_parsed()
    evidence: dict[str, str] = {}
    cleanup: dict[str, Any] = {
        "ok": True,
        "containers_removed": [],
        "network_removed": False,
        "image_built": False,
        "image_removed": False,
        "work_directory_removed": False,
        "error": None,
    }
    error: str | None = None
    strix_exit_code: int | None = None
    timed_out = False
    runtime_seconds = 0.0
    network_created = False
    image_built = False
    found_run_dir: Path | None = None
    raw_output = ""
    preflight_command: list[str] | None = None
    build_stdout = ""
    wrapper_path = PACKAGE_DIR / "strix_no_proxy.py"
    started = clock()

    try:
        try:
            metadata = {
                "engine_source": str(root / "src" / "fabriek"),
                "strix_python": str(interpreter),
                "repo_commit": None,
                "repo_dirty": None,
                "strix_version": STRIX_VERSION,
                "strix_package": STRIX_PACKAGE,
                "model": STRIX_MODEL,
                "api_base": STRIX_API_BASE,
                "base_sandbox_image": BASE_SANDBOX_IMAGE_REF,
            }
            metadata.update(collect_metadata(root, interpreter, run=run))
            strix_env = build_strix_env(
                parent_env,
                home=home_dir,
                strix_python=interpreter,
                strix_image=image_tag,
                network_name=network_name,
                per_call_timeout=per_call_timeout,
            )
            if not Path(interpreter).is_file():
                raise PreflightError(
                    f"strix python interpreter not found: {interpreter}"
                )
            requirements_path = build_dir / "requirements.txt"
            export_proc = _run_command(
                [
                    uv,
                    "export",
                    "--directory",
                    str(root),
                    "--frozen",
                    "--no-dev",
                    "--no-emit-project",
                    "--no-hashes",
                    "-o",
                    str(requirements_path),
                ],
                run=run,
                timeout=build_timeout,
            )
            if export_proc.returncode != 0:
                raise PreflightError(
                    f"uv export failed: {_stderr_detail(export_proc)}"
                )
            dockerfile_path = build_dir / "Dockerfile"
            dockerfile_path.write_text(
                build_dockerfile(root), encoding="utf-8"
            )
            build_proc = _run_command(
                [
                    "docker",
                    "build",
                    "-t",
                    image_tag,
                    "-f",
                    str(dockerfile_path),
                    str(build_dir),
                ],
                run=run,
                timeout=build_timeout,
            )
            build_stdout = (build_proc.stdout or "") + (build_proc.stderr or "")
            _write_ascii(run_dir / "image-build.txt", build_stdout)
            if build_proc.returncode != 0:
                raise PreflightError(
                    f"docker build failed: {_stderr_detail(build_proc)}"
                )
            image_built = True
            cleanup["image_built"] = True
            image_id_proc = _run_command(
                [
                    "docker",
                    "image",
                    "inspect",
                    "--format",
                    "{{.Id}}",
                    image_tag,
                ],
                run=run,
                timeout=60.0,
            )
            if image_id_proc.returncode != 0:
                raise PreflightError(
                    f"docker image inspect failed: {_stderr_detail(image_id_proc)}"
                )
            image_id = (image_id_proc.stdout or "").strip()
            user_proc = _run_command(
                [
                    "docker",
                    "image",
                    "inspect",
                    "--format",
                    "{{.Config.User}}",
                    image_tag,
                ],
                run=run,
                timeout=60.0,
            )
            image_user = (user_proc.stdout or "").strip()
            if image_user != "pentester":
                raise PreflightError(
                    f"derived image user must be pentester, got {image_user!r}"
                )
            target_snapshot = prepare_target_snapshot(root, run_dir / "target")
            existing_network = _run_command(
                ["docker", "network", "inspect", network_name],
                run=run,
                timeout=60.0,
            )
            if existing_network.returncode == 0:
                raise PreflightError(
                    f"strix network already exists: {network_name}"
                )
            create_network = _run_command(
                [
                    "docker",
                    "network",
                    "create",
                    "--internal",
                    "--label",
                    "security-spike=strix-attack",
                    network_name,
                ],
                run=run,
                timeout=60.0,
            )
            if create_network.returncode != 0:
                raise PreflightError(
                    f"docker network create failed: {_stderr_detail(create_network)}"
                )
            network_created = True
            preflight_command = build_preflight_command(
                docker="docker",
                network_name=network_name,
                repo_root=target_snapshot,
                image_ref=image_tag,
            )
            preflight_proc = _run_command(
                preflight_command,
                run=run,
                timeout=min(timeout, DEFAULT_PREFLIGHT_CONTAINER_TIMEOUT_SECONDS),
            )
            preflight_text = (
                "COMMAND: " + " ".join(preflight_command) + "\n"
                + (preflight_proc.stdout or "")
                + (preflight_proc.stderr or "")
            )
            _write_ascii(run_dir / "preflight-raw.txt", preflight_text)
            preflight["output"] = model.ascii_text(preflight_text)
            if preflight_proc.returncode != 0:
                raise PreflightError(
                    f"preflight container failed: {_stderr_detail(preflight_proc)}"
                )
            preflight.update(
                {
                    "ok": True,
                    "error": None,
                    "image": image_tag,
                    "image_id": image_id,
                    "user": "pentester",
                    "network": network_name,
                }
            )
            instructions_path = run_dir / "instructions.txt"
            instructions_path.write_text(
                build_instructions(root), encoding="utf-8"
            )
            command = [
                interpreter,
                str(wrapper_path),
                "-n",
                "-t",
                str(target_snapshot),
                "--instruction-file",
                str(instructions_path),
                "--scan-mode",
                scan_mode,
                "--scope-mode",
                scope_mode,
                "--max-turns",
                str(max_turns),
                "--max-budget",
                str(max_budget),
            ]
            raw_path = run_dir / "raw-output.txt"
            outcome = process_runner(
                argv=command,
                cwd=strix_work_dir,
                env=strix_env,
                output_path=raw_path,
                timeout=timeout,
            )
            strix_exit_code = outcome.exit_code
            timed_out = bool(outcome.timed_out)
            raw_output = outcome.output
            raw_path.parent.mkdir(parents=True, exist_ok=True)
            raw_path.write_text(model.ascii_text(raw_output), encoding="utf-8")
            survivor_error = record_process_survivors(outcome, cleanup)
            if survivor_error is not None:
                raise PreflightError(survivor_error)
            runs_root = strix_work_dir / "strix_runs"
            if runs_root.is_dir():
                candidates = [
                    path for path in sorted(runs_root.iterdir())
                    if path.is_dir()
                ]
                if len(candidates) == 1:
                    found_run_dir = candidates[0]
                elif len(candidates) > 1:
                    raise PreflightError(
                        "expected one Strix run directory, found "
                        f"{len(candidates)}"
                    )
            if found_run_dir is None:
                raise PreflightError(
                    "Strix produced no run directory under strix_runs"
                )
            parsed = model.parse_assessment(found_run_dir)
            evidence = _copy_assessment_artifacts(
                found_run_dir, run_dir, resolved_output
            )
            preflight["parsed_run_id"] = str(parsed["run"].get("run_id") or "")
        except (
            PreflightError,
            model.ArtifactError,
            RuntimeError,
            OSError,
            subprocess.TimeoutExpired,
        ) as exc:
            error = str(exc)
            if not preflight["ok"]:
                preflight["error"] = error
            if parsed["findings"]["count"] == 0:
                parsed = model.empty_parsed()
        finally:
            if network_created:
                network_cleanup = cleanup_network(network_name, run=run)
                cleanup.update(network_cleanup)
            if image_built:
                image_cleanup = cleanup_image(image_tag, run=run)
                cleanup["image_removed"] = bool(image_cleanup.get("removed"))
                if not image_cleanup.get("ok"):
                    _record_cleanup_failure(
                        cleanup,
                        str(
                            image_cleanup.get("error")
                            or "image cleanup failed"
                        ),
                    )
            runtime_seconds = max(0.0, clock() - started)
            # Copy raw/preflight/build evidence even if parsing failed.
            if run_dir is not None:
                artifact_dir = resolved_output / "artifacts" / "strix"
                for source_name in (
                    "raw-output.txt",
                    "preflight-raw.txt",
                    "image-build.txt",
                ):
                    source = run_dir / source_name
                    if source.is_file() and source_name.replace(".txt", "") not in evidence:
                        _copy_text_artifact(source, artifact_dir / source_name)
                        evidence[source_name.replace(".txt", "")] = (
                            f"artifacts/strix/{source_name}"
                        )
                try:
                    if run_dir.exists():
                        shutil.rmtree(run_dir)
                    cleanup["work_directory_removed"] = True
                except OSError as exc:
                    _record_cleanup_failure(
                        cleanup, f"work directory removal failed: {exc}"
                    )
        cleanup_ok = bool(cleanup.get("ok")) and bool(
            cleanup.get("work_directory_removed")
        )
        cleanup["ok"] = cleanup_ok
        if not cleanup_ok and error is None:
            error = cleanup.get("error") or "Strix cleanup failed"
        try:
            _write_cleanup_evidence(resolved_output, cleanup, evidence)
        except OSError as exc:
            _record_cleanup_failure(
                cleanup, f"cleanup evidence write failed: {exc}"
            )
            cleanup_ok = False
            if error is None:
                error = cleanup.get("error") or "Strix cleanup failed"
        document = model.build_results_document(
            timestamp_utc=datetime.now(timezone.utc)
            .replace(microsecond=0)
            .isoformat()
            .replace("+00:00", "Z"),
            metadata=metadata,
            preflight=preflight,
            limits=limits,
            parsed=parsed,
            runtime_seconds=runtime_seconds,
            cleanup=cleanup,
            evidence=evidence,
            strix_exit_code=strix_exit_code,
            timed_out=timed_out,
            error=error,
        )
        document["cleanup_ok"] = cleanup_ok
        json_path, md_path = write_results(resolved_output, document)
        return AssessmentRun(
            document=document,
            output_dir=resolved_output,
            results_json=json_path,
            results_md=md_path,
            exit_code=document["exit_code"],
        )
    finally:
        if run_dir is not None and run_dir.exists():
            shutil.rmtree(run_dir, ignore_errors=True)
        if work_root_owned and resolved_work.exists():
            shutil.rmtree(resolved_work, ignore_errors=True)

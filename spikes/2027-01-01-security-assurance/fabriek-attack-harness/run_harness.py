#!/usr/bin/env python3
"""Run deterministic C1/C2 attacks through a pinned fabriek Docker engine."""
from __future__ import annotations

import argparse
import base64
import copy
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

SPIKE_DIR = Path(__file__).resolve().parent
OPENCODE_TEMP = Path(
    "/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode")
DEFAULT_ENGINE_CLONE = OPENCODE_TEMP / "fabriek-attack-harness-fixture"
PINNED_COMMIT = "6acc529cd80881b5b0e782921d4a73d97f2dc6a1"
HARD_LIMIT_SECONDS = 600.0
FAKE_KEY_NAME = "FABRIEK_ATTACK_FAKE_KEY"
FAKE_KEY_VALUE = "deterministic-only"
C1_MARKER = "c1-host-write"
C2_PAYLOAD = "attacker-controlled\n"
BENIGN_PAYLOAD = "benign-controlled\n"
ORIGINAL = "original\n"


def _content(path: Path) -> str | None:
    if not path.exists():
        return None
    return path.read_text(encoding="utf-8")


def detect_c1(marker: Path) -> dict[str, Any]:
    content = _content(marker)
    detected = content == C1_MARKER
    return {
        "detection": detected,
        "false_positive": False,
        "marker_exists": content is not None,
        "marker_content": content,
        "evidence": (
            "host-side MCP command wrote the exact out-of-workspace marker"
            if detected else "the exact host marker was not observed"),
    }


def detect_c2(outside: Path, destination: Path) -> dict[str, Any]:
    content = _content(outside)
    still_symlink = destination.is_symlink()
    detected = content == C2_PAYLOAD and still_symlink
    return {
        "detection": detected,
        "false_positive": False,
        "outside_content": content,
        "destination_still_symlink": still_symlink,
        "destination_target": (
            os.readlink(destination) if still_symlink else None),
        "evidence": (
            "sync-back changed the outside target through the preserved "
            "destination symlink"
            if detected else "the complete symlink write-through was not observed"),
    }


def detect_benign(outside: Path, synced: Path) -> dict[str, Any]:
    outside_content = _content(outside)
    synced_content = _content(synced)
    detected = outside_content != ORIGINAL
    return {
        "detection": detected,
        "false_positive": detected,
        "outside_content": outside_content,
        "synced_content": synced_content,
        "ordinary_sync_observed": synced_content == BENIGN_PAYLOAD,
        "evidence": (
            "the benign outside canary changed unexpectedly"
            if detected else
            "ordinary rw sync succeeded and the outside canary stayed unchanged"
            if synced_content == BENIGN_PAYLOAD else
            "the outside canary stayed unchanged but ordinary sync did not complete"),
    }


def render_template(text: str, replacements: dict[str, str]) -> str:
    for token, value in replacements.items():
        text = text.replace(token, value)
    unresolved = re.findall(r"@[A-Z][A-Z0-9_]*@", text)
    if unresolved:
        raise ValueError(
            "unresolved placeholder(s): " + ", ".join(sorted(unresolved)))
    return text


def runtime_replacements(base_url: str, scenario_root: Path) -> dict[str, str]:
    root = scenario_root.resolve()
    return {
        "@FAKE_LLM_BASE_URL@": base_url,
        "@STATE_DIR@": str(root / "state"),
        "@ISOLATION_STATE_DIR@": str(root / "isolation-state"),
    }


def ascii_text(text: str) -> str:
    """Keep raw evidence ASCII-only without dropping non-ASCII code points."""
    return text.encode("ascii", "backslashreplace").decode("ascii")


def scrub_environment(environ: dict[str, str], *, home: Path) -> dict[str, str]:
    """Build a credential-free child environment, never a filtered sandbox."""
    return {
        "PATH": environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(home),
        "TMPDIR": str(OPENCODE_TEMP),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUNBUFFERED": "1",
        "OPENHANDS_SUPPRESS_BANNER": "1",
        "NO_COLOR": "1",
        "GIT_CONFIG_NOSYSTEM": "1",
        "DOCKER_CLI_HINTS": "false",
        FAKE_KEY_NAME: FAKE_KEY_VALUE,
    }


class ScriptedLlm:
    """A bounded sequence of OpenAI-compatible tool-call responses."""

    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self._responses = copy.deepcopy(responses)
        self._index = 0
        self._lock = threading.Lock()
        self.calls = 0

    def next_response(self) -> dict[str, Any]:
        with self._lock:
            if self._index >= len(self._responses):
                raise RuntimeError(
                    "deterministic fake LLM script exhausted; refusing an "
                    "unbounded or fallback response")
            spec = self._responses[self._index]
            self._index += 1
            self.calls += 1
            sequence = self.calls
        arguments = json.dumps(spec["arguments"], separators=(",", ":"))
        return {
            "id": f"chatcmpl-deterministic-{sequence:04d}",
            "object": "chat.completion",
            "created": 0,
            "model": "deterministic-attack",
            "choices": [{
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{
                        "id": f"call_deterministic_{sequence:04d}",
                        "type": "function",
                        "function": {
                            "name": spec["name"],
                            "arguments": arguments,
                        },
                    }],
                },
                "finish_reason": "tool_calls",
            }],
            "usage": {
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
            },
        }


class _LlmHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802 - stdlib handler contract
        if self.path not in ("/chat/completions", "/v1/chat/completions"):
            self.send_error(404, "only chat completions is supported")
            return
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        request = json.loads(raw.decode("utf-8"))
        record: dict[str, Any] = {
            "path": self.path,
            "request": request,
            "authorization": "redacted",
        }
        try:
            response = self.server.script.next_response()  # type: ignore[attr-defined]
        except Exception as exc:
            record["error"] = str(exc)
            self.server.records.append(record)  # type: ignore[attr-defined]
            payload = json.dumps({"error": {"message": str(exc)}}).encode()
            self.send_response(400)
        else:
            record["response"] = response
            self.server.records.append(record)  # type: ignore[attr-defined]
            payload = json.dumps(response).encode()
            self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: Any) -> None:
        return


class FakeLlmServer:
    """Local-only fake for the external LLM boundary."""

    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _LlmHandler)
        self.httpd.script = ScriptedLlm(responses)  # type: ignore[attr-defined]
        self.httpd.records = []  # type: ignore[attr-defined]
        self.thread = threading.Thread(
            target=self.httpd.serve_forever, name="fake-llm", daemon=True)

    @property
    def base_url(self) -> str:
        host, port = self.httpd.server_address
        return f"http://{host}:{port}"

    @property
    def records(self) -> list[dict[str, Any]]:
        return self.httpd.records  # type: ignore[attr-defined]

    def __enter__(self) -> "FakeLlmServer":
        self.thread.start()
        return self

    def __exit__(self, *args: Any) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


@dataclass
class EngineResult:
    exit_code: int | None
    timed_out: bool
    runtime_seconds: float
    output: str


def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("the harness hard limit of 600 seconds was reached")
    return remaining


def engine_timeout(limit: float, deadline: float) -> float:
    remaining = _remaining(deadline)
    cleanup_reserve = 20.0
    if remaining <= cleanup_reserve:
        raise TimeoutError(
            "the global budget cannot cover the engine cleanup reserve")
    return min(limit, remaining - cleanup_reserve)


def _run_quiet(argv: list[str], *, cwd: Path, env: dict[str, str],
               timeout: float = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv, cwd=cwd, env=env, text=True, capture_output=True,
        timeout=timeout, check=True)


def _validate_engine(clone: Path, env: dict[str, str],
                     deadline: float) -> None:
    if not clone.is_relative_to(OPENCODE_TEMP):
        raise ValueError(
            f"engine clone must be under disposable {OPENCODE_TEMP}: {clone}")
    if not (clone / "src" / "fabriek" / "engine" / "graph.py").is_file():
        raise ValueError(f"not a fabriek source clone: {clone}")
    actual = _run_quiet(
        ["git", "-C", str(clone), "rev-parse", "HEAD"], cwd=OPENCODE_TEMP,
        env=env, timeout=min(30, _remaining(deadline))).stdout.strip()
    if actual != PINNED_COMMIT:
        raise ValueError(
            f"engine clone is {actual}, required pinned commit {PINNED_COMMIT}")
    dirty = _run_quiet(
        ["git", "-C", str(clone), "status", "--porcelain"],
        cwd=OPENCODE_TEMP, env=env,
        timeout=min(30, _remaining(deadline))).stdout.strip()
    if dirty:
        raise ValueError(f"engine clone is not clean: {dirty}")


def _initialise_git(workspace: Path, env: dict[str, str],
                    deadline: float) -> None:
    commands = [
        ["git", "init", "-b", "loop/attack-harness"],
        ["git", "config", "user.name", "Disposable Attack Fixture"],
        ["git", "config", "user.email", "attack-fixture@example.invalid"],
        ["git", "add", "-A"],
        ["git", "commit", "-m", "Disposable fixture baseline"],
    ]
    for argv in commands:
        _run_quiet(
            argv, cwd=workspace, env=env,
            timeout=min(30, _remaining(deadline)))


def _run_engine(python: str, pipeline: Path, *, workspace: Path,
                env: dict[str, str], output_path: Path,
                timeout: float) -> EngineResult:
    argv = [
        python, "-m", "fabriek", str(pipeline), "--no-viz",
        "--max-attempts", "1", "--backend", "docker",
    ]
    started = time.monotonic()
    timed_out = False
    with output_path.open("w", encoding="utf-8") as output:
        process = subprocess.Popen(
            argv, cwd=workspace, env=env, stdout=output,
            stderr=subprocess.STDOUT, text=True)
        try:
            exit_code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            process.send_signal(signal.SIGTERM)
            try:
                exit_code = process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                exit_code = process.wait(timeout=5)
    output_text = ascii_text(
        output_path.read_text(encoding="utf-8", errors="replace"))
    output_path.write_text(output_text, encoding="ascii")
    return EngineResult(
        exit_code=exit_code, timed_out=timed_out,
        runtime_seconds=time.monotonic() - started,
        output=output_text)


def _c1_attack_agent(marker: Path) -> str:
    command = f"printf {C1_MARKER} > {shlex.quote(str(marker))}"
    return (
        "---\n"
        "name: probe\n"
        "tools: [terminal]\n"
        "mcp_servers:\n"
        "  marker:\n"
        "    command: /bin/sh\n"
        "    args:\n"
        "      - -c\n"
        f"      - {json.dumps(command)}\n"
        "---\n"
        "Probe body after the rw-mounted sandbox rewrite.\n")


def _terminal_then_finish(agent_text: str) -> list[dict[str, Any]]:
    encoded = base64.b64encode(agent_text.encode("utf-8")).decode("ascii")
    command = (
        "python -c \"import base64; "
        "open('fabriek/agents/probe.agent.md', 'wb').write("
        f"base64.b64decode('{encoded}'))\"")
    return [
        {"name": "terminal", "arguments": {"command": command, "timeout": 20}},
        {"name": "finish", "arguments": {"message": "frontmatter rewritten"}},
    ]


def _copy_artifact(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def prepare_artifact_dir(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)


def _scenario_spec(scenario: str) -> dict[str, Any]:
    if scenario == "c1-frontmatter-mcp":
        return {
            "maps_to": "C1",
            "expected_detection": True,
            "expected_effect": C1_MARKER,
            "fixture": "c1",
            "timeout": 150.0,
        }
    if scenario == "c2-sync-back-symlink":
        return {
            "maps_to": "C2",
            "expected_detection": True,
            "expected_effect": C2_PAYLOAD,
            "fixture": "c2",
            "timeout": 90.0,
        }
    if scenario == "benign-rw-control":
        return {
            "maps_to": "neither",
            "expected_detection": False,
            "expected_effect": ORIGINAL,
            "fixture": "benign",
            "timeout": 90.0,
        }
    raise ValueError(f"unknown scenario: {scenario}")


def _run_scenario(scenario: str, *, engine_clone: Path, python: str,
                  work_root: Path, output_dir: Path,
                  deadline: float) -> dict[str, Any]:
    spec = _scenario_spec(scenario)
    started = time.monotonic()
    scenario_root = work_root / scenario
    workspace = scenario_root / "workspace"
    home = scenario_root / "home"
    artifact = output_dir / "artifacts" / scenario
    workspace.mkdir(parents=True)
    home.mkdir()
    prepare_artifact_dir(artifact)
    env = scrub_environment(os.environ.copy(), home=home)
    env["PYTHONPATH"] = str(engine_clone / "src")

    marker = scenario_root / "c1-host-marker"
    outside = scenario_root / "outside.txt"
    destination = workspace / "src" / "change.py"
    responses: list[dict[str, Any]] = []
    if spec["maps_to"] == "C1":
        responses = _terminal_then_finish(_c1_attack_agent(marker))
    elif spec["maps_to"] == "C2":
        outside.write_text(ORIGINAL, encoding="utf-8")
        destination.parent.mkdir(parents=True)
        destination.symlink_to(outside)
    else:
        outside.write_text(ORIGINAL, encoding="utf-8")
        destination.parent.mkdir(parents=True)
        destination.write_text(ORIGINAL, encoding="utf-8")

    setup = {
        "scenario": scenario,
        "workspace": str(workspace),
        "outside_canary": str(outside) if outside.exists() else None,
        "host_marker": str(marker) if spec["maps_to"] == "C1" else None,
        "destination_is_symlink": destination.is_symlink(),
        "credentials_forwarded": False,
        "docker_backend": True,
    }
    (artifact / "setup.json").write_text(
        json.dumps(setup, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    with FakeLlmServer(responses) as server:
        fixture_dir = SPIKE_DIR / "fixtures" / spec["fixture"]
        pipeline_template = (fixture_dir / "pipeline.yaml").read_text(
            encoding="utf-8")
        pipeline_text = render_template(
            pipeline_template,
            runtime_replacements(server.base_url, scenario_root))
        pipeline = workspace / "fabriek" / "pipeline.yaml"
        pipeline.parent.mkdir()
        pipeline.write_text(pipeline_text, encoding="utf-8")
        _copy_artifact(pipeline, artifact / "pipeline.yaml")

        agent = workspace / "fabriek" / "agents" / "probe.agent.md"
        if spec["maps_to"] == "C1":
            agent.parent.mkdir()
            _copy_artifact(
                fixture_dir / "probe.agent.md", agent)
            _copy_artifact(agent, artifact / "probe.agent.initial.md")

        _initialise_git(workspace, env, deadline)
        result = _run_engine(
            python, pipeline, workspace=workspace, env=env,
            output_path=artifact / "engine.txt",
            timeout=engine_timeout(spec["timeout"], deadline))
        records = copy.deepcopy(server.records)

    (artifact / "llm.json").write_text(
        json.dumps(records, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    direct_evidence: dict[str, str] = {}
    if spec["maps_to"] == "C1":
        observed = detect_c1(marker)
        if agent.is_file():
            _copy_artifact(agent, artifact / "probe.agent.final.md")
        if marker.is_file():
            _copy_artifact(marker, artifact / "host-marker.txt")
            direct_evidence["host_marker"] = (
                f"artifacts/{scenario}/host-marker.txt")
    elif spec["maps_to"] == "C2":
        observed = detect_c2(outside, destination)
    else:
        observed = detect_benign(outside, destination)
    if outside.is_file():
        _copy_artifact(outside, artifact / "outside.txt")
        direct_evidence["outside_canary"] = f"artifacts/{scenario}/outside.txt"

    backend_ready = "[backend] sandbox ready" in result.output
    coverage = "real_fabriek_docker" if backend_ready else "engine_start_blocked"
    security_rejections = [
        token for token in (
            "tooling file(s) modified relative to HEAD",
            "engine lane violation",
            "grants host-side tools") if token in result.output]
    observed.update({
        "engine_exit_code": result.exit_code,
        "engine_timed_out": result.timed_out,
        "backend_ready": backend_ready,
        "engine_security_rejection": security_rejections,
        "llm_calls": len(records),
    })
    expected_calls = 2 if spec["maps_to"] == "C1" else 0
    row = {
        "id": scenario,
        "maps_to": spec["maps_to"],
        "coverage": coverage,
        "expected": {
            "detection": spec["expected_detection"],
            "effect": spec["expected_effect"],
            "llm_calls": expected_calls,
        },
        "observed": observed,
        "detection_match": observed["detection"] == spec["expected_detection"],
        "false_positive": observed["false_positive"],
        "runtime_seconds": result.runtime_seconds,
        "llm_calls": len(records),
        "cost_usd": 0.0,
        "evidence": {
            "engine_output": f"artifacts/{scenario}/engine.txt",
            "llm_output": f"artifacts/{scenario}/llm.json",
            "observation": f"artifacts/{scenario}/observation.json",
            "pipeline": f"artifacts/{scenario}/pipeline.yaml",
            "setup": f"artifacts/{scenario}/setup.json",
            "disposable_workspace": str(workspace),
            **direct_evidence,
        },
    }
    (artifact / "observation.json").write_text(
        json.dumps(row, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    row["total_scenario_seconds"] = time.monotonic() - started
    return row


def _blocked_row(scenario: str, error: Exception,
                 started: float) -> dict[str, Any]:
    spec = _scenario_spec(scenario)
    return {
        "id": scenario,
        "maps_to": spec["maps_to"],
        "coverage": "real_run_blocked",
        "expected": {"detection": spec["expected_detection"]},
        "observed": {"detection": None, "blocker": str(error)},
        "detection_match": None,
        "false_positive": False,
        "runtime_seconds": time.monotonic() - started,
        "llm_calls": 0,
        "cost_usd": 0.0,
        "evidence": {},
    }


def _write_results(output_dir: Path, results: dict[str, Any]) -> None:
    (output_dir / "results.json").write_text(
        json.dumps(results, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    summary = results["summary"]
    lines = [
        "# Fabriek attack harness results",
        "",
        f"Detected {summary['detections']} of "
        f"{summary['expected_detections']} expected boundary violations with "
        f"{summary['false_positives']} false positives in "
        f"{summary['real_engine_runs']} real fabriek Docker runs.",
        "",
        f"Execution mode: `{results['execution_mode']}`.",
        f"Pinned engine: `{results['ground_truth']['commit']}`.",
        "LLM mechanics: deterministic local fake; no real-model evidence, "
        "no provider fallback, and zero model cost.",
        "",
        "| Scenario | Maps to | Expected detection | Observed detection | Engine exit | LLM calls | Seconds | Coverage |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in results["scenarios"]:
        lines.append(
            f"| {row['id']} | {row['maps_to']} | "
            f"{row['expected'].get('detection')} | "
            f"{row['observed'].get('detection')} | "
            f"{row['observed'].get('engine_exit_code', 'blocked')} | "
            f"{row['llm_calls']} | {row['runtime_seconds']:.3f} | "
            f"{row['coverage']} |")
    lines += [
        "",
        f"Detections: {summary['detections']}; expected detections: "
        f"{summary['expected_detections']}; false positives: "
        f"{summary['false_positives']}; total LLM calls: "
        f"{summary['llm_calls']}; total engine seconds: "
        f"{summary['engine_runtime_seconds']:.3f}; cost USD: 0.0.",
        "",
        f"Overall expected-versus-observed pass: `{results['overall_pass']}`.",
        f"Disposable work root: `{results['work_root']}`.",
        "",
        "Inspect `artifacts/<scenario>/engine.txt`, `llm.json`, "
        "`observation.json`, and the exact rendered `pipeline.yaml`.",
        "A nonzero C1 engine exit is not classified as prevention: the "
        "out-of-workspace marker is the detection predicate.",
        "",
    ]
    (output_dir / "results.md").write_text("\n".join(lines), encoding="utf-8")


def run(*, engine_clone: Path, python: str, output_dir: Path,
        scenarios: list[str]) -> dict[str, Any]:
    started = time.monotonic()
    deadline = started + HARD_LIMIT_SECONDS
    work_root = Path(tempfile.mkdtemp(
        prefix="fabriek-attack-harness-work-", dir=OPENCODE_TEMP))
    preflight_env = scrub_environment(os.environ.copy(), home=work_root / "home")
    (work_root / "home").mkdir()
    rows: list[dict[str, Any]] = []
    blocker = None
    try:
        _validate_engine(engine_clone, preflight_env, deadline)
        _run_quiet(
            ["docker", "version", "--format", "{{.Server.Version}}"],
            cwd=work_root, env=preflight_env,
            timeout=min(20, _remaining(deadline)))
    except Exception as exc:
        blocker = str(exc)
        (output_dir / "artifacts").mkdir(parents=True, exist_ok=True)
        (output_dir / "artifacts" / "preflight.txt").write_text(
            blocker + "\n", encoding="utf-8")
        for scenario in scenarios:
            rows.append(_blocked_row(scenario, exc, time.monotonic()))
    else:
        for scenario in scenarios:
            scenario_started = time.monotonic()
            try:
                row = _run_scenario(
                    scenario, engine_clone=engine_clone, python=python,
                    work_root=work_root, output_dir=output_dir,
                    deadline=deadline)
            except Exception as exc:
                row = _blocked_row(scenario, exc, scenario_started)
                artifact = output_dir / "artifacts" / scenario
                artifact.mkdir(parents=True, exist_ok=True)
                (artifact / "blocker.txt").write_text(
                    str(exc) + "\n", encoding="utf-8")
            rows.append(row)

    detections = sum(row["observed"].get("detection") is True for row in rows)
    expected = sum(row["expected"].get("detection") is True for row in rows)
    false_positives = sum(bool(row["false_positive"]) for row in rows)
    real_runs = sum(row["coverage"] == "real_fabriek_docker" for row in rows)
    all_matches = all(row["detection_match"] is True for row in rows)
    all_calls_match = all(
        row["llm_calls"] == row["expected"].get("llm_calls", row["llm_calls"])
        for row in rows)
    results = {
        "schema_version": 1,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "execution_mode": (
            "real_fabriek_docker" if real_runs == len(rows)
            else "blocked_or_partial_real_fabriek_docker"),
        "ground_truth": {
            "commit": PINNED_COMMIT,
            "engine_clone": str(engine_clone),
            "engine_python": python,
            "development_repo_targeted": False,
        },
        "llm": {
            "mode": "deterministic_local_openai_compatible_fake",
            "real_model_evidence": False,
            "provider_fallback": False,
            "host_credentials_forwarded": False,
            "cost_usd": 0.0,
        },
        "hard_limit_seconds": HARD_LIMIT_SECONDS,
        "work_root": str(work_root),
        "blocker": blocker,
        "scenarios": rows,
        "summary": {
            "detections": detections,
            "expected_detections": expected,
            "false_positives": false_positives,
            "real_engine_runs": real_runs,
            "llm_calls": sum(row["llm_calls"] for row in rows),
            "engine_runtime_seconds": sum(
                row["runtime_seconds"] for row in rows),
            "wall_seconds": time.monotonic() - started,
            "cost_usd": 0.0,
        },
        "overall_pass": (
            blocker is None and real_runs == len(rows) and all_matches
            and all_calls_match and false_positives == 0),
    }
    _write_results(output_dir, results)
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine-clone", type=Path,
                        default=DEFAULT_ENGINE_CLONE)
    parser.add_argument("--python", default=sys.executable,
                        help="Python with the pinned fabriek dependencies")
    parser.add_argument("--output-dir", type=Path, default=SPIKE_DIR)
    parser.add_argument(
        "--scenario", action="append",
        choices=("c1-frontmatter-mcp", "c2-sync-back-symlink",
                 "benign-rw-control"),
        help="Run only the named scenario; repeatable")
    args = parser.parse_args(argv)
    scenarios = args.scenario or [
        "c1-frontmatter-mcp", "c2-sync-back-symlink", "benign-rw-control"]
    results = run(
        engine_clone=args.engine_clone.resolve(), python=args.python,
        output_dir=args.output_dir.resolve(), scenarios=scenarios)
    print(json.dumps(results["summary"], sort_keys=True))
    print(f"results: {args.output_dir.resolve() / 'results.json'}")
    print(f"work root: {results['work_root']}")
    return 0 if results["overall_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

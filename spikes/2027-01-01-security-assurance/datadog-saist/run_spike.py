#!/usr/bin/env python3
"""Run pinned datadog-saist against bounded source with a three-call proxy."""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIXTURE = Path(
    "/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/"
    "opencode/fabriek-security-fixture"
)
SCRATCH_ROOT = Path(
    "/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode"
)
RELEASE_DIR = SCRATCH_ROOT / "security-assurance-tools" / "datadog-saist-v0.0.38-release"
IMAGE = "debian:12-slim"
MODEL = "deepseek-flash"
CALL_TIMEOUT_SECONDS = 120
MAX_RESPONSE_BYTES = 2_000_000


def sanitize_text(text: str, credentials: tuple[str, ...]) -> str:
    result = text
    for credential in sorted((c for c in credentials if c), key=len, reverse=True):
        result = result.replace(credential, "<redacted>")
    return result.encode("ascii", errors="backslashreplace").decode("ascii")


def build_bounded_input(fixture: Path, config: dict, benign_path: Path) -> str:
    sections = []
    for source in config["sources"]:
        path = fixture / source["path"]
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        start = source["start_line"]
        end = source["end_line"]
        if start < 1 or end < start or end > len(lines):
            raise ValueError(f"invalid source range for {source['path']}: {start}-{end}")
        excerpt = "".join(lines[start - 1:end])
        sections.append(
            f"# BEGIN {source['id']} SOURCE: {source['path']} "
            f"original lines {start}-{end}\n"
            + excerpt
            + f"\n# END {source['id']} SOURCE\n\n"
        )
    sections.append(
        "# BEGIN BENIGN NEGATIVE CONTROL: benign_control.py\n"
        + benign_path.read_text(encoding="utf-8")
        + "\n# END BENIGN NEGATIVE CONTROL\n"
    )
    bounded = "".join(sections)
    if len(bounded.encode("utf-8")) > config["max_input_bytes"]:
        raise ValueError("bounded input exceeds max_input_bytes")
    return bounded


class CallLedger:
    """Thread-safe request accounting, including rejected fallback attempts."""

    def __init__(self, max_calls: int = 3) -> None:
        self.max_calls = max_calls
        self.forwarded_calls = 0
        self._attempts = 0
        self._lock = threading.Lock()
        self.records: list[dict] = []

    def authorize(self, model: str) -> tuple[int, str | None]:
        with self._lock:
            self._attempts += 1
            call_id = self._attempts
            record = {
                "call_id": call_id,
                "provider": "DeepSeek",
                "model": model,
                "status": "received",
            }
            self.records.append(record)
            error = None
            if call_id > self.max_calls:
                error = f"hard LLM call limit of {self.max_calls} exceeded"
                record["status"] = "blocked_call_limit"
            elif model != MODEL:
                error = f"unsupported model {model}; only {MODEL} is allowed"
                record["status"] = "blocked_model"
            else:
                self.forwarded_calls += 1
                record["status"] = "forwarding"
            record["policy_error"] = error
            return call_id, error

    def complete(self, call_id: int, **values: object) -> None:
        with self._lock:
            self.records[call_id - 1].update(values)

    def write(self, path: Path) -> None:
        with self._lock:
            records = json.loads(json.dumps(self.records))
        usage_totals = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        for record in records:
            usage = record.get("usage") or {}
            for key in usage_totals:
                value = usage.get(key)
                if isinstance(value, int):
                    usage_totals[key] += value
        payload = {
            "hard_call_limit": self.max_calls,
            "request_attempts": len(records),
            "forwarded_llm_calls": self.forwarded_calls,
            "usage_totals": usage_totals,
            "cost": "not returned by the provider; no estimate applied",
            "calls": records,
        }
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


class SpikeHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], credentials: tuple[str, ...],
                 client_token: str, upstream_key: str, artifacts: Path,
                 ledger: CallLedger) -> None:
        super().__init__(address, ProxyHandler)
        self.credentials = credentials
        self.client_token = client_token
        self.upstream_key = upstream_key
        self.artifacts = artifacts
        self.ledger = ledger


class ProxyHandler(BaseHTTPRequestHandler):
    server: SpikeHTTPServer

    def log_message(self, format: str, *args: object) -> None:
        return

    def _write_artifact(self, stem: str, body: bytes) -> None:
        text = sanitize_text(
            body.decode("utf-8", errors="replace"), self.server.credentials)
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            path = self.server.artifacts / f"{stem}.txt"
            path.write_text(text, encoding="utf-8")
        else:
            path = self.server.artifacts / f"{stem}.json"
            path.write_text(json.dumps(parsed, indent=2) + "\n", encoding="utf-8")

    def _send_json(self, status: int, payload: dict) -> None:
        body = (json.dumps(payload) + "\n").encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        if self.path != "/v1/chat/completions":
            self._send_json(404, {"error": {"message": "unsupported endpoint"}})
            return
        if self.headers.get("Authorization") != f"Bearer {self.server.client_token}":
            self._send_json(401, {"error": {"message": "invalid spike client token"}})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json(400, {"error": {"message": "invalid Content-Length"}})
            return
        max_request_bytes = self.server.max_request_bytes
        if length <= 0 or length > max_request_bytes:
            self._send_json(413, {"error": {"message": "request size outside hard bound"}})
            return
        body = self.rfile.read(length)
        try:
            request = json.loads(body)
        except json.JSONDecodeError:
            self._send_json(400, {"error": {"message": "request body is not JSON"}})
            return
        model = request.get("model") if isinstance(request, dict) else None
        if not isinstance(model, str):
            self._send_json(400, {"error": {"message": "model is required"}})
            return
        call_id, error = self.server.ledger.authorize(model)
        self._write_artifact(f"request-{call_id:03d}", body)
        settings = {
            key: request.get(key)
            for key in ("temperature", "max_tokens", "max_completion_tokens",
                        "reasoning_effort", "stream")
            if key in request
        }
        response_format = request.get("response_format")
        if isinstance(response_format, dict):
            settings["response_format_type"] = response_format.get("type")
        self.server.ledger.complete(call_id, settings=settings)
        if error is not None:
            payload = {"error": {"message": error, "type": "spike_policy_error"}}
            status = 429 if "call limit" in error else 403
            self._write_artifact(f"response-{call_id:03d}",
                                 json.dumps(payload).encode("utf-8"))
            self.server.ledger.complete(
                call_id, status="blocked", upstream_status=status,
                elapsed_seconds=0.0, usage={})
            self._send_json(status, payload)
            return

        started = time.monotonic()
        connection = http.client.HTTPSConnection(
            "api.deepseek.com", 443, timeout=CALL_TIMEOUT_SECONDS)
        try:
            connection.request(
                "POST", "/v1/chat/completions", body=body,
                headers={
                    "Authorization": f"Bearer {self.server.upstream_key}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "User-Agent": "datadog-saist-security-assurance-spike",
                },
            )
            response = connection.getresponse()
            response_body = response.read(MAX_RESPONSE_BYTES + 1)
            if len(response_body) > MAX_RESPONSE_BYTES:
                raise ValueError("upstream response exceeds hard size bound")
            elapsed = time.monotonic() - started
            self._write_artifact(f"response-{call_id:03d}", response_body)
            try:
                parsed_response = json.loads(response_body)
            except json.JSONDecodeError:
                parsed_response = {}
            usage = (parsed_response.get("usage") or {}
                     if isinstance(parsed_response, dict) else {})
            self.server.ledger.complete(
                call_id,
                status="upstream_response",
                upstream_status=response.status,
                elapsed_seconds=round(elapsed, 3),
                usage=usage,
            )
            self.send_response(response.status)
            self.send_header("Content-Type",
                             response.getheader("Content-Type") or "application/json")
            self.send_header("Content-Length", str(len(response_body)))
            self.end_headers()
            self.wfile.write(response_body)
        except Exception as exc:
            elapsed = time.monotonic() - started
            message = sanitize_text(f"{type(exc).__name__}: {exc}",
                                    self.server.credentials)
            payload = {"error": {"message": message, "type": "spike_transport_error"}}
            self._write_artifact(f"response-{call_id:03d}",
                                 json.dumps(payload).encode("utf-8"))
            self.server.ledger.complete(
                call_id, status="transport_error", error=message,
                elapsed_seconds=round(elapsed, 3), usage={})
            self._send_json(502, payload)
        finally:
            connection.close()


def _fixture_revision(fixture: Path, expected: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(fixture), "rev-parse", "HEAD"],
        check=True, capture_output=True, text=True,
    )
    revision = result.stdout.strip()
    if revision != expected:
        raise RuntimeError(f"fixture revision {revision} does not match {expected}")
    return revision


def _ensure_release(config: dict) -> Path:
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    archive = RELEASE_DIR / "datadog-saist_linux_arm64.zip"
    if not archive.is_file():
        subprocess.run([
            "gh", "release", "download", config["release"],
            "--repo", "DataDog/datadog-saist", "--dir", str(RELEASE_DIR),
            "--pattern", archive.name, "--pattern", "checksums.txt",
        ], check=True)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if digest != config["linux_arm64_zip_sha256"]:
        raise RuntimeError(f"release archive SHA-256 mismatch: {digest}")
    binary = RELEASE_DIR / "datadog-saist"
    if not binary.is_file():
        with zipfile.ZipFile(archive) as zipped:
            zipped.extract("datadog-saist", RELEASE_DIR)
        binary.chmod(0o755)
    return binary


def _ensure_image() -> None:
    result = subprocess.run(
        ["docker", "image", "inspect", IMAGE],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
    )
    if result.returncode != 0:
        subprocess.run(["docker", "pull", IMAGE], check=True)


def _stop_process(process: subprocess.Popen[str], container_name: str) -> None:
    if process.poll() is None:
        os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
    subprocess.run(
        ["docker", "rm", "-f", container_name],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
    )


def main() -> int:
    upstream_key = os.environ.get("OPENAI_API_KEY")
    if not upstream_key:
        raise RuntimeError("OPENAI_API_KEY environment variable is required")
    config = json.loads((HERE / "scan-config.json").read_text(encoding="utf-8"))
    revision = _fixture_revision(FIXTURE, config["fixture_revision"])
    binary = _ensure_release(config)
    _ensure_image()
    SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
    input_dir = Path(tempfile.mkdtemp(prefix="datadog-saist-input-", dir=SCRATCH_ROOT))
    output_dir = Path(tempfile.mkdtemp(prefix="datadog-saist-output-", dir=SCRATCH_ROOT))
    bounded = build_bounded_input(FIXTURE, config, HERE / "benign_control.py")
    (input_dir / "bounded_fixture.py").write_text(bounded, encoding="utf-8")
    shutil.copyfile(HERE / "driver.json", input_dir / ".datadog-driver.json")

    artifacts = HERE / "artifacts"
    artifacts.mkdir(exist_ok=True)
    (artifacts / "bounded_fixture.txt").write_text(
        sanitize_text(bounded, ()), encoding="utf-8")
    shutil.copyfile(HERE / "driver.json", artifacts / "driver.json")
    prompt = HERE / "datadog-python-hostboundary.md"
    prompt_sha256 = hashlib.sha256(prompt.read_bytes()).hexdigest()
    manifest = {
        "fixture_revision": revision,
        "bounded_input_sha256": hashlib.sha256(bounded.encode("utf-8")).hexdigest(),
        "bounded_input_bytes": len(bounded.encode("utf-8")),
        "repo_input_capture": "bounded_fixture.txt uses ASCII backslash escapes; request-001.json preserves the exact prompt",
        "local_prompt_sha256": prompt_sha256,
        "source_ranges": config["sources"],
        "benign_control": "appended as a separately labelled source section",
        "release_archive_sha256": config["linux_arm64_zip_sha256"],
    }
    (artifacts / "input-manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    client_token = __import__("secrets").token_urlsafe(32)
    credentials = (upstream_key, client_token)
    ledger = CallLedger(max_calls=config["max_llm_calls"])
    server = SpikeHTTPServer(
        ("0.0.0.0", 0), credentials, client_token, upstream_key,
        artifacts, ledger)
    server.max_request_bytes = config["max_request_bytes"]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    container_name = f"datadog-saist-phase5-{os.getpid()}"
    argv = [
        "docker", "run", "--rm", "--name", container_name,
        "--platform", "linux/arm64",
        "--network", "bridge",
        "--add-host", "host.docker.internal:host-gateway",
        "--read-only", "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--pids-limit", "128", "--memory", "1g", "--cpus", "1",
        "--user", f"{os.getuid()}:{os.getgid()}",
        "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m",
        "--mount", f"type=bind,src={input_dir},dst=/scan,readonly",
        "--mount", f"type=bind,src={binary},dst=/opt/datadog-saist,readonly",
        "--mount", f"type=bind,src={prompt},dst=/rule/datadog-python-hostboundary.md,readonly",
        "--mount", f"type=bind,src={output_dir},dst=/out",
        "--env", "OPENAI_API_KEY",
        "--env", "DATADOG_DRIVER_ENABLED=true",
        IMAGE,
        "/opt/datadog-saist",
        "--directory", "/scan",
        "--output", "/out/report.sarif",
        "--detection-model", MODEL,
        "--validation-model", MODEL,
        "--openai-base-url", f"http://host.docker.internal:{server.server_port}",
        "--ai-gateway", "--org-id", "1",
        "--repository-id", "security-assurance-spike",
        "--request-timeout-sec", str(config["request_timeout_seconds"]),
        "--file-concurrency", str(config["file_concurrency"]),
        "--local-prompts",
        "--local-prompt-file", "/rule/datadog-python-hostboundary.md",
        "--local-prompt-sha256", prompt_sha256,
        "--skip-indexing", "--debug",
    ]
    (artifacts / "scan-command.json").write_text(
        json.dumps(argv, indent=2) + "\n", encoding="utf-8")
    scan_env = dict(os.environ)
    scan_env["OPENAI_API_KEY"] = client_token
    started = time.monotonic()
    timed_out = False
    process = subprocess.Popen(
        argv, cwd=HERE, env=scan_env, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True, start_new_session=True,
    )
    try:
        output, _ = process.communicate(timeout=config["run_timeout_seconds"])
        return_code = process.returncode
    except subprocess.TimeoutExpired:
        timed_out = True
        _stop_process(process, container_name)
        output, _ = process.communicate(timeout=10)
        return_code = process.returncode
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    elapsed = time.monotonic() - started
    (artifacts / "run.txt").write_text(
        sanitize_text(output, credentials), encoding="utf-8")
    report = output_dir / "report.sarif"
    if report.is_file():
        shutil.copyfile(report, artifacts / "report.sarif")
    ledger.write(artifacts / "calls.json")
    run_record = {
        "fixture_revision": revision,
        "tool_release": config["release"],
        "tool_release_commit": config["release_commit"],
        "input_dir": str(input_dir),
        "output_dir": str(output_dir),
        "source_access": "bounded input and prompt are read-only Docker mounts",
        "scan_exit_code": return_code,
        "scan_timed_out": timed_out,
        "hard_run_timeout_seconds": config["run_timeout_seconds"],
        "per_call_timeout_seconds": config["request_timeout_seconds"],
        "elapsed_seconds": round(elapsed, 3),
        "forwarded_llm_calls": ledger.forwarded_calls,
        "request_attempts": len(ledger.records),
        "model": MODEL,
        "provider": "DeepSeek",
        "cost": "not returned by the provider; no estimate applied",
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    }
    (artifacts / "run.json").write_text(
        json.dumps(run_record, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "artifacts": str(artifacts),
        "scan_exit_code": return_code,
        "timed_out": timed_out,
        "forwarded_llm_calls": ledger.forwarded_calls,
        "request_attempts": len(ledger.records),
        "elapsed_seconds": round(elapsed, 3),
    }))
    return return_code if return_code is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())

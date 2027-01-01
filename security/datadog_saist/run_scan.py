#!/usr/bin/env python3
"""Run a bounded advisory datadog-saist scan through a host-side proxy.

The scan sends only the configured bounded source bundle to DeepSeek. The
container receives a random client token; the real API key stays on the host
and is used only by the proxy, which enforces the call cap and model allowlist.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import platform
import secrets
import shutil
import stat
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = BASE_DIR.parents[1]
CONFIG_PATH = BASE_DIR / "scan-config.json"
IMAGE = "debian:12-slim"
MODEL = "deepseek-flash"
CALL_TIMEOUT_SECONDS = 120
MAX_RESPONSE_BYTES = 2_000_000
MAX_RELEASE_BYTES = 500_000_000
UPSTREAM_HOST = "api.deepseek.com"
UPSTREAM_PATH = "/v1/chat/completions"


def sanitize_text(text: str, credentials: tuple[str, ...]) -> str:
    for credential in sorted((c for c in credentials if c),
                             key=len, reverse=True):
        text = text.replace(credential, "<redacted>")
    return text.encode("ascii", errors="backslashreplace").decode("ascii")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def copy_regular_file_no_follow(source: Path, destination: Path) -> None:
    source = Path(source)
    destination = Path(destination)
    no_follow = getattr(os, "O_NOFOLLOW", None)
    if no_follow is None:
        raise RuntimeError(
            "refusing to copy scan output without O_NOFOLLOW support")
    try:
        source_fd = os.open(source, os.O_RDONLY | no_follow)
    except OSError as exc:
        raise RuntimeError(
            f"refusing to copy scan output {source}: "
            f"{exc.strerror or exc}") from exc
    destination_fd = -1
    try:
        if not stat.S_ISREG(os.fstat(source_fd).st_mode):
            raise RuntimeError(f"refusing non-regular scan output: {source}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            destination_fd = os.open(
                destination,
                os.O_WRONLY | os.O_CREAT | os.O_TRUNC | no_follow,
                0o600,
            )
        except OSError as exc:
            raise RuntimeError(
                f"refusing to write scan output {destination}: "
                f"{exc.strerror or exc}") from exc
        with os.fdopen(source_fd, "rb") as source_stream:
            source_fd = -1
            with os.fdopen(destination_fd, "wb") as destination_stream:
                destination_fd = -1
                shutil.copyfileobj(source_stream, destination_stream)
    finally:
        if source_fd >= 0:
            os.close(source_fd)
        if destination_fd >= 0:
            os.close(destination_fd)


def select_release_target(config: dict, system: str | None = None,
                          machine: str | None = None) -> dict:
    del system
    machine_name = (machine or platform.machine()).lower()
    if machine_name in ("x86_64", "amd64"):
        asset_key = "linux_amd64"
        platform_name = "linux/amd64"
    elif machine_name in ("arm64", "aarch64"):
        asset_key = "linux_arm64"
        platform_name = "linux/arm64"
    else:
        raise RuntimeError(
            f"unsupported machine architecture for datadog-saist release: {machine_name}")
    assets = config.get("release_assets")
    if not isinstance(assets, dict) or asset_key not in assets:
        raise RuntimeError(f"scan-config missing release asset {asset_key}")
    entry = assets[asset_key]
    return {
        "asset_key": asset_key,
        "platform": platform_name,
        "asset_name": entry["asset_name"],
        "sha256": entry["sha256"],
    }


def build_bounded_input(repo_root: Path, config: dict,
                        benign_path: Path) -> str:
    repo_root = Path(repo_root)
    parts: list[str] = []
    for source in config["sources"]:
        source_id = str(source["id"])
        relative_path = str(source["path"])
        path = repo_root / relative_path
        lines = path.read_text(encoding="utf-8").splitlines()
        has_start = "start_line" in source
        has_end = "end_line" in source
        if has_start != has_end:
            raise ValueError(
                f"{source_id} source must set both start_line and end_line or neither")
        if has_start:
            start = int(source["start_line"])
            end = int(source["end_line"])
        else:
            start = 1
            end = len(lines)
        if start < 1 or end < start or end > len(lines):
            raise ValueError(
                f"{source_id} source range {start}-{end} invalid for {relative_path} "
                f"({len(lines)} lines)")
        excerpt = "\n".join(lines[start - 1:end])
        parts.append(
            f"# BEGIN {source_id} SOURCE: {relative_path} original lines {start}-{end}\n"
            f"{excerpt}\n# END {source_id} SOURCE\n")
    benign_path = Path(benign_path)
    benign_lines = benign_path.read_text(encoding="utf-8").splitlines()
    benign_text = "\n".join(benign_lines)
    parts.append(
        f"# BEGIN BENIGN SOURCE: {benign_path.name}\n"
        f"{benign_text}\n# END BENIGN SOURCE\n")
    bounded = "\n".join(parts)
    max_input_bytes = int(config["max_input_bytes"])
    if len(bounded.encode("utf-8")) > max_input_bytes:
        raise ValueError(
            f"bounded input exceeds max_input_bytes {max_input_bytes}")
    return bounded


class CallLedger:
    def __init__(self, max_calls: int = 3, model: str = MODEL,
                 provider: str = "DeepSeek") -> None:
        self.max_calls = int(max_calls)
        self.model = model
        self.provider = provider
        self._lock = threading.Lock()
        self._attempts = 0
        self.forwarded_calls = 0
        self._calls: list[dict] = []

    def authorize(self, requested_model: str) -> tuple[int, str | None]:
        with self._lock:
            self._attempts += 1
            call_id = self._attempts
            record: dict = {
                "call_id": call_id,
                "provider": self.provider,
                "model": requested_model,
                "status": "pending",
                "policy_error": None,
            }
            error: str | None = None
            if call_id > self.max_calls:
                error = f"hard LLM call limit of {self.max_calls} exceeded"
                record["status"] = "blocked_call_limit"
                record["policy_error"] = error
            elif requested_model != self.model:
                error = (
                    f"unsupported model {requested_model}; only {self.model} is allowed")
                record["status"] = "blocked_model"
                record["policy_error"] = error
            else:
                self.forwarded_calls += 1
                record["status"] = "authorized"
            self._calls.append(record)
            return call_id, error

    def complete(self, call_id: int, values: dict | None = None, **kwargs) -> None:
        payload: dict = {}
        if values:
            payload.update(values)
        payload.update(kwargs)
        with self._lock:
            for record in self._calls:
                if record["call_id"] != call_id:
                    continue
                if "prompt_tokens" in payload or "completion_tokens" in payload:
                    payload.setdefault("usage", {
                        "prompt_tokens": payload.get("prompt_tokens", 0),
                        "completion_tokens": payload.get("completion_tokens", 0),
                    })
                record.update(payload)
                return
        raise RuntimeError(f"unknown call id {call_id}")

    def write(self, path: Path) -> None:
        with self._lock:
            calls = [dict(call) for call in self._calls]
            attempts = self._attempts
            forwarded = self.forwarded_calls
        prompt_tokens = 0
        completion_tokens = 0
        total_tokens = 0
        for call in calls:
            usage = call.get("usage")
            if isinstance(usage, dict):
                prompt_tokens += int(usage.get("prompt_tokens", 0) or 0)
                completion_tokens += int(usage.get("completion_tokens", 0) or 0)
                total_tokens += int(usage.get("total_tokens", 0) or 0)
        payload = {
            "hard_call_limit": self.max_calls,
            "request_attempts": attempts,
            "forwarded_llm_calls": forwarded,
            "usage_totals": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": total_tokens,
            },
            "cost": "provider cost unavailable; token usage recorded only",
            "calls": calls,
        }
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


class ProxyServer(ThreadingHTTPServer):
    daemon_threads = True

    credentials: tuple[str, ...] = ()
    client_token = ""
    upstream_key = ""
    artifacts: Path = Path(".")
    ledger: CallLedger
    max_request_bytes = 200_000
    request_timeout_seconds = CALL_TIMEOUT_SECONDS


class ProxyHandler(BaseHTTPRequestHandler):
    server: ProxyServer

    def log_message(self, format: str, *args: object) -> None:
        return

    def _json_response(self, status: int, body: dict) -> None:
        encoded = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def _policy_error(self, status: int, message: str) -> None:
        self._json_response(status, {
            "error": {
                "type": "datadog_pilot_policy_error",
                "message": message,
            }
        })

    def do_POST(self) -> None:
        if self.path != UPSTREAM_PATH:
            self._policy_error(404, f"unsupported path {self.path}")
            return
        expected_auth = f"Bearer {self.server.client_token}"
        if self.headers.get("Authorization") != expected_auth:
            self._policy_error(403, "unauthorized")
            return
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            content_length = 0
        if content_length <= 0 or content_length > self.server.max_request_bytes:
            self._policy_error(403, "request body size outside policy")
            return
        body_bytes = self.rfile.read(content_length)
        try:
            body = json.loads(body_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._policy_error(400, "invalid JSON request")
            return
        if not isinstance(body, dict) or not isinstance(body.get("model"), str):
            self._policy_error(400, "request must include a model")
            return
        call_id, error = self.server.ledger.authorize(body["model"])
        self._write_artifact(call_id, "request", body_bytes.decode("utf-8", "replace"))
        if error is not None:
            status = 429 if error.startswith("hard LLM call limit") else 403
            self.server.ledger.complete(call_id, status="blocked",
                                        policy_error=error)
            self._policy_error(status, error)
            return
        self._forward(call_id, body_bytes)

    def _forward(self, call_id: int, body_bytes: bytes) -> None:
        started = time.monotonic()
        connection = None
        try:
            connection = http.client.HTTPSConnection(
                UPSTREAM_HOST, 443,
                timeout=self.server.request_timeout_seconds)
            connection.request(
                "POST", UPSTREAM_PATH, body=body_bytes,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self.server.upstream_key}",
                    "Accept": "application/json",
                    "User-Agent": "fabriek-datadog-saist-pilot",
                })
            response = connection.getresponse()
            response_bytes = response.read(MAX_RESPONSE_BYTES + 1)
            if len(response_bytes) > MAX_RESPONSE_BYTES:
                message = "upstream response exceeds size limit"
                self.server.ledger.complete(
                    call_id, status="upstream_rejected", policy_error=message,
                    elapsed_seconds=round(time.monotonic() - started, 6))
                self._policy_error(502, message)
                return
            elapsed = round(time.monotonic() - started, 6)
            self._write_artifact(call_id, "response",
                                 response_bytes.decode("utf-8", "replace"))
            usage = None
            try:
                parsed = json.loads(response_bytes.decode("utf-8"))
                if isinstance(parsed, dict) and isinstance(parsed.get("usage"), dict):
                    usage = parsed["usage"]
            except (UnicodeDecodeError, json.JSONDecodeError):
                pass
            self.server.ledger.complete(
                call_id,
                status="upstream_response",
                upstream_status=response.status,
                usage=usage,
                elapsed_seconds=elapsed,
            )
            self.send_response(response.status)
            content_type = response.getheader("Content-Type")
            if content_type:
                self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(response_bytes)))
            self.end_headers()
            self.wfile.write(response_bytes)
        except Exception as exc:  # network boundary: return sanitized failure
            message = sanitize_text(f"upstream transport error: {exc}",
                                    self.server.credentials)
            self.server.ledger.complete(
                call_id, status="upstream_transport_error", policy_error=message,
                elapsed_seconds=round(time.monotonic() - started, 6))
            self._policy_error(502, message)
        finally:
            if connection is not None:
                connection.close()

    def _write_artifact(self, call_id: int, kind: str, text: str) -> None:
        sanitized = sanitize_text(text, self.server.credentials)
        path = self.server.artifacts / f"{kind}-{call_id:03d}.json"
        path.write_text(sanitized + "\n", encoding="ascii")
        path.with_suffix(".txt").write_text(sanitized + "\n", encoding="ascii")


def create_proxy_server(address: tuple[str, int] = ("0.0.0.0", 0)) -> ProxyServer:
    return ProxyServer(address, ProxyHandler)


def _fetch_release_archive(url: str, destination: Path) -> None:
    request = urllib.request.Request(
        url, headers={"User-Agent": "fabriek-datadog-saist-pilot"})
    partial = destination.with_suffix(destination.suffix + ".part")
    total = 0
    try:
        with urllib.request.urlopen(request, timeout=120) as response, \
                partial.open("wb") as output:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_RELEASE_BYTES:
                    raise RuntimeError(
                        f"release archive exceeds {MAX_RELEASE_BYTES} bytes")
                output.write(chunk)
        partial.replace(destination)
    except Exception:
        partial.unlink(missing_ok=True)
        raise


def ensure_release(config: dict, release_dir: Path, target: dict) -> Path:
    release_dir = Path(release_dir)
    release_dir.mkdir(parents=True, exist_ok=True)
    archive = release_dir / target["asset_name"]
    if archive.is_file():
        actual = sha256_file(archive)
        if actual != target["sha256"]:
            raise RuntimeError(
                f"cached release archive sha256 mismatch for {archive}: "
                f"expected {target['sha256']}, got {actual}")
    else:
        repository = config["release_repository"]
        release = config["release"]
        url = (f"https://github.com/{repository}/releases/download/"
               f"{release}/{target['asset_name']}")
        _fetch_release_archive(url, archive)
        actual = sha256_file(archive)
        if actual != target["sha256"]:
            archive.unlink(missing_ok=True)
            raise RuntimeError(
                f"downloaded release archive sha256 mismatch: "
                f"expected {target['sha256']}, got {actual}")
    binary = release_dir / "datadog-saist"
    if not binary.is_file():
        with zipfile.ZipFile(archive) as bundle:
            members = [name for name in bundle.namelist()
                       if Path(name).name == "datadog-saist"]
            if len(members) != 1:
                raise RuntimeError(
                    f"release archive must contain one datadog-saist binary, "
                    f"found {members}")
            with bundle.open(members[0]) as source, binary.open("wb") as output:
                shutil.copyfileobj(source, output)
        binary.chmod(0o755)
    return binary


def ensure_image(platform_name: str) -> None:
    inspect = subprocess.run(
        ["docker", "image", "inspect", IMAGE],
        capture_output=True, text=True)
    if inspect.returncode == 0:
        return
    pull = subprocess.run(
        ["docker", "pull", "--platform", platform_name, IMAGE],
        capture_output=True, text=True)
    if pull.returncode != 0:
        raise RuntimeError(
            f"failed to pull {IMAGE} for {platform_name}: {pull.stderr.strip()}")


def _stop_process(process: subprocess.Popen[str], container_name: str) -> None:
    if process.poll() is None:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait(timeout=10)
    subprocess.run(
        ["docker", "rm", "-f", container_name],
        capture_output=True, text=True)


def git_head(repo_root: Path) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
        check=True, capture_output=True, text=True)
    return result.stdout.strip()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the bounded DeepSeek datadog-saist advisory pilot")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--config", type=Path, default=CONFIG_PATH)
    parser.add_argument("--artifacts-dir", type=Path, default=None)
    parser.add_argument("--release-dir", type=Path, default=None)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    repo_root = args.repo_root.resolve()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    if config.get("upstream_base_url") != "https://api.deepseek.com":
        raise RuntimeError("upstream_base_url must be https://api.deepseek.com")
    if config.get("model") != MODEL:
        raise RuntimeError(f"model must be {MODEL}")
    if config.get("provider") != "DeepSeek":
        raise RuntimeError("provider must be DeepSeek")
    upstream_key = os.environ.get("OPENAI_API_KEY")
    if not upstream_key:
        raise RuntimeError(
            "OPENAI_API_KEY is required for the datadog-saist advisory pilot")
    target = select_release_target(config)
    artifacts_dir = args.artifacts_dir or Path(
        tempfile.mkdtemp(prefix="datadog-saist-artifacts-"))
    release_dir = args.release_dir or Path(
        tempfile.mkdtemp(prefix="datadog-saist-release-"))
    artifacts_dir = artifacts_dir.resolve()
    release_dir = release_dir.resolve()
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    release_dir.mkdir(parents=True, exist_ok=True)

    binary = ensure_release(config, release_dir, target)
    ensure_image(target["platform"])

    prompt_path = BASE_DIR / "datadog-python-hostboundary.md"
    driver_path = BASE_DIR / "driver.json"
    benign_path = BASE_DIR / "benign_control.py"
    bounded = build_bounded_input(repo_root, config, benign_path)
    bounded_bytes = bounded.encode("utf-8")
    prompt_text = prompt_path.read_text(encoding="utf-8")
    prompt_sha = hashlib.sha256(prompt_text.encode("utf-8")).hexdigest()
    driver_text = driver_path.read_text(encoding="utf-8")

    input_dir = Path(tempfile.mkdtemp(prefix="datadog-saist-input-"))
    output_dir = Path(tempfile.mkdtemp(prefix="datadog-saist-output-"))
    (input_dir / "bounded_fixture.py").write_text(bounded, encoding="utf-8")
    (input_dir / ".datadog-driver.json").write_text(driver_text, encoding="utf-8")

    artifacts_dir.joinpath("bounded_fixture.txt").write_text(
        sanitize_text(bounded, (upstream_key,)), encoding="ascii")
    artifacts_dir.joinpath("driver.json").write_text(
        sanitize_text(driver_text, (upstream_key,)), encoding="ascii")
    manifest = {
        "repository_revision": git_head(repo_root),
        "bounded_input_sha256": hashlib.sha256(bounded_bytes).hexdigest(),
        "bounded_input_bytes": len(bounded_bytes),
        "source_access": "read-only bounded source bundle",
        "local_prompt_sha256": prompt_sha,
        "source_ranges": config["sources"],
        "benign_control_sha256": sha256_file(benign_path),
        "release": config["release"],
        "release_commit": config["release_commit"],
        "release_asset": target["asset_name"],
        "release_sha256": target["sha256"],
    }
    artifacts_dir.joinpath("input-manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="ascii")

    client_token = secrets.token_urlsafe(32)
    ledger = CallLedger(max_calls=int(config["max_llm_calls"]),
                        model=config["model"], provider=config["provider"])
    server = create_proxy_server(("0.0.0.0", 0))
    server.credentials = (upstream_key, client_token)
    server.client_token = client_token
    server.upstream_key = upstream_key
    server.artifacts = artifacts_dir
    server.ledger = ledger
    server.max_request_bytes = int(config["max_request_bytes"])
    server.request_timeout_seconds = int(config["request_timeout_seconds"])
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()

    container_name = f"datadog-saist-{os.getpid()}"
    docker_command = [
        "docker", "run", "--rm", "--name", container_name,
        "--platform", target["platform"],
        "--network", "bridge",
        "--add-host", "host.docker.internal:host-gateway",
        "--read-only", "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--pids-limit", "128", "--memory", "1g", "--cpus", "1",
        "--user", f"{os.getuid()}:{os.getgid()}",
        "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m",
        "--mount", f"type=bind,source={input_dir},target=/scan,readonly",
        "--mount", f"type=bind,source={binary},target=/opt/datadog-saist,readonly",
        "--mount", f"type=bind,source={prompt_path},target=/rule/{prompt_path.name},readonly",
        "--mount", f"type=bind,source={output_dir},target=/out",
        "--env", "OPENAI_API_KEY",
        "--env", "DATADOG_DRIVER_ENABLED=true",
        IMAGE,
        "/opt/datadog-saist",
        "--directory", "/scan",
        "--output", "/out/report.sarif",
        "--detection-model", config["model"],
        "--validation-model", config["model"],
        "--openai-base-url", f"http://host.docker.internal:{server.server_address[1]}",
        "--ai-gateway", "--org-id", "1",
        "--repository-id", str(config["repository_id"]),
        "--request-timeout-sec", str(config["request_timeout_seconds"]),
        "--file-concurrency", str(config["file_concurrency"]),
        "--local-prompts",
        "--local-prompt-file", f"/rule/{prompt_path.name}",
        "--local-prompt-sha256", prompt_sha,
    ]
    if config.get("skip_indexing"):
        docker_command.append("--skip-indexing")
    docker_command.append("--debug")

    artifacts_dir.joinpath("scan-command.json").write_text(
        json.dumps(docker_command, indent=2) + "\n", encoding="ascii")
    scan_env = dict(os.environ)
    scan_env["OPENAI_API_KEY"] = client_token
    scan_env.pop("OPENAI_BEARER_TOKEN", None)
    started = time.monotonic()
    timed_out = False
    output_text = ""
    return_code = 1
    process = subprocess.Popen(
        docker_command, cwd=str(repo_root), env=scan_env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, start_new_session=True)
    try:
        try:
            output_text, _ = process.communicate(
                timeout=int(config["run_timeout_seconds"]))
            return_code = process.returncode
        except subprocess.TimeoutExpired:
            timed_out = True
            _stop_process(process, container_name)
            output_text, _ = process.communicate()
            return_code = 1
    finally:
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=5)

    artifacts_dir.joinpath("run.txt").write_text(
        sanitize_text(output_text, (upstream_key, client_token)), encoding="ascii")
    report_source = output_dir / "report.sarif"
    report_present = False
    report_copy_error = None
    if report_source.exists() or report_source.is_symlink():
        try:
            copy_regular_file_no_follow(
                report_source, artifacts_dir / "report.sarif")
            report_present = True
        except (OSError, RuntimeError) as exc:
            report_copy_error = sanitize_text(
                str(exc), (upstream_key, client_token))
    ledger.write(artifacts_dir / "calls.json")
    elapsed = round(time.monotonic() - started, 6)
    run_record = {
        "repository_revision": manifest["repository_revision"],
        "tool_release": config["release"],
        "tool_release_commit": config["release_commit"],
        "release_asset": target["asset_name"],
        "release_platform": target["platform"],
        "source_access": "read-only bounded source bundle",
        "artifacts_dir": str(artifacts_dir),
        "scan_exit_code": return_code,
        "scan_timed_out": timed_out,
        "report_present": report_present,
        "report_copy_error": report_copy_error,
        "hard_run_timeout_seconds": int(config["run_timeout_seconds"]),
        "per_call_timeout_seconds": int(config["request_timeout_seconds"]),
        "elapsed_seconds": elapsed,
        "forwarded_llm_calls": ledger.forwarded_calls,
        "request_attempts": ledger._attempts,
        "model": config["model"],
        "provider": config["provider"],
        "cost": "provider cost unavailable; token usage recorded only",
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    }
    artifacts_dir.joinpath("run.json").write_text(
        json.dumps(run_record, indent=2) + "\n", encoding="ascii")
    print(json.dumps(run_record, indent=2))
    if timed_out or not run_record["report_present"]:
        return 1
    return int(return_code)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)

#!/usr/bin/env python3
"""Run the bounded fabriek exploration spike without exposing the real key."""
from __future__ import annotations

import argparse
import http.client
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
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
EXPECTED_REVISION = "6acc529cd80881b5b0e782921d4a73d97f2dc6a1"
MODEL = "deepseek-flash"
MAX_CALLS = 3
CALL_TIMEOUT_SECONDS = 120
RUN_TIMEOUT_SECONDS = 600
MAX_REQUEST_BYTES = 200_000
MAX_RESPONSE_BYTES = 2_000_000


def sanitize_text(text: str, credentials: tuple[str, ...]) -> str:
    result = text
    for credential in sorted((c for c in credentials if c), key=len, reverse=True):
        result = result.replace(credential, "<redacted>")
    return result.encode("ascii", errors="backslashreplace").decode("ascii")


def render_template(template: str, *, proxy: str, fixture: str, state: str) -> str:
    return (
        template.replace("__DEEPSEEK_PROXY__", proxy)
        .replace("__FIXTURE_PATH__", fixture)
        .replace("__STATE_DIR__", state)
    )


class CallLedger:
    """Thread-safe request accounting. Every model request gets a sequence ID."""

    def __init__(self, max_calls: int = MAX_CALLS) -> None:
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
            record = self.records[call_id - 1]
            record.update(values)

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
        credentials = self.server.credentials
        text = sanitize_text(body.decode("utf-8", errors="replace"), credentials)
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
        if self.path not in ("/v1/chat/completions", "/chat/completions"):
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
        if length <= 0 or length > MAX_REQUEST_BYTES:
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
        stem = f"request-{call_id:03d}"
        self._write_artifact(stem, body)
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
                    "User-Agent": "fabriek-security-assurance-spike",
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


def run_child(workspace: Path) -> int:
    from fabriek.engine.graph import run_pipeline

    os.chdir(workspace)
    args = argparse.Namespace(
        plan=Path("plan.md"), resume=None, max_attempts=1, no_viz=True,
        backend=None,
    )
    ok, attempts = run_pipeline(workspace / "fabriek" / "pipeline.yaml", args)
    print(json.dumps({"pipeline_ok": ok, "attempts": attempts}), flush=True)
    return 0 if ok else 1


def _fixture_revision(fixture: Path) -> str:
    result = subprocess.run(
        ["git", "-C", str(fixture), "rev-parse", "HEAD"],
        check=True, capture_output=True, text=True,
    )
    revision = result.stdout.strip()
    if revision != EXPECTED_REVISION:
        raise RuntimeError(
            f"fixture revision {revision} does not match {EXPECTED_REVISION}")
    return revision


def initialise_scratch_git(workspace: Path, tooling_paths: list[str]) -> None:
    """Give Docker its required Git metadata without creating any commit."""
    subprocess.run(["git", "init", "-q"], cwd=workspace, check=True)
    exclude = workspace / ".git" / "info" / "exclude"
    with exclude.open("a", encoding="utf-8") as output:
        output.write("\n# Fixed read-only spike tooling\n")
        for path in tooling_paths:
            output.write(f"/{path}\n")


def _prepare_workspace(proxy_url: str) -> tuple[Path, Path]:
    workspace = Path(tempfile.mkdtemp(
        prefix="fabriek-exploration-", dir=SCRATCH_ROOT))
    (workspace / "fabriek" / "sdk_agents").mkdir(parents=True)
    rendered = render_template(
        (HERE / "pipeline.yaml").read_text(encoding="utf-8"),
        proxy=proxy_url,
        fixture=str(FIXTURE),
        state=str(workspace / "state"),
    )
    pipeline = workspace / "fabriek" / "pipeline.yaml"
    pipeline.write_text(rendered, encoding="utf-8")
    (workspace / "fabriek" / "sdk_agents" / "security.agent.md").write_text(
        (HERE / "sdk_agents" / "security.agent.md").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    for name in ("plan.md", "benign_control.py"):
        (workspace / name).write_text(
            (HERE / name).read_text(encoding="utf-8"), encoding="utf-8")
    initialise_scratch_git(workspace, [
        "fabriek/pipeline.yaml",
        "fabriek/sdk_agents/security.agent.md",
        "benign_control.py",
    ])
    return workspace, pipeline


def _stop_process(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return
    os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--child", type=Path, default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.child is not None:
        return run_child(args.child.resolve())

    upstream_key = os.environ.get("OPENAI_API_KEY")
    if not upstream_key:
        raise RuntimeError("OPENAI_API_KEY environment variable is required")
    SCRATCH_ROOT.mkdir(parents=True, exist_ok=True)
    revision = _fixture_revision(FIXTURE)
    artifacts = HERE / "artifacts"
    artifacts.mkdir(exist_ok=True)
    client_token = __import__("secrets").token_urlsafe(32)
    credentials = (upstream_key, client_token)
    ledger = CallLedger()
    server = SpikeHTTPServer(
        ("127.0.0.1", 0), credentials, client_token, upstream_key,
        artifacts, ledger)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    proxy_url = f"http://127.0.0.1:{server.server_port}/v1"
    workspace, pipeline = _prepare_workspace(proxy_url)
    (artifacts / "materialized-pipeline.yaml").write_text(
        pipeline.read_text(encoding="utf-8"), encoding="utf-8")
    child_env = dict(os.environ)
    child_env["OPENAI_API_KEY"] = client_token
    child_env["OPENHANDS_SUPPRESS_BANNER"] = "1"
    started = time.monotonic()
    timed_out = False
    process = subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "--child", str(workspace)],
        cwd=HERE.parent.parent.parent,
        env=child_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    try:
        output, _ = process.communicate(timeout=RUN_TIMEOUT_SECONDS)
        return_code = process.returncode
    except subprocess.TimeoutExpired:
        timed_out = True
        _stop_process(process)
        output, _ = process.communicate(timeout=10)
        return_code = process.returncode
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    elapsed = time.monotonic() - started
    safe_output = sanitize_text(output, credentials)
    (artifacts / "run.txt").write_text(safe_output, encoding="utf-8")
    for name in ("exploration-findings.json", "last-error.md"):
        source = workspace / "state" / name
        if source.is_file():
            text = sanitize_text(source.read_text(encoding="utf-8"), credentials)
            (artifacts / name).write_text(text, encoding="utf-8")
    ledger.write(artifacts / "calls.json")
    run_record = {
        "fixture_revision": revision,
        "workspace": str(workspace),
        "source_access": "fixture is a read-only Docker companion; workspace mount is read-only",
        "pipeline_exit_code": return_code,
        "pipeline_timed_out": timed_out,
        "hard_run_timeout_seconds": RUN_TIMEOUT_SECONDS,
        "per_call_timeout_seconds": CALL_TIMEOUT_SECONDS,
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
        "pipeline_exit_code": return_code,
        "timed_out": timed_out,
        "forwarded_llm_calls": ledger.forwarded_calls,
        "elapsed_seconds": round(elapsed, 3),
    }))
    return return_code if return_code is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())

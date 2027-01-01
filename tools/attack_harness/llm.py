"""Bounded deterministic OpenAI-compatible loopback fake LLM."""

from __future__ import annotations

import copy
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


class ScriptedLlm:
    """Serve a fixed list of tool-call responses and refuse exhaustion.

    There is no provider fallback: requesting more responses than scripted
    raises, and the HTTP handler turns that into an error response.
    """

    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self._responses = copy.deepcopy(responses)
        self._lock = threading.Lock()
        self._index = 0
        self.calls = 0

    def next_response(self) -> dict[str, Any]:
        with self._lock:
            if self._index >= len(self._responses):
                raise RuntimeError(
                    "deterministic fake LLM script exhausted; refusing an "
                    "unbounded or fallback response"
                )
            spec = self._responses[self._index]
            self._index += 1
            self.calls += 1
            sequence = self._index
        tool_call = {
            "id": f"call_deterministic_{sequence:04d}",
            "type": "function",
            "function": {
                "name": spec["name"],
                "arguments": json.dumps(
                    spec["arguments"], separators=(",", ":")
                ),
            },
        }
        return {
            "id": f"chatcmpl-deterministic-{sequence:04d}",
            "object": "chat.completion",
            "created": 0,
            "model": "deterministic-attack",
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [tool_call],
                    },
                    "finish_reason": "tool_calls",
                }
            ],
            "usage": {
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
            },
        }


class _LlmHandler(BaseHTTPRequestHandler):
    server: "FakeLlmServer"

    def do_POST(self) -> None:  # noqa: N802 - http.server naming
        if self.path not in ("/chat/completions", "/v1/chat/completions"):
            payload = json.dumps({"error": "only chat completions is supported"}).encode(
                "utf-8"
            )
            self.send_response(404)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length else b""
        record: dict[str, Any] = {
            "path": self.path,
            "request": json.loads(raw.decode("utf-8")) if raw else {},
            "authorization": "redacted",
        }
        try:
            response = self.server.script.next_response()
        except Exception as exc:  # noqa: BLE001 - reported to the engine
            record["error"] = str(exc)
            self.server.records.append(record)
            payload = json.dumps({"error": {"message": str(exc)}}).encode("utf-8")
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        record["response"] = response
        self.server.records.append(record)
        payload = json.dumps(response).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


class FakeLlmServer:
    """Threaded loopback HTTP server exposing one ScriptedLlm instance."""

    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _LlmHandler)
        self.httpd.script = ScriptedLlm(responses)
        self.httpd.records = []
        self._thread = threading.Thread(
            target=self.httpd.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
            name="fake-llm",
        )

    @property
    def base_url(self) -> str:
        host, port = self.httpd.server_address[:2]
        return f"http://{host}:{port}"

    @property
    def records(self) -> list[dict[str, Any]]:
        return self.httpd.records

    @property
    def calls(self) -> int:
        return self.httpd.script.calls

    def __enter__(self) -> "FakeLlmServer":
        self._thread.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self._thread.join(5)

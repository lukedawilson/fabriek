"""The rendered policy runs the real core proxy entrypoint end to end."""

from __future__ import annotations

import http.server
import json
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from fabriek.plugin import BackendConfigurationError, PluginConfig
from fabriek_kubernetes.cluster.gateway import ConfigMapState
from fabriek_kubernetes.egress.profiles import EgressProfileCatalog
from fabriek_kubernetes.egress.proxy import EgressProxyInstaller
from fabriek_kubernetes.identity import ResourceIdentity
from fabriek_kubernetes.settings import SettingsResolver
from tests.support.unit15_fake_gateway import FakeClusterGateway

_IMAGE = "registry.example/proxy@sha256:" + "a" * 64
_SOURCE = (Path(__file__).resolve().parents[1] / "src" / "fabriek" / "core"
           / "execution")


def _settings():
    return SettingsResolver().resolve(PluginConfig({
        "kubeconfig_content": "clusters: []", "namespace": "fabriek",
        "storage_class": "standard", "image": _IMAGE,
        "transfer_image": _IMAGE, "proxy_image": _IMAGE,
        "egress_profile": "work",
        "egress_profiles": {"work": {"targets": ["example.com"]}}}))


def _identity():
    return ResourceIdentity(run="run", session="sess", entry="run",
                            namespace="fabriek")


def _reference(generation: str, *, expires: int | None = None) -> ConfigMapState:
    expiry = expires if expires is not None else int(time.time()) + 60
    return ConfigMapState(
        name="ref", resource_version="1",
        data={"state": "active", "expiresAt": str(expiry),
              "profileLabel": "work", "profileGeneration": generation},
        labels={"fabriek.io/role": "run-reference",
                "fabriek.io/profile": "work"})


def test_check_generation_accepts_match_and_rejects_a_live_mismatch():
    settings = _settings()
    profile = EgressProfileCatalog.from_settings(settings).get("work")
    gateway = FakeClusterGateway()
    installer = EgressProxyInstaller(gateway, settings, _identity())
    gateway.config_maps["ref"] = _reference(profile.digest)
    installer.check_generation(profile)
    gateway.config_maps["ref"] = _reference("other")
    with pytest.raises(BackendConfigurationError):
        installer.check_generation(profile)


def test_check_generation_ignores_an_expired_reference():
    settings = _settings()
    profile = EgressProfileCatalog.from_settings(settings).get("work")
    gateway = FakeClusterGateway()
    installer = EgressProxyInstaller(gateway, settings, _identity())
    gateway.config_maps["ref"] = _reference("other", expires=1)
    installer.check_generation(profile)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _raw(port: int, request: bytes) -> bytes:
    with socket.create_connection(("127.0.0.1", port), timeout=2.0) as sock:
        sock.sendall(request)
        chunks = []
        while True:
            data = sock.recv(4096)
            if not data:
                break
            chunks.append(data)
    return b"".join(chunks)


def test_policy_file_entrypoint_allows_and_denies(tmp_path):
    class _Target(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = b"proxied"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Target)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    proc = None
    try:
        target_port = server.server_address[1]
        policy_file = tmp_path / "policy.json"
        policy_file.write_text(json.dumps({
            "class": "allowlist",
            "targets": [{"host": "127.0.0.1"}]}), encoding="utf-8")
        events = tmp_path / "events.jsonl"
        port = _free_port()
        proc = subprocess.Popen(
            [sys.executable, str(_SOURCE / "egress_proxy.py"),
             "--policy-file", str(policy_file), "--events", str(events),
             "--host", "0.0.0.0", "--port", str(port)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        deadline = time.monotonic() + 8.0
        while True:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    break
            except OSError:
                if time.monotonic() >= deadline:
                    raise AssertionError("entrypoint did not bind")
                time.sleep(0.05)
        allowed = _raw(
            port,
            (f"GET http://127.0.0.1:{target_port}/ HTTP/1.1\r\n"
             "Host: 127.0.0.1\r\n\r\n").encode())
        denied = _raw(
            port,
            b"GET http://denied.example/ HTTP/1.1\r\n"
            b"Host: denied.example\r\n\r\n")
        assert b"200" in allowed and b"proxied" in allowed
        assert b"403" in denied
    finally:
        if proc is not None:
            proc.terminate()
            proc.wait(timeout=5)
        server.shutdown()
    records = [json.loads(line) for line in events.read_text().splitlines()]
    assert any(r["hostname"] == "127.0.0.1" and r["allowed"] is True
               for r in records)
    assert any(r["hostname"] == "denied.example" and r["allowed"] is False
               for r in records)

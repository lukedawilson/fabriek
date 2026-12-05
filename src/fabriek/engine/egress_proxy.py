"""Hand-rolled asyncio egress proxy (unit-5, ID-1).

The enforcement point on all platforms (BR-5): a per-policy HTTP(S) forward
proxy, loopback-bound on an ephemeral port, stdlib-only. It matches the
request hostname (CONNECT target) per connection against the expanded policy
(BR-6); an unmatched hostname is denied and logged as an enforcement event.
"""

from __future__ import annotations

import argparse
import asyncio
import ipaddress
import json
import socket
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

if __package__:
    from .egress_policy import EgressPolicy, TargetEntry, match_target
else:  # standalone container-mode entrypoint (run as a script)
    from egress_policy import EgressPolicy, TargetEntry, match_target


# The cluster modes retain only a bounded window of enforcement events for
# local inspection; stdout is the durable stream (deployment logging owns it).
MAX_EVENTS = 1024


@dataclass(frozen=True)
class EnforcementEvent:
    """One connection decision (BR-6.2, SECURITY-02): allowed or denied."""

    hostname: str
    allowed: bool
    timestamp: str = ""


# Transition and shared-address ranges ``ipaddress.is_global`` does not fully
# reject on its own (084 cluster trust boundary).
_NON_PUBLIC_V4 = tuple(ipaddress.ip_network(value) for value in (
    "100.64.0.0/10",      # carrier-grade NAT
    "192.0.0.0/24",       # IETF protocol assignments
    "192.0.2.0/24",       # documentation
    "198.18.0.0/15",      # benchmarking
    "198.51.100.0/24",    # documentation
    "203.0.113.0/24",     # documentation
))
_NON_PUBLIC_V6 = tuple(ipaddress.ip_network(value) for value in (
    "64:ff9b::/96",       # NAT64
    "2001:db8::/32",      # documentation
    "2001::/32",          # Teredo
    "2002::/16",          # 6to4
))


def is_public_address(text: str) -> bool:
    """True only for a public global-unicast address (084, cluster modes).

    Rejects loopback, private, link-local, multicast, unspecified, reserved,
    shared CGNAT and documentation ranges, plus IPv4-mapped, NAT64, 6to4, and
    Teredo transition forms. The metadata endpoint (169.254.169.254) is
    link-local and therefore rejected.
    """
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return False
        if any(ip in network for network in _NON_PUBLIC_V6):
            return False
    else:
        if any(ip in network for network in _NON_PUBLIC_V4):
            return False
    if (ip.is_loopback or ip.is_private or ip.is_link_local
            or ip.is_multicast or ip.is_unspecified or ip.is_reserved):
        return False
    return ip.is_global


def resolve_public_address(host: str, resolver=None) -> str | None:
    """Resolve ``host`` and return one checked public address, or None.

    Every resolved address must be public global unicast; a single non-public
    answer rejects the request (no "pick the public one" fallback). The caller
    connects to the returned address so a second DNS answer cannot redirect
    the connection (DNS rebinding).
    """
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        return str(literal) if is_public_address(str(literal)) else None
    lookup = resolver or _default_resolver
    try:
        addresses = list(lookup(host))
    except OSError:
        return None
    if not addresses:
        return None
    if not all(is_public_address(address) for address in addresses):
        return None
    return addresses[0]


def _default_resolver(host: str) -> list[str]:
    infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    return sorted({info[4][0] for info in infos})


@dataclass
class EgressProxy:
    """A per-policy egress proxy. ``policy`` is the resolved EgressPolicy;
    ``events`` collects enforcement events (host-side, no secrets)."""

    policy: EgressPolicy
    events: list[EnforcementEvent] = field(default_factory=list)
    dial_rewrites: dict[str, str] = field(default_factory=dict)
    event_file: Path | None = None
    # 084 cluster modes: select the public-address filter and checked connect.
    # Local ``--policy`` mode leaves this False so loopback and dial rewrites
    # keep working exactly as before.
    cluster_filter: bool = False
    allow_public: bool = False
    stdout_events: bool = False
    resolver: object | None = None

    def __post_init__(self) -> None:
        self._server: asyncio.AbstractServer | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._port: int | None = None
        self._writers: set = set()
        self._closing = False

    @property
    def is_alive(self) -> bool:
        """True while the proxy's server thread is running."""
        return self._thread is not None and self._thread.is_alive()

    def start(self, host: str = "127.0.0.1", port: int = 0,
              bind_timeout: float = 5.0) -> int:
        """Bind the proxy on ``host:port`` (ephemeral when port=0) and serve
        in a background thread. Returns the bound port.

        ``bind_timeout`` bounds how long the bind may wait for the requested
        address to appear (the container-mode entrypoint binds an
        internal-network IP that is attached after the container starts)."""
        self._loop = asyncio.new_event_loop()

        def _run() -> None:
            asyncio.set_event_loop(self._loop)
            deadline = time.monotonic() + bind_timeout
            while True:
                try:
                    self._server = self._loop.run_until_complete(
                        asyncio.start_server(self._handle, host, port))
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.1)
            self._port = self._server.sockets[0].getsockname()[1]
            self._loop.run_forever()

        self._thread = threading.Thread(target=_run, daemon=True)
        self._thread.start()
        deadline = datetime.now().timestamp() + bind_timeout + 1.0
        while self._port is None:
            if not self._thread.is_alive():
                raise RuntimeError("egress proxy failed to bind")
            if datetime.now().timestamp() > deadline:
                raise RuntimeError(
                    f"egress proxy failed to bind within {bind_timeout}s")
            threading.Event().wait(0.01)
        return self._port

    def stop(self) -> None:
        """Stop the proxy and join its thread. Idempotent.

        ``Server.close`` and the writer teardown are not thread-safe, so they
        are scheduled onto the loop's own thread before it stops."""
        if self._loop is None:
            return
        self._closing = True
        loop = self._loop

        def _shutdown() -> None:
            if self._server is not None:
                self._server.close()
            for writer in list(self._writers):
                try:
                    writer.close()
                except Exception:
                    pass

        loop.call_soon_threadsafe(_shutdown)
        loop.call_soon_threadsafe(loop.stop)
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None
        try:
            loop.run_until_complete(loop.shutdown_asyncgens())
        except Exception:
            pass
        try:
            loop.close()
        except Exception:
            pass
        self._loop = None
        self._server = None
        self._port = None

    async def _handle(self, reader: asyncio.StreamReader,
                      writer: asyncio.StreamWriter) -> None:
        self._writers.add(writer)
        try:
            line = await reader.readline()
            if not line:
                return
            method, target, _version = _parse_request_line(line)
            if method.upper() == "CONNECT":
                await self._handle_connect(reader, writer, target)
            else:
                await self._handle_forward(reader, writer, target, line)
        except Exception:
            pass
        finally:
            self._writers.discard(writer)
            writer.close()

    async def _handle_connect(self, reader, writer, target: str) -> None:
        host, port = _split_host_port(target)
        # Pass the full host:port so a port-constrained entry can match the
        # exact connection it allows (BR-6); the bare host is still what we log.
        # ``allow_public`` is the worker proxy: any hostname after the address
        # checks, so the allowlist lookup is skipped.
        if not self.allow_public and not match_target(target, self.policy):
            self._record(host, False)
            _write(writer, b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
            return
        if self.cluster_filter:
            dial = resolve_public_address(host, resolver=self.resolver)
            if dial is None:
                self._record(host, False)
                _write(writer,
                       b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
                return
        else:
            dial = None
        self._record(host, True)
        # Drain the rest of the CONNECT request (the header block after the
        # request line). Clients send the whole request in one write, so the
        # headers are already buffered here; relaying them to the upstream as
        # if they were the first tunnel bytes corrupts the TLS handshake (the
        # upstream answers with a decode alert - the restore step's SSL
        # TLSV1_ALERT_DECODE_ERROR).
        await _drain_headers(reader)
        conn = await self._open(host, port, dial=dial)
        if conn is None:
            _write(writer, b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
            return
        _write(writer, b"HTTP/1.1 200 Connection Established\r\n\r\n")
        await writer.drain()
        upstream_reader, upstream_writer = conn
        await _relay_both(reader, writer, upstream_reader, upstream_writer)

    async def _handle_forward(self, reader, writer, target: str,
                              first_line: bytes) -> None:
        url = urlsplit(target)
        host = url.hostname or ""
        port = url.port or (443 if url.scheme == "https" else 80)
        # Match the host:port (not the bare host) so port-constrained entries
        # apply to absolute-URI requests too (BR-6).
        if not self.allow_public and not match_target(f"{host}:{port}",
                                                       self.policy):
            self._record(host, False)
            _write(writer, b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
            return
        if self.cluster_filter:
            dial = resolve_public_address(host, resolver=self.resolver)
            if dial is None:
                self._record(host, False)
                _write(writer,
                       b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
                return
        else:
            dial = None
        self._record(host, True)
        conn = await self._open(host, port, dial=dial)
        if conn is None:
            _write(writer, b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
            return
        upstream_reader, upstream_writer = conn
        path = url.path or "/"
        if url.query:
            path += "?" + url.query
        method = first_line.decode("latin-1").split(" ", 1)[0]
        upstream_writer.write(
            f"{method} {path} HTTP/1.1\r\n".encode("latin-1"))
        await _forward_headers(reader, upstream_writer, host)
        await _relay_both(reader, writer, upstream_reader, upstream_writer)

    def _record(self, hostname: str, allowed: bool) -> None:
        event = EnforcementEvent(
            hostname=hostname, allowed=allowed,
            timestamp=datetime.now(timezone.utc).isoformat())
        self.events.append(event)
        if len(self.events) > MAX_EVENTS:
            del self.events[0]
        if self.stdout_events:
            _write_stdout_event(event)
        if self.event_file is not None:
            _append_event_file(self.event_file, event)

    async def _open(self, host: str, port: int, *, dial: str | None = None):
        """Dial the upstream, applying the configured dial rewrite (D8) in
        local mode. In cluster mode the caller passes a checked address so the
        connection cannot follow a second DNS answer (rebinding)."""
        dial_host = dial if dial is not None else self.dial_rewrites.get(host, host)
        try:
            return await asyncio.open_connection(dial_host, port)
        except OSError:
            return None


def _parse_request_line(line: bytes) -> tuple[str, str, str]:
    parts = line.decode("latin-1").strip().split()
    if not parts:
        return "", "", ""
    if len(parts) == 1:
        return parts[0], "", ""
    return parts[0], parts[1], parts[2] if len(parts) > 2 else ""


def _split_host_port(target: str) -> tuple[str, int]:
    value = target.strip()
    if value.startswith("["):
        end = value.find("]")
        host = value[1:end]
        rest = value[end + 1:]
        port = int(rest[1:]) if rest.startswith(":") and rest[1:].isdigit() else 443
        return host, port
    if value.count(":") == 1:
        host, port = value.rsplit(":", 1)
        if port.isdigit():
            return host, int(port)
    return value, 443


def _write(writer: asyncio.StreamWriter, data: bytes) -> None:
    writer.write(data)



async def _forward_headers(reader, upstream, host: str) -> None:
    saw_host = False
    while True:
        line = await reader.readline()
        if not line or line in (b"\r\n", b"\n"):
            break
        if line.lower().startswith(b"host:"):
            saw_host = True
        upstream.write(line)
    if not saw_host:
        upstream.write(f"Host: {host}\r\n".encode("latin-1"))
    upstream.write(b"\r\n")
    await upstream.drain()


async def _drain_headers(reader) -> None:
    """Consume a request's header block (the lines after the request line,
    terminated by a blank line). The CONNECT path must not forward these to
    the upstream tunnel - only the post-200 bytes belong there."""
    while True:
        line = await reader.readline()
        if not line or line in (b"\r\n", b"\n"):
            break


async def _relay_both(client_reader, client_writer, upstream_reader,
                      upstream_writer) -> None:
    await asyncio.gather(
        _relay(client_reader, upstream_writer),
        _relay(upstream_reader, client_writer),
    )


async def _relay(src, dst) -> None:
    try:
        while True:
            data = await src.read(65536)
            if not data:
                break
            dst.write(data)
            await dst.drain()
    except Exception:
        pass
    finally:
        try:
            dst.write_eof()
        except Exception:
            pass



def _append_event_file(path: Path, event: EnforcementEvent) -> None:
    """Append one enforcement event to the mounted JSONL file (best-effort:
    a broken events file must never break enforcement)."""
    record = {
        "hostname": event.hostname,
        "allowed": event.allowed,
        "timestamp": event.timestamp,
    }
    try:
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, sort_keys=True) + "\n")
    except OSError:
        pass


def policy_to_json(policy: EgressPolicy) -> str:
    """Serialize a resolved policy for the container-mode entrypoint."""
    return json.dumps({
        "class": policy.policy_class,
        "targets": [{"host": t.host, "port": t.port} for t in policy.targets],
    }, sort_keys=True)


def policy_from_json(text: str) -> EgressPolicy:
    """Rebuild a resolved policy from the entrypoint's ``--policy`` JSON."""
    data = json.loads(text)
    return EgressPolicy(
        targets=tuple(
            TargetEntry(host=t["host"], port=t.get("port"))
            for t in data.get("targets", [])),
        policy_class=data.get("class", "allowlist"),
    )


def policy_from_profile_file(text: str) -> EgressPolicy:
    """Read one single-profile cluster document (``--policy-file``).

    Accepts a ``{"name": ..., "targets": ["host:port", ...]}`` object (what
    deploy renders per profile) or a bare list of target strings. Hostnames
    must carry explicit ports, matching the operator profile contract.
    """
    data = json.loads(text)
    if isinstance(data, dict):
        raw_targets = data.get("targets") or []
    elif isinstance(data, list):
        raw_targets = data
    else:
        raise ValueError("profile file must be an object or a list")
    targets = []
    for raw in raw_targets:
        if not isinstance(raw, str) or raw.count(":") != 1:
            raise ValueError(f"profile target {raw!r} must be host:port")
        host, port = raw.rsplit(":", 1)
        if not port.isdigit() or not 1 <= int(port) <= 65535:
            raise ValueError(f"profile target {raw!r} has an invalid port")
        targets.append(TargetEntry(host=host, port=int(port)))
    return EgressPolicy(targets=tuple(targets), policy_class="allowlist")


def _write_stdout_event(event: EnforcementEvent) -> None:
    record = {
        "hostname": event.hostname,
        "allowed": event.allowed,
        "timestamp": event.timestamp,
    }
    print(json.dumps(record, sort_keys=True), flush=True)


def main(argv: list[str] | None = None) -> int:
    """Entrypoint for both local and cluster proxy modes.

    ``--policy`` is the local per-step policy (loopback and dial rewrites
    preserved); ``--policy-file`` selects one cluster profile and enables the
    public-address filter; ``--allow-public`` is the trusted worker proxy,
    permitting any hostname after the same address checks.
    """
    parser = argparse.ArgumentParser(description="fabriek egress proxy")
    parser.add_argument("--policy")
    parser.add_argument("--policy-file")
    parser.add_argument("--allow-public", action="store_true")
    parser.add_argument("--events", required=True)
    parser.add_argument("--dial-rewrites", default="{}")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--bind-timeout", type=float, default=5.0)
    args = parser.parse_args(argv)

    selected = [args.policy is not None, args.policy_file is not None,
                args.allow_public]
    if sum(1 for chosen in selected if chosen) != 1:
        parser.error("exactly one of --policy, --policy-file, --allow-public "
                     "is required")
    cluster_filter = False
    allow_public = False
    if args.policy is not None:
        policy = policy_from_json(args.policy)
    elif args.policy_file is not None:
        policy = policy_from_profile_file(
            Path(args.policy_file).read_text(encoding="utf-8"))
        cluster_filter = True
    else:
        policy = EgressPolicy(policy_class="browser")
        cluster_filter = True
        allow_public = True
    if args.events == "-":
        stdout_events = True
        event_file = None
    else:
        stdout_events = False
        event_file = Path(args.events)
    proxy = EgressProxy(
        policy=policy,
        dial_rewrites=json.loads(args.dial_rewrites),
        event_file=event_file,
        cluster_filter=cluster_filter,
        allow_public=allow_public,
        stdout_events=stdout_events,
    )
    proxy.start(host=args.host, port=args.port, bind_timeout=args.bind_timeout)
    threading.Event().wait()
    return 0


if __name__ == "__main__":
    sys.exit(main())

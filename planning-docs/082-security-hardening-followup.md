# Security hardening follow-up - Plan

> **Status: COMPLETED**

**Goal:** Close the four remaining security workstreams from the advanced-security triage and the eight open default-branch code-scanning alerts: stop notification secrets reaching logs, remove URL-path taint from the submission client, replace the regex-based asset routes with an exact file lookup, and move the viz login to opaque server-side sessions.

**Size:** Medium. Four localized production changes plus a test-helper migration for the cookie change. No database schema or public API change. The viz Deployment gains a Recreate strategy because sessions are in-memory.

**Tech stack:** Python 3.12 in `src/fabriek/cluster/`, `src/fabriek/viz/` and `src/fabriek/engine/isolation.py`; standard-library HTTP/cookie/secrets support; pytest; Docker command-payload tests.

## Evidence

PR #3 is at `11d9e4e15be531da1975ad18cf300e6d8ea5cf9b`. Its review-thread query returns 99 threads: 91 are resolved (the 30 Copilot threads from review `6176805272` and 61 earlier threads from plans 078 and 081), and the 8 unresolved threads are all authored by `github-advanced-security`.

The triage verdicts that drive this plan:

| Thread comment | Location | Scanner finding | Triage |
|---|---|---|---|
| `4792210161` | `src/fabriek/cluster/workers.py:320-322` | Partial SSRF | Valid taint, low practical risk, fix as path validation |
| `4792210247` | `src/fabriek/viz/cluster_views.py:586` | Polynomial regex | False positive; remove the regex while fixing the route |
| `4792210299` | `src/fabriek/viz/cluster_views.py:597` | Path expression | False positive; remove the path join while fixing the route |
| `4792210375` | `src/fabriek/viz/cluster_views.py:604` | Polynomial regex | False positive; remove the regex while fixing the route |
| `4792210453` | `src/fabriek/viz/cluster_views.py:608` | Path expression | False positive; remove the path join while fixing the route |
| `4792210525` | `src/fabriek/viz/cluster_views.py:635` | HTTP response splitting | False positive under `quote`; opaque sessions remove the tainted value |
| `4792210593` | `src/fabriek/viz/cluster_views.py:635` | Cookie injection | False positive under `quote`; opaque sessions remove the tainted value |
| `4797897462` | `src/fabriek/cluster/notify.py:97` | Secret disclosure in logs | Valid, fix with a sanitized failure detail |

The eight open default-branch alerts to fold in, with their current default-branch locations:

1. `py/polynomial-redos` at `src/fabriek/viz/server.py:603` (high).
2. `py/incomplete-url-substring-sanitization` at `tests/test_055_recipes.py:121` (high).
3. `py/incomplete-url-substring-sanitization` at `tests/test_055_recipes.py:122` (high).
4. `py/incomplete-url-substring-sanitization` at `tests/test_055_recipes.py:127` (high).
5. `py/incomplete-url-substring-sanitization` at `tests/test_055_recipes.py:183` (high).
6. `py/incomplete-url-substring-sanitization` at `tests/test_055_recipes.py:184` (high).
7. `py/path-injection` at `src/fabriek/viz/server.py:614` (high).
8. `py/overly-permissive-file` at `src/fabriek/engine/isolation.py:1164` on the default branch; the same `os.chmod(events_host, 0o666)` is at line 1182 in this worktree at `11d9e4e` (high).

Current code facts:

- `TeamsNotifier.notify` catches exceptions from the opener and response inside its `try`, logs `exc`, and returns `str(exc)` in `DeliveryResult.detail` (`src/fabriek/cluster/notify.py:86-100`). It constructs `urllib.request.Request` at :90 before that `try` at :93, so a malformed webhook value raises `ValueError` before the handler and escapes `notify`; the tenant webhook secret then reaches the log through `Worker._notify` at :1122-1144. `Worker._notify` also logs raw exceptions on setup and delivery failure.
- `ApiClient._request` builds `urllib.request.Request(self.base_url + path, ...)` (`src/fabriek/cluster/workers.py:320-322`). Run-scoped methods interpolate `run_id` directly: `get_run` at :358-359, `heartbeat` at :361-365, `transition` at :368-373, `record_step` at :375-376, `clear_steps` at :378-382, `set_branch` at :384-386, `set_commit_sha` at :388-390, `cancel` at :392-393, and `delete_run` at :395-397.
- The CodeQL source is the viz request path: `cluster_views.py:650` reads `self.path`, :706 extracts the SSE run id, :709-710 extracts the page run id, and `RunApiStore.get_run` / `steps_for_run` / `events_for_run` call the shared `ApiClient` (`src/fabriek/cluster/api_client.py:82-99`). The API validates a submitted body run id at `api.py:213-217` with `validate_run_id` (`run_store.py:85-101`), but the read route at `api.py:435-446` does not call that validator, so the client helper is the actual guard. Generated ids are `uuid4().hex` (`run_store.py:421`); the host is fixed by `FABRIEK_API_URL`, and the remaining issue is path injection on the API host.
- `server.py` enforces `_VENDOR_NAME_RE = re.compile(r"[A-Za-z0-9._-]+\.(?:js|css)\Z")` at :50, checks it and `"/"` at :603, then opens `os.path.join(_VENDOR_DIR, name)` at :614. `cluster_views.py` imports that regex at :38, repeats the pattern at :585-597, and applies `_ASSET_NAME_RE = re.compile(r"[A-Za-z0-9._-]+\.js\Z")` plus the same join at :603-608. The regexes exclude separators and require `.js`/`.css`, so the path findings are not exploitable, but the pattern is duplicated and CodeQL cannot see the regex as a sanitizer.
- Existing traversal coverage is `tests/test_viz.py:671-676` (`/vendor/../server.py`, `%2e%2e`, `/vendor/sub/dir.js`) and `tests/test_cluster_views.py:249-256` (`/vendor/../secret`, `/assets/../secret`).
- `cluster_views.py` currently stores the viewer bearer token in the cookie. `_session_token` parses `fabriek_session` and unquotes it (`:528-537`); `_identity` treats the cookie value as the token (`:562-564`); `_login` writes `quote(token, safe="")` into `Set-Cookie` (`:621-635`); `_logout` clears the same cookie (`:639-645`). `TokenMap.identity_for_token` is the only token check (`src/fabriek/cluster/auth.py:70-96`). Tests currently send `fabriek_session=<viewer token>` directly in `tests/test_cluster_views.py:46-50,215-224,289,308,419-431,594` and `tests/test_cluster_sse.py:60-63`.
- Tests that exercise the login cookie itself are `tests/test_cluster_auth.py:205-242` and the malformed-cookie test at :309-328. The malformed-cookie test must keep returning a redirect after the session change; the login test must stop using the bearer token as the cookie value.
- `0o660` group-write access for a container running as `65534:65534` was probed locally on Docker 29.3.0 with a file owned by the host user and group `staff` (gid 20). `docker run --user 65534:65534 --group-add 20 -v <dir>:/data` wrote to a `0660` file successfully, and the file remained `660 luke:staff`. The current proxy payload uses `--user 65534:65534` (`PROXY_USER` at `isolation.py:98`) and has no `--group-add` (`docker_proxy_payload` at :603-644).
- The default-branch test-only alerts are exact tuple-membership assertions (`host in tuple`) that CodeQL classifies as substring sanitization: `tests/test_055_recipes.py:121,122` check `index.crates.io` and `static.crates.io`; :127-128 checks the NuGet blob CDN; :183-184 checks GitHub Packages hosts. `EGRESS_PRESETS["package-registries"]` is a tuple of exact host strings (`src/fabriek/engine/presets.py:17-35`), so `count(host) == 1` preserves the exact-membership intent without a URL substring sanitizer.

## Files

**Create:**
- `tests/test_viz_assets.py` (unit coverage for the exact flat-file lookup, including traversal, symlink, suffix, and allowlist cases).

**Modify:**
- `src/fabriek/cluster/notify.py` (sanitize the delivery-failure log and `DeliveryResult.detail`).
- `src/fabriek/cluster/workers.py` (validate and encode run ids in every `ApiClient` path; sanitize `_notify` setup and delivery logs).
- `src/fabriek/cluster/api_client.py` (`RunApiStore.get_run` treats an invalid run id as not found instead of raising through the HTTP handler).
- `src/fabriek/cluster/auth.py` (add the opaque `SessionMap` with a TTL and a per-identity bound; one viewer cannot evict another viewer's sessions).
- `src/fabriek/viz/cluster_views.py` (use `SessionMap`; set and clear an opaque cookie; revalidate SSE sessions; use the shared flat-file lookup; update the module docstring).
- `src/fabriek/viz/server.py` (add the exact flat-file lookup; use it for vendor serving; remove `_VENDOR_NAME_RE`).
- `src/fabriek/cluster/manifests/50-viz.yaml` (add `strategy: {type: Recreate}` so a rollout never runs two in-memory session maps).
- `src/fabriek/engine/isolation.py` (prepare the egress events file under one loud AE-SBX-020 handler; use the file's actual `st_gid` for `--group-add`; run a real append probe in the proxy image with the same mount and group before starting the proxy; keep the injectable chmod seam).
- `tests/test_notify.py` (sentinel secret absent from logs and `DeliveryResult.detail`).
- `tests/test_workers.py` (invalid and valid `ApiClient` run-id paths; `_notify` sentinel log test).
- `tests/test_cluster_auth.py` (`SessionMap` creation, expiry, deletion, per-identity cap and no cross-identity eviction; opaque login cookie; logout invalidation; existing malformed-cookie behavior).
- `tests/test_cluster_views.py` (login helper for test requests; cookie scoping and deployed-viz forwarding; vendor allowlist and missing-manifest behavior).
- `tests/test_cluster_sse.py` (login helper for the SSE cookie; logout and expiry close a live stream).
- `tests/test_viz.py` (vendor route returns 404 for rejected names, missing manifest, and on-disk files absent from the manifest; valid files still serve).
- `tests/test_055_recipes.py` (replace the five membership assertions with exact `count` checks).
- `tests/test_isolation.py` (proxy payload carries the events file's actual group; events file is `0660` and has no world-write bit; missing group fails fast; injected mkdir/touch/chmod failure is loud; the append probe runs before the proxy and its failure aborts the start).
- `tests/test_isolation_integration.py` (the startup append probe and a real proxied request both write to the mounted file under the configured group).
- `tests/test_cli_cluster.py` (the viz Deployment uses the Recreate strategy).
- `docs/setup.md` (AE-SBX-020 row now names both permanent failures, a missing events-file group and events preparation or append-probe failure, and tells the reader to inspect the message for the exact cause).
- `src/fabriek/engine/agent_error_guide.md` (AE-SBX-020 Meaning and Correct response cover both permanent failures, with retry reserved for transient start/attach failures).
- `aidlc-docs/construction/unit-6/code/reporting-and-viz.md` (notification logging and opaque-session behavior).
- `aidlc-docs/construction/unit-6/functional-design/business-logic-model.md` (viewer identity is held server-side).
- `aidlc-docs/construction/unit-6/functional-design/domain-entities.md` (cookie holds an opaque session id, not the bearer token).
- `aidlc-docs/construction/unit-6/functional-design/frontend-components.md` (same session contract).
- `aidlc-docs/construction/unit-6/code/deployment.md` (the viz Recreate rollout briefly removes the endpoint and invalidates every session; browsers must log in again).

**Delete:** none.

**Read (context only):**
- `src/fabriek/viz/assets/text-input.js` (the login markup stays unchanged; the text-input shim is already packaged and accessible; the cluster login form is rendered by `render_login` in `cluster_views.py:360-372`).
- `src/fabriek/engine/egress_proxy.py` (the proxy appends JSONL records to the mounted events path; no proxy protocol change is planned; the startup append probe runs a separate one-shot container in the same image rather than changing the proxy entrypoint).

## Design

### 1. Notification failures never log exception text

`TeamsNotifier.notify` moves `urllib.request.Request` construction inside the `try`, then catches every constructor/opener/response exception and logs only non-sensitive context:

```python
except Exception as exc:
    self._log.error(
        "teams notification failed for run %s (%s): %s",
        run.get("run_id"), event_type, type(exc).__name__)
    return DeliveryResult(event_type, False, "delivery failed")
```

`Worker._notify` uses two different sanitised shapes. The setup catch (`workers.py:1128-1130`) covers notifier construction and secret resolution. Those failures are `StepExecutionError` or `SecretResolutionError` and name the ref key and provider, not the webhook. Log `run_id`, `event_type`, the safe declared ref name (`teams_webhook_ref` when present, otherwise `webhook`), and `type(exc).__name__`; never log `str(exc)` or the raw exception. The delivery catch (`workers.py:1142-1144`) and `TeamsNotifier.notify` log only the run id, event type, and exception class. Move the `Request` construction into the `notify` try so a malformed webhook is caught by the notifier's delivery catch at `workers.py:1139-1144`, not by the setup catch. Do not attempt to redact only `self.webhook_url`: a malformed URL is not the only exception shape, and a redaction of one exact string can miss encoded or wrapped variants. A generic failure detail is correct because the worker ignores `DeliveryResult` entirely and only the tests read `.delivered`; no caller reads `.detail`.

Rejected alternative: logging `repr(exc)` after replacing the URL. That still risks logging other secret fragments and gives a false sense that every exception form is covered.

### 2. Run ids are validated and quoted in one path builder

Add `import re` to `workers.py` (it is not imported today), a dedicated `InvalidRunIdError(ValueError)`, and a strict run-path segment helper beside `ApiClient`:

```python
_RUN_PATH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

def run_path_segment(run_id: str) -> str:
    text = str(run_id)
    if not _RUN_PATH_RE.fullmatch(text) or text in {".", ".."}:
        raise InvalidRunIdError(
            f"invalid run id for an API path: {text!r}")
    return urllib.parse.quote(text, safe="")
```

Every run-scoped method uses `f"/runs/{run_path_segment(run_id)}..."`, including `get_run`, `heartbeat`, `transition`, `record_step`, `clear_steps`, `set_branch`, `set_commit_sha`, `cancel`, and `delete_run`. A slash, backslash, query marker, fragment, CR/LF, or dot-segment is rejected before a `Request` is built. Valid ids are unchanged after quoting.

`RunApiStore.get_run` catches only `InvalidRunIdError` and returns `None`, so a malformed viewer URL renders the existing 404 path instead of a 500. This catch is additive: the existing mapping from `ApiClientError(status=404)` to `None` at `api_client.py:85-88`, pinned by `tests/test_cluster_views.py:546-560`, stays unchanged. It must not catch a plain `ValueError`: `ApiClient._request` also raises `ValueError` from `urllib.request.Request` when `FABRIEK_API_URL` is malformed, and that startup/config error must stay loud. `steps_for_run` and `events_for_run` are only called after a valid run is found, so they do not need a second catch. The worker's own run ids come from the API and pass the same path builder.

Rejected alternative: relying on the API's `validate_run_id` only. The client is the taint sink, and the viz calls it with a path segment before the API sees it. Rejected alternative: `urljoin`, because a `//host` value can change the authority.

### 3. Asset serving uses an exact flat-file lookup

Add one function in `src/fabriek/viz/server.py`:

```python
def flat_asset_path(root: str, name: str, *,
                    suffixes: tuple[str, ...],
                    allowed: set[str] | None = None) -> str | None:
    if allowed is not None and name not in allowed:
        return None
    try:
        with os.scandir(root) as entries:
            for entry in entries:
                if entry.name != name:
                    continue
                if not entry.is_file(follow_symlinks=False):
                    return None
                if not name.endswith(suffixes):
                    return None
                return entry.path
    except OSError:
        return None
    return None
```

The function never joins a user string into a path. It compares the requested name against entries returned by `os.scandir`, rejects directories and symlinks, requires a declared suffix, and optionally requires the name to be in the vendor manifest allowlist. Both `server.py._vendor_file` and `cluster_views.py._vendor_file` call it with `_VENDOR_DIR`, `(".js", ".css")` and `set(_vendor_files())`; `cluster_views._local_asset` calls it with `_ASSET_DIR` and `(".js",)`. The two vendor handlers keep their existing `try/except OSError` around `_vendor_files()` and return 404 when the manifest is unreadable; a missing manifest must not become a 500. The asset route returns its existing 404 when the helper returns `None`.

Remove `_VENDOR_NAME_RE` from `server.py`, remove `_ASSET_NAME_RE` and the unused `re` import from `cluster_views.py`, and drop `_VENDOR_NAME_RE` from the `cluster_views` import. Keep `_VENDOR_DIR` and `_vendor_files` because the themes CSS and the vendor allowlist still use them. Add a route test with a real `.js` file present in the served directory but absent from the manifest for both vendor handlers, so a forgotten `allowed=set(_vendor_files())` is caught. `cluster_views.py:38` imports `_vendor_files` by value, so the cluster route test patches `cluster_views._vendor_files`; the server route test patches `server._vendor_files` separately. This clears the PR alerts at `cluster_views.py:586/597/604/608` and the default-branch alerts at `server.py:603/614` without relying on a regex check CodeQL cannot model.

Rejected alternative: keeping the regex and adding an explicit `..` check. It still leaves the `os.path.join` path expression and duplicates the policy in two handlers. Rejected alternative: `Path(name).resolve()` with a containment check. It keeps the tainted name in the path expression and is harder to prove correct across symlinks.

### 4. Test-only URL assertions use exact preset membership

In `tests/test_055_recipes.py`, replace the five membership assertions with exact membership checks on the tuple:

```python
targets = EGRESS_PRESETS["package-registries"]
assert targets.count("index.crates.io") == 1
assert targets.count("static.crates.io") == 1
assert targets.count("nugetregistryv2prod.blob.core.windows.net") == 1
assert targets.count("nuget.pkg.github.com") == 1
assert targets.count("pkg-containers.githubusercontent.com") == 1
```

The assertions still prove the preset contains each exact host and now reject a duplicate entry as well. This closes default-branch alerts 2 through 6. The tests remain local data assertions; no production URL parsing changes.

Rejected alternative: dismissing the alerts as test-only. The user asked for them folded in, and an exact count is both clearer and scanner-clean. Rejected alternative: asserting the entire tuple, which would make every unrelated preset addition a test failure.

### 5. Login uses opaque server-side sessions

Add `SessionMap` to `src/fabriek/cluster/auth.py`, next to `TokenMap`:

```python
SESSION_TTL_SECONDS = 12 * 60 * 60
MAX_SESSIONS_PER_IDENTITY = 8

class SessionMap:
    def __init__(self, *, ttl_seconds=SESSION_TTL_SECONDS,
                 max_sessions_per_identity=MAX_SESSIONS_PER_IDENTITY,
                 clock=time.monotonic): ...
    def create(self, identity: Identity) -> str: ...
    def identity(self, session_id: str | None) -> Identity | None: ...
    def delete(self, session_id: str | None) -> None: ...
```

`create` generates `secrets.token_urlsafe(32)`, retries on collision, stores `(identity, expires_at, insertion_order)` under a `threading.Lock`, and purges expired entries before inserting. It bounds sessions per identity key `(tenant_id, owner_id, role, scope)`: when that identity already holds `MAX_SESSIONS_PER_IDENTITY` live sessions, it evicts only its own oldest session. A second viewer, or a second token for the same viewer, can therefore never evict another viewer's session. Total memory is bounded by the configured identity count times the per-identity cap, and there is no global oldest-entry eviction. `identity` returns `None` for an empty, unknown, or expired id and deletes an expired entry. `delete` removes the id and is idempotent. The TTL is 12 hours absolute, not sliding.

The map is in memory only: a viz restart invalidates every session, and multiple viz replicas do not share sessions. The deployed viz remains a single process, and `50-viz.yaml` gains `strategy: {type: Recreate}` so a rollout does not create a second pod with a different session map during the surge. A Recreate rollout briefly removes the viz endpoint and invalidates every session, so browsers must log in again; `aidlc-docs/construction/unit-6/code/deployment.md` records that operator-visible outage. Existing browser cookies that still contain a bearer token are not valid session ids and will be redirected to `/login` once after the upgrade; that is the deliberate migration, not a fallback.

`cluster_views._handler_class` gains a `sessions: SessionMap` parameter. `_identity` becomes:

```python
return sessions.identity(_session_id(self.headers.get("Cookie")))
```

`_session_id` parses `fabriek_session` with `SimpleCookie` and returns the raw opaque value. It keeps the current exception guard around `SimpleCookie.load`: a malformed Cookie header (for example `Cookie: fabriek_session=x; a(b=1`) must return no session and redirect to login, not raise through `_identity` and return a 500. `_login` creates a session and sets the cookie with `SimpleCookie`, preserving `HttpOnly`, `SameSite=Strict`, and `Path=/`; no bearer token is placed in the header. `_logout` deletes the session named by the current cookie and clears the cookie with `Max-Age=0`. `serve_cluster_viz` accepts an optional `session_map: SessionMap | None = None` and otherwise creates one per server; tests inject a `SessionMap` with a fake clock to exercise expiry. The handler class receives that one map.

`do_GET` resolves the session once through `_identity()` before it calls `_stream`, so an unknown or logged-out session is redirected or gets 401 before any SSE headers are written. It passes both the resolved identity and the session id into `_stream`. `_stream` sends the initial snapshot without a second identity check, then resolves `sessions.identity(session_id)` again at the top of every poll iteration before calling `run_snapshot`. If the session expired or logout deleted it, the next poll writes the existing terminal frame with `state: None` and returns, so a logged-out browser cannot keep reading a live run until the run ends. A logout racing the gap between `do_GET` and the first frame can therefore deliver one already-authorized initial frame, but never a second poll and never a header write after terminalization.

The cookie remains a browser-session cookie (no `Max-Age` on login) because that is the current behavior; the server-side 12-hour TTL is the hard limit. `Secure` is not added because the local viz runs over HTTP; deployments with TLS termination can add it separately. `serve_cluster_viz_api` continues to forward `Identity.token` from the session's stored identity, so per-viewer API authorization is unchanged.

This closes the response-splitting and cookie-injection alerts because the `Set-Cookie` value is now a server-generated opaque id, not a user-supplied token. It also removes the raw bearer token from browser storage.

Rejected alternative: keep the token in the cookie and rely on `quote`. It is safe against CRLF today but leaves the bearer token in the browser and keeps both scanner alerts alive. Rejected alternative: a signed cookie containing the token; it still exposes the token and needs a new signing key. Rejected alternative: a database-backed session table; no persistence requirement exists for a single-process viz and it would widen the unit.

### 6. Egress events are group-writable, never world-writable

Prepare the events file under one handler and use the file's actual group for the proxy. Add `events_group_flag(path)` beside `host_user_flag()` and a pure `require_events_group(value)` decision in `isolation.py`:

```python
def events_group_flag(path: Path) -> str | None:
    if not hasattr(os, "getgid"):
        return None
    return str(os.stat(path).st_gid)

def require_events_group(value: str | None) -> str:
    if value is None:
        raise SandboxError(
            "AE-SBX-020: egress proxy requires a usable events file group; use WSL2")
    return value
```

`_start_proxy_container` prepares the file in one `AE-SBX-020` handler. A failure in `parent.mkdir`, `touch`, the injected chmod, or `os.stat` is a permanent configuration failure naming the path; none of these may escape as a raw `OSError`:

```python
events_host = self._egress_events_path
try:
    events_host.parent.mkdir(parents=True, exist_ok=True)
    events_host.touch(exist_ok=True)
    self._chmod(events_host, 0o660)
    group_id = require_events_group(events_group_flag(events_host))
except OSError as exc:
    raise SandboxError(
        f"AE-SBX-020: cannot prepare egress events file {events_host}: {exc}") from exc
```

The group passed to the container is `os.stat(events_host).st_gid`, not `os.getgid()`: the file may be owned by a different group from the worker process, and the actual file group is the only value that can authorize an append to that mount. `docker_proxy_payload` gains `group_id: str | None = None` and appends `--group-add <group_id>` after `--user` when it is present; `_start_proxy_container` always passes the non-None value it resolved. The file is owned by the host user and its group, so the host can read it and the proxy, running as `65534:65534` with that supplementary group, can append.

Before the long-lived proxy starts, run a real append probe in the proxy image with the same identity and mount. `proxy_events_probe_payload(...)` is a one-shot `docker run --rm --network none --read-only --cap-drop ALL --user 65534:65534 --group-add <file-gid> -v <events_host>:/egress/events.jsonl <image> python3 -c '<open path O_WRONLY|O_APPEND and fsync>'`. `_probe_proxy_events_append` runs it synchronously. A nonzero exit raises `SandboxError` with `AE-SBX-020`, the events path, and the probe stderr; the actual proxy payload is never built or run. This is the startup append/write probe: a mode or payload assertion is not enough because a bind-mount group mismatch is only observable from inside the container.

The actual proxy then starts with the same `group_id`, and the file mode is `0660` rather than `0o666`. The mode change alone proves nothing about the container's ability to append; the probe is the proof. Keep the `chmod` call injectable for error-path tests: `DockerBackend.__init__` gains an optional `chmod: Callable[[str | Path, int], None] | None = None` defaulting to `os.chmod`, and `_start_proxy_container` calls `self._chmod(events_host, 0o660)`. This mirrors the existing `runner` seam and lets a test inject a failing callable without mocking file I/O in the test body.

On platforms where `os.getgid` is unavailable (native Windows), `events_group_flag()` returns `None`; `require_events_group` raises before the append probe and before the proxy starts. The supported Windows setup is WSL2 (`docs/setup.md:16-20`), where `os.getgid` exists. The probe, not a platform-name heuristic, decides whether a supported host can append.

The Docker integration test must prove a real proxy write, not just the payload, mode, or probe: after a proxied request, read `b._egress_events_path` before `b.close()` and assert it contains the target hostname. The probe itself covers append permission, but only the end-to-end write proves the proxy path. Run the probe and write check on WSL2 and at least one Linux-engine backend available in this environment (Docker Desktop's Linux VM, Colima, OrbStack, or podman); if a documented backend is not exercised, narrow `docs/setup.md` to the validated set rather than claiming it.

The AE-SBX-020 documentation must distinguish three causes, and it may now say the events-file failure happens before the proxy container starts because the append probe is synchronous and precedes the long-lived proxy.

- Missing events-file group (native Windows only, where `os.getgid` is unavailable): `require_events_group` raises before the probe and before `docker_proxy_payload`/`_runner.run`, so the proxy did not start and the command did not run. Meaning: the host has no group id the container can use. Correct response: permanent configuration failure; do not retry; use WSL2 (or another supported Unix host).
- Events-file preparation or append-probe failure: `mkdir`, `touch`, chmod, stat, or the one-shot append probe failed before the proxy started, so the proxy did not start and the command did not run. Meaning: the events file could not be prepared or appended by the proxy identity, naming the path and the probe stderr. Correct response: permanent configuration failure; do not retry; fix the file, directory, or group permissions named in the message. Do not give WSL2 advice for this cause on a Unix host.
- Transient proxy start or attach failure: retry once, as today; if it persists, report the AE-SBX-020 code.

`docs/setup.md` must name both permanent causes, direct the reader to the message, and reserve the daemon-stderr guidance for a transient start/attach cause, because the engine-generated failures are raised before a long-lived daemon exists.

Rejected alternative: keeping `0o666` because the state directory is host-private. The file is currently reachable under a default `0755` state directory and the finding is explicitly about the world-write bit. Rejected alternative: running the proxy as the host uid. It would make `0600` work but reduces the proxy's non-root isolation and changes a deliberate hardening choice.

### 7. Coverage of the PR and default-branch findings

| Finding | Decision |
|---|---|
| PR `4797897462` notification secret in logs | 1 |
| PR `4792210161` run-id URL taint | 2 |
| PR `4792210247`, `4792210299`, `4792210375`, `4792210453` asset regex/path | 3 |
| PR `4792210525`, `4792210593` cookie/header injection | 5 |
| Default 1, 7 server vendor regex/path | 3 |
| Default 2 to 6 test URL membership assertions | 4 |
| Default 8 world-writable egress events file | 6 |

## Dead code to remove

The dev agent MUST run its own sweep, not only verify the entries below: for every removed symbol, grep for siblings of the same kind (call sites, error-code members, tests, docs, scripts, and generated artifacts). This list is a floor, not the set.

- `src/fabriek/viz/server.py` `_VENDOR_NAME_RE` at :50 and its use at :603. The regex is replaced by `flat_asset_path`.
- `src/fabriek/viz/cluster_views.py` `_ASSET_NAME_RE` at :48, the `re` import at :22, and the `_VENDOR_NAME_RE` import at :38. Confirm no other `re.` call remains after the asset edit.
- `src/fabriek/viz/cluster_views.py` `_session_token` at :528-537 and the `unquote` import at :33. Keep `quote`: it is still used at :383 and :500 for run and reporting links. Sweep `quote(` before editing; only the cookie path stops quoting.
- `src/fabriek/viz/cluster_views.py` `os.path.join(_VENDOR_DIR, name)` at :597 and `os.path.join(_ASSET_DIR, name)` at :608. Both are replaced by the exact lookup.
- `src/fabriek/engine/isolation.py` `os.chmod(events_host, 0o666)` at :1182. The `0o666` mask is removed, not supplemented.
- `tests/test_cluster_views.py` and `tests/test_cluster_sse.py` cookie values that are viewer tokens. The helpers change; no test may keep a raw token in `fabriek_session`.
- `tests/test_cluster_auth.py` assertions that read the cookie value as the bearer token. The login test must use the captured opaque session id.
- `tests/test_055_recipes.py` membership assertions at :121, :122, :127-128, :183, and :184. Replace with exact `count` checks.

## Assumptions

- Verified: PR #3 at `11d9e4e` has 99 review threads: 91 resolved (30 from review `6176805272`, 61 earlier from plans 078 and 081) and 8 unresolved advanced-security threads. The thread IDs and locations above were read from the live GraphQL response.
- Verified: default-branch alerts 1 through 8 exist with the stated rules and locations; alert 8 is at `isolation.py:1164` on default-branch commit `403f64f`, while the same `0o666` code is at line 1182 in the worktree.
- Verified: `notify.py:86-100` constructs `Request` at :90 before the `try` at :93, interpolates `exc` into the log, and returns `str(exc)`; a malformed URL makes `urllib` raise a `ValueError` containing the full webhook string before that try.
- Verified: `ApiClient` interpolates the run id directly into nine request paths (`workers.py:358-397`), and the CodeQL source is the viz `self.path` flow at `cluster_views.py:650`, :706, and :709-710. The API's read route at `api.py:435-446` takes the path run id without `validate_run_id`, so the client helper is the actual guard.
- Verified: the vendor and asset regexes exclude path separators, require `.js`/`.css`, and the existing traversal tests cover `..` and subdirectories; the current regexes are linear on repeated hyphens (measured 0.849 ms for 500,000 characters for the vendor regex and 0.882 ms for the asset regex).
- Verified: `quote(token, safe="")` encodes CRLF to `%0D%0A`; the current cookie is safe from header splitting, which is why the triage calls the two cookie alerts false positives.
- Verified: `tests/test_055_recipes.py` checks exact host strings against a tuple; `EGRESS_PRESETS["package-registries"]` is defined at `presets.py:17-35`.
- Verified on macOS Docker 29.3.0 only: a `0660` host file was written from a `65534:65534` container with `--group-add` set to the host gid (gid 20, group `staff`), and the file remained `660 luke:staff`. This is not a WSL2 or Linux result.
- Verified: `cluster_views.py` currently derives every request identity from the `fabriek_session` cookie and no request header or query parameter is a viewer source.
- Verified: `os.stat(path).st_gid` is available on every supported Unix host and is the only group value that authorizes an append to that specific bind-mounted file. The plan uses the file's actual `st_gid`, not `os.getgid()`, for `--group-add`; native Windows without `os.getgid` remains unsupported and fails fast before the append probe.
- Verified: the local macOS Docker 29.3.0 probe wrote a `0660` file from a `65534:65534` container with `--group-add` set to the file's group; this is evidence for the mechanism, not for WSL2 or a Linux-engine backend.
- Unverified: Docker Desktop's Linux VM, WSL2, Colima, OrbStack, and podman all preserve a single-file bind mount's group and allow `--group-add` to append. The local probe was macOS Docker 29.3.0 only and CI is Ubuntu-only. Resolved by the real startup append probe and the proxied event-write integration check on WSL2 and at least one Linux-engine backend, or by narrowing the documented supported matrix in Verification 3 and 8 before default alert 8 is treated as closed.
- Unverified: the next CodeQL scan closes the seven scanner-backed PR threads named in Verification 10 and default alerts 1 through 8 after the code changes. The notification thread `4797897462` is an AI-scan finding, not a CodeQL alert; it is verified by the notifier sentinel tests. A surviving alert is treated as a finding, not waived.
- Backend tier: no frontend markup, CSS, or browser JavaScript changes are planned, so the frontend-development rules do not apply. The viz changes are server-side Python and cookie/HTTP behavior.

## Tests

- `tests/test_notify.py`:
  - Extend `test_delivery_failure_is_logged_and_does_not_raise` so the opener raises `OSError` containing a sentinel webhook URL; assert `delivered` is false, the generic log line is present, and the sentinel is absent from `caplog.text` and `result.detail`.
  - Add `test_malformed_webhook_url_is_sanitized`: `TeamsNotifier` with an invalid URL value raises no exception, returns `delivered=False`, and leaves the sentinel out of the log and detail. This exercises `Request` construction before the opener.
- `tests/test_workers.py`:
  - Add `test_api_client_rejects_pathlike_run_ids` parameterized across `get_run`, `heartbeat`, `transition`, `record_step`, `clear_steps`, `set_branch`, `set_commit_sha`, `cancel`, and `delete_run`; assert `InvalidRunIdError` before `urlopen` is called and no request is constructed.
  - Add `test_api_client_keeps_a_valid_run_id_path`: a fake opener captures the request URL and asserts `/runs/viewer-a` for a valid id.
  - Add `test_run_api_store_invalid_run_id_is_not_found`: `RunApiStore.get_run("../claim")` returns `None` without an HTTP call, while a malformed API base URL still raises the original `ValueError` and is not converted to a 404.
  - Add `test_notify_setup_failure_does_not_log_the_exception_text` and `test_notify_delivery_failure_does_not_log_the_exception_text`: a `notifier_factory` or fake notifier raises a sentinel-bearing exception; assert the sentinel is absent from the log in both catches. For the setup case also assert the sanitised log keeps `teams_webhook_ref` and the exception class name, so the diagnostic is not reduced to a bare type.
- `tests/test_cluster_auth.py`:
  - Add `test_session_map_creates_opaque_ids`: ids differ from the identity token and from each other; `identity(id)` returns the original `Identity`.
  - Add `test_session_map_expires_and_deletes`: inject `ttl_seconds` and a fake clock; after the clock advances the id returns `None`; `delete` is idempotent.
  - Add `test_session_map_caps_each_identity_not_the_whole_map`: fill the cap for viewer A and the cap for viewer B, then create one more for A; only A's oldest id is evicted, every B id still resolves, and a second token for B cannot evict A's sessions.
  - Add `test_one_identity_cannot_evict_another`: fill viewer B to the cap, then create sessions for viewer A; all B sessions remain until their own expiry.
  - Add `test_login_cookie_is_opaque_and_authenticates`: log in with `VIEWER_A`, assert the cookie does not contain `VIEWER_A.token`, assert the cookie value is a non-empty opaque id, use it for `/`, and assert `/` succeeds.
  - Add `test_logout_invalidates_the_session`: after logout, a request with the old session id redirects to `/login`.
  - Add `test_crafted_token_cannot_split_the_set_cookie_header`: a `TokenMap` entry whose token contains CRLF still logs in, but the `Set-Cookie` value contains no CR/LF and is not the token.
  - Keep `test_non_ascii_viz_cookie_redirects_to_login` and assert it still redirects after the opaque-session change.
  - Add `test_illegal_cookie_key_redirects_to_login`: send `Cookie: fabriek_session=x; a(b=1`, assert `SimpleCookie.load`'s `CookieError` does not escape and the request redirects to `/login` instead of returning a 500.
- `tests/test_cluster_views.py`:
  - Add a `_login(port, token)` helper that POSTs `/login` and returns the `fabriek_session` value from `Set-Cookie`.
  - Change `_get` to accept `token`; when present it calls `_login(port, token)` and sends the returned cookie. Update every `cookie=OWNER_1.token` call site to `token=OWNER_1.token`.
  - Update `test_deployed_viz_forwards_each_viewers_own_bearer` to log in each viewer and assert the recorder still sees `Bearer <viewer token>`.
  - Keep the asset route tests `test_vendor_assets_are_served`; add a request for a five-hundred-hyphen asset name and assert 404 without a long-running regex.
  - Add a missing-manifest 404 and a file-present-but-not-in-manifest 404 for the `cluster_views` vendor route by pointing both `server._VENDOR_DIR` and `cluster_views._VENDOR_DIR` at a temp directory. Because `cluster_views.py:38` imports `_vendor_files` by value, monkeypatch `cluster_views._vendor_files` to raise `OSError` for the missing-manifest case; the server route test monkeypatches `server._vendor_files` separately. Both handlers must return 404, not 500.
- `tests/test_cluster_sse.py`:
  - Add the same login helper and change `_read_stream` so `token=VIEWER.token` logs in first and sends the opaque session cookie.
  - Keep the missing-cookie and query-viewer tests returning 401.
  - Add `test_stream_terminalizes_after_logout` and `test_stream_terminalizes_after_session_expiry`: open a slow stream, delete or expire the session, and assert the next poll writes the terminal frame rather than serving another snapshot. For expiry, pass a `SessionMap` with a fake clock through the optional `serve_cluster_viz(session_map=...)` parameter.
  - Add `test_logout_between_identity_check_and_first_frame`: a session double returns a valid identity in `do_GET` and deletes the session before `_stream` writes its initial frame; assert the response still starts with HTTP 200 and the first snapshot, then the next poll writes only the terminal frame, with no exception and no header write after terminalization.
- `tests/test_viz_assets.py`:
  - `test_flat_asset_path_returns_an_exact_file`.
  - `test_flat_asset_path_rejects_traversal_and_absolute_names`.
  - `test_flat_asset_path_rejects_directories_and_other_suffixes`.
  - `test_flat_asset_path_requires_the_allowlist`.
  - `test_flat_asset_path_rejects_a_symlink`: create a symlink to an outside file and assert `None`; skip on platforms that cannot create symlinks.
- `tests/test_viz.py`:
  - Extend the server vendor route tests with a valid entry, a near-miss name, a long hyphen-only name, and the existing traversal cases; assert the valid file body is unchanged.
  - Add a missing-manifest test by pointing `server._VENDOR_DIR` at a temp directory without `manifest.json`, and a file-present-but-not-in-manifest test with a temp manifest that omits an on-disk `.js`; the server route returns 404, not 500.
- `tests/test_055_recipes.py`:
  - Replace the five membership assertions with exact `count(host) == 1` checks; no new test functions.
- `tests/test_isolation.py`:
  - `test_proxy_payload_adds_the_host_group`: `docker_proxy_payload(..., group_id="20")` contains `--group-add` followed by `20`; with `group_id=None` it does not.
  - `test_proxy_events_file_is_group_writable_not_world_writable`: start a proxy with the fake runner, assert `stat.S_IMODE(...) == 0o660`, and assert no `0o002` bit.
  - `test_require_host_group_rejects_none`: the pure `require_host_group(None)` raises `SandboxError` with `AE-SBX-020`; `require_host_group("20")` returns `"20"`. No platform monkeypatch is needed.
  - `test_events_group_is_the_files_actual_gid`: create a temp events file, assert `events_group_flag(path) == str(path.stat().st_gid)`, and assert it is not derived from the process gid by monkeypatching `os.getgid` to a different value. The payload asserts that same value follows `--group-add`.
  - `test_chmod_failure_is_loud`: inject the failing `chmod` callable through the new `DockerBackend` seam; the injected callable raises `OSError`; assert `SandboxError` names `AE-SBX-020` and the events path. Do not mock `os.chmod` or file I/O.
  - `test_mkdir_or_touch_failure_is_loud`: point the events path at a file under a non-directory parent or an injected failure; assert the same `AE-SBX-020` handler names the path rather than leaking a raw `OSError`. Cover the stat path too.
  - `test_events_append_probe_runs_before_the_proxy`: with the fake runner, assert the first `docker run` call is the one-shot probe with the actual group and mount, and the long-lived proxy payload follows only after a zero exit.
  - `test_events_append_probe_failure_aborts_the_start`: the fake runner returns nonzero for the probe with sentinel stderr; assert `SandboxError` contains `AE-SBX-020` and the events path, and the proxy payload is never run.
  - `test_start_proxy_requires_a_usable_events_group`: monkeypatch `fabriek.engine.isolation.events_group_flag` to return `None`, call `_start_proxy_container`, and assert `SandboxError` with `AE-SBX-020` is raised before the probe and before `self._runner.run`. This pins the call-site wiring, not only the pure helper.
- `tests/test_isolation_integration.py`:
  - Start a backend normally and assert its startup append probe ran before the proxy. After a real proxied request, read `_egress_events_path` before `close()` and assert it contains the target hostname. Run this check on WSL2 and at least one Linux-engine backend; a macOS-only pass does not close the bind-mount assumption.
- `tests/test_cli_cluster.py`:
  - Assert `50-viz.yaml` has `strategy: {type: Recreate}`.
- `tests/test_repo_ascii.py` remains the whole-repo ASCII gate; no non-ASCII bytes.

## Verification plan

1. Run the focused suites with the main checkout's Python:
   `PYTHONPATH=src /Users/luke/dev/work/dev-tooling/fabriek/.venv/bin/python -m pytest tests/test_notify.py tests/test_workers.py tests/test_cluster_auth.py tests/test_cluster_views.py tests/test_cluster_sse.py tests/test_viz.py tests/test_viz_assets.py tests/test_055_recipes.py tests/test_isolation.py tests/test_cli_cluster.py -q`.
2. Run the full non-docker suite: `PYTHONPATH=src .../python -m pytest tests/ -m "not docker" -q`.
3. Run the Docker-marked isolation suite on macOS or Linux for the general gate: `PYTHONPATH=src .../python -m pytest tests/test_isolation_integration.py -q -m docker`. Separately run the startup append probe and real-write check on WSL2 and at least one Linux-engine backend, and record each command and result. If a documented backend cannot be exercised, narrow `docs/setup.md`'s supported matrix to those actually validated rather than claiming support. A macOS-only pass leaves the bind-mount assumption open. Do not replace `0660` with `0666` to make an unsupported host pass.
4. Probe the cookie over HTTP: start `serve_cluster_viz` with a temporary store and a viewer token map. POST `/login` and assert the `Set-Cookie` value is not the bearer token, contains no CR/LF, has `HttpOnly` and `SameSite=Strict`; use the cookie for `/` and assert 200; POST `/logout` and assert the old cookie redirects to `/login`; send an unknown session id and assert the redirect; send `Cookie: fabriek_session=x; a(b=1` and assert a redirect, not a 500.
5. Probe the asset routes with real HTTP requests: `/vendor/tag.min.js` 200, `/vendor/../server.py` 404, `/vendor/%2e%2e/server.py` 404, `/vendor/nope.min.js` 404, `/vendor/manifest.json` 404, `/assets/text-input.js` 200, and `/assets/../secret` 404. Send a long hyphen-only name and assert 404 without a measurable delay.
6. Probe the notifier with two cases: a malformed webhook value that raises `ValueError` during `Request` construction, and an opener that raises an exception containing a sentinel; assert both return `delivered=False` and neither log nor `DeliveryResult.detail` contains the sentinel.
7. Probe all nine run-scoped `ApiClient` methods with `../claim` and `..` and assert `InvalidRunIdError` before any request is made; probe `get_run` with a valid id and assert the path is `/runs/viewer-a`.
8. Probe the egress events path: run the isolation tests with the fake runner, assert `0660`, the actual `st_gid` in `--group-add`, the one-shot append probe precedes the proxy payload, injected mkdir/touch/chmod/stat failures are loud `AE-SBX-020`, and the missing-group path fails before the probe. Run the Docker integration check that performs the startup probe and reads `_egress_events_path` after a real proxied request, asserting the target hostname was appended; repeat on WSL2 and a Linux-engine backend. A mode-only assertion is not enough because the mount can deny the proxy even when the host mode is `0660`.
9. Run `python tools/check_no_em_dash.py`, `git diff --check`, and the whole-repo ASCII test. Confirm the docs edits are ASCII. Assert the AE-SBX-020 rows in `docs/setup.md` and `src/fabriek/engine/agent_error_guide.md` name both permanent failures (missing group and events preparation or append-probe failure), reserve retry-once for transient start/attach, say the events failure is detected before the long-lived proxy starts, and do not claim the engine-generated errors have a daemon stderr tail.
10. Check the next security workflow's code-scanning result. On the PR scan, the seven scanner-backed threads `4792210161`, `4792210247`, `4792210299`, `4792210375`, `4792210453`, `4792210525`, and `4792210593` should close. The notification finding `4797897462` is verified by the notifier and worker sentinel tests, not by the CodeQL scan. Default alerts 1 through 8 (numbered in Evidence) should close on the default branch after the change lands. A surviving alert is a finding to fix, not a waiver. Do not check deployment status.
11. Do not commit, push, or merge as part of this plan. The user decides the next step after the plan is validated.

## Out of scope

- The 30 resolved Copilot threads and their already-landed plan 081 changes.
- SSO, Entra, OIDC, persistent sessions, shared multi-replica session state, and `Secure` cookie behavior over TLS termination.
- Changing the token map format, tenant/owner scoping, or API authorization.
- Changing the egress proxy protocol, its container image, or its non-root user model beyond the supplementary group.
- Any new public documentation surface outside the listed AIDLC and setup/error-guide updates.
- Changing the cluster trust boundary, storage, or deployment topology beyond the viz Recreate strategy required by in-memory sessions.
- Native Windows host support for the egress proxy; the supported Windows host is WSL2.
- Any implementation, commit, push, or GitHub thread reply or resolution.

## Sequencing

TDD is mandatory for every slice: write the focused failing test, observe the failure for the stated reason, implement the minimum change, rerun green, then refactor.

1. Notification and run-id hardening: add the failing malformed-URL notifier test, the worker setup and delivery sentinel tests, the nine-method `ApiClient` path tests, and the `RunApiStore` invalid-id test; implement `notify.py`, `workers.py`, and `api_client.py`; run `tests/test_notify.py` and the `test_workers.py` client tests.
2. Asset serving and default test assertions: add `tests/test_viz_assets.py`, extend the vendor route tests with missing-manifest and on-disk-absent-from-manifest cases, and replace the five `test_055_recipes.py` assertions; implement `flat_asset_path`, update both handlers, and run `tests/test_viz.py`, `tests/test_viz_assets.py`, `tests/test_cluster_views.py`, and `tests/test_055_recipes.py`.
3. Opaque sessions: add `SessionMap` tests including the per-identity cap and no cross-identity eviction, SSE revalidation and the logout-before-first-frame race, the login/logout cookie tests, the test-helper migration, and the viz Recreate manifest assertion; implement `auth.py`, `cluster_views.py`, `50-viz.yaml`, and the test helpers; run `tests/test_cluster_auth.py`, `tests/test_cluster_views.py`, `tests/test_cluster_sse.py`, and `tests/test_cli_cluster.py`.
4. Egress events permissions: add the payload, actual-file-gid, missing-group call-site fail-fast, file-mode, injected mkdir/touch/chmod/stat, append-probe success/failure ordering, and real integration-write tests; implement `events_group_flag`, `require_events_group`, the grouped-single-handler file preparation, the one-shot append probe, the `--group-add` payload field, the `0660` chmod, and the `chmod` seam; update the two AE-SBX-020 docs with the permanent-failure wording; run `tests/test_isolation.py` and the Docker-marked isolation suite, including WSL2 and Linux-engine real-write checks or a narrowed support matrix.
5. Run the full verification plan, update the four AIDLC docs, `aidlc-docs/construction/unit-6/code/deployment.md` (viz Recreate outage and session reset), `docs/setup.md` and the agent error guide, and run the ASCII and whitespace gates.

The plan file lives in `/Users/luke/dev/work/dev-tooling/fanout-unit-6/planning-docs/082-security-hardening-followup.md`, the implementation worktree. It is untracked until the user asks to commit it. Do not implement from the main checkout.

## Decisions (recorded ready)

1. Notification `Request` construction moves inside the catch. Delivery failures log only the run id, event type, and exception class. Setup failures log the run id, event type, safe ref key, and exception class, never raw exception text. Every delivery failure returns the constant `DeliveryResult.detail` `"delivery failed"`; no raw exception text is logged or returned.
2. Every run-scoped `ApiClient` path uses a strict run-id validator and percent-encoding; `.` and `..` raise `InvalidRunIdError`, and only that type becomes a 404 through `RunApiStore` while the existing `ApiClientError(status=404)` to `None` mapping remains. A malformed API base URL stays a loud `ValueError`.
3. Asset serving uses one exact `os.scandir` lookup with suffix and optional manifest allowlist in both vendor handlers and the local asset handler; missing manifests stay 404; the regexes and path joins are removed. This covers PR threads `4792210247`, `4792210299`, `4792210375`, and `4792210453`, plus default alerts 1 and 7.
4. The five default-branch test URL membership assertions become exact `count(host) == 1` checks; this covers default alerts 2 through 6.
5. Login uses an opaque, server-generated session id stored in an in-memory, locked `SessionMap` with a 12-hour absolute TTL and an 8-session cap per identity key; one viewer can never evict another viewer's sessions. The bearer token never enters the cookie, and a malformed Cookie header redirects to login rather than raising. `do_GET` resolves the session before SSE headers; the poll loop revalidates, logout deletes, and the viz Deployment uses Recreate; the rollout briefly removes the viz endpoint and logs everyone out. This covers PR threads `4792210525` and `4792210593`.
6. The egress events file is prepared under one `AE-SBX-020` handler and mode `0660`; `--group-add` uses the file's actual `st_gid`, not the process gid; a one-shot append probe in the proxy image with the same mount and group runs before the long-lived proxy and aborts the start on failure; `0o666` is removed. A missing group or any preparation/probe failure is a permanent configuration failure. A Docker integration test proves a real event write, and WSL2 plus a Linux-engine backend must pass before the alert is closed across supported hosts, or the docs matrix is narrowed. This covers default alert 8.
7. All eight default-branch alerts are in scope, in addition to the four triage workstreams.
8. Supported Windows is WSL2; native Windows egress proxy execution is unsupported and fails fast.
9. The plan is backend-only; no frontend markup, CSS, or browser JavaScript changes are included.

## Review findings (recorded ready)

Round 1 used two read-only reviewers with fresh context. Session IDs are
recorded for traceability. Every finding is recorded with its disposition.

Structure and coverage reviewer `ses_dbf883b16ffedwgJxUKSZpiiQC`:

- Critical: the dead-code list removed `quote`, but it remains live at
  `cluster_views.py:383` and :500. Fixed: only `unquote` is removed; the plan
  explicitly keeps `quote` and requires a sweep before editing.
- Important: `notify.py` constructs `Request` before its `try`, so a malformed
  URL escapes the handler. Fixed: Design 1 moves construction inside the
  catch, and the tests include the constructor path plus both worker catches.
- Important: only `get_run` had a path test although nine methods changed.
  Fixed: the test is parameterized across all nine methods.
- Important: `RunApiStore` catching all `ValueError` would turn a malformed
  API base URL into a 404. Fixed: a dedicated `InvalidRunIdError` is the only
  caught type; a config `ValueError` stays loud.
- Important: the two vendor handlers and the manifest allowlist were not
  explicitly covered. Fixed: both handlers are named, the manifest catch is
  retained, and a file-present-but-not-in-manifest route test is required.
- Important: the promised chmod failure test is not writable with a read-only
  directory. Fixed: `DockerBackend` gains an injected `chmod` callable, and
  the test injects a failing callable without mocking file I/O.
- Important: the Docker integration test never proved an event write. Fixed:
  the integration test reads `_egress_events_path` after a real proxied
  request and asserts the target hostname.
- Important: no Windows CI job exists. Fixed: the assumption is removed;
  supported Windows is WSL2, and native Windows fails fast when no host gid
  exists.
- Minor: a missing manifest could become a 500. Fixed: the existing
  `_vendor_files()` catch stays, with a missing-manifest test.
- Minor: `AE-SBX-020` documentation still describes only start/attach. Fixed:
  `docs/setup.md` and `src/fabriek/engine/agent_error_guide.md` are listed.
- Minor: the taint-source line references were off by one and omitted the SSE
  branch. Fixed: `:650`, `:706`, and `:709-710` are recorded.
- Minor: the API validation claim overreached. Fixed: the read route at
  `api.py:435-446` is explicitly stated as not validating, so the client
  helper is the guard.
- Minor: the rationale said the worker reads `.delivered`; it ignores the
  result entirely. Fixed.
- Minor: the CodeQL count confused seven PR alerts and eight default alerts
  with sixteen findings. Fixed: fifteen code-scanning alerts plus the
  separate notification AI finding, verified by tests.

Assumptions and blind spots reviewer `ses_dbf883b15ffesUlsoaJPX3rI5B`:

- Critical: the same `quote` removal would break the landing and reporting
  pages. Fixed as above.
- Critical: `0660` without a supplementary group would silently lose egress
  events. Fixed: native Windows now fails fast when the host group is
  unavailable; the supported WSL2 path has a gid; a real integration write
  test is required.
- Important: notification constructor and setup paths lacked coverage. Fixed
  with the three notifier and worker tests.
- Important: run-id tests covered only one method and the API validation claim
  was too broad. Fixed with the nine-method parameterization and the corrected
  evidence.
- Important: open SSE streams did not recheck session expiry or logout.
  Fixed: `_stream` revalidates `SessionMap` on every poll and terminalizes.
- Important: in-memory sessions break during a rolling update. Fixed:
  `50-viz.yaml` gains `strategy: {type: Recreate}`, and the one-time
  bearer-cookie migration is documented.
- Important: `SessionMap` had no bound. Fixed initially with a fixed-size entry
  cap; round 3 replaced that with a per-identity cap after it found the global
  eviction allowed cross-viewer eviction.
- Important: `AE-SBX-020` is documented for start/attach only. Fixed with the
  two documentation files.
- Important: the chmod failure test could not be written. Fixed with the
  injected chmod seam.
- Important: the Windows assumption had no executable verification and the
  `0660` claim is false on native Windows. Fixed: native Windows is
  unsupported and fails fast; WSL2 is the supported path.
- Minor: thread and alert counts did not match live data. Fixed: 91 resolved
  (30 in review 6176805272 plus 61 earlier), 8 unresolved advanced-security,
  15 code-scanning alerts, and the separate notification finding.
- Minor: the new vendor lookup lost the 404 on manifest read failure. Fixed:
  the catch is retained and tested.

### Round 2

Round 2 used two fresh read-only reviewers. Both reviewed the plan against
`11d9e4e`. Every finding is recorded with its disposition.

Structure and coverage reviewer `ses_dbf7be23bffeXdtk5LDjsQR4V5`:

- Important: the host-group fail-fast was tested only as a pure helper, not at
  the `_start_proxy_container` call site. Fixed at the time by a call-site
  test. Round 3 supersedes this helper with the events file's actual `st_gid`
  and a pre-proxy append probe; the call-site fail-fast test is retained.
- Important: replacing `_session_token` would drop its `SimpleCookie.load`
  exception guard, so an illegal cookie key would become a 500. Fixed:
  `_session_id` keeps the guard and
  `test_illegal_cookie_key_redirects_to_login` covers
  `Cookie: fabriek_session=x; a(b=1`.
- Important: the new `InvalidRunIdError` catch must not replace the existing
  `ApiClientError(status=404)` to `None` mapping. Fixed: Design 2 and Decision
  2 state the catch is additive, and the existing mapping and test are named.
- Minor: the chmod error message omitted the events path. Fixed: the message
  now names `{events_host}` and the injected-OSError test asserts it.
- Minor: Design 1 mislabelled which catch handles a malformed
  `Request`. Fixed: it is the notifier delivery catch at
  `workers.py:1139-1144`, not the setup catch.
- Minor: the context read named `page.py` for login markup, which lives in
  `render_login`. Fixed: the read entry now points at `cluster_views.py:360-372`.
- Minor: the AE-SBX-020 documentation update had to cover both new failures,
  not only the host group. Fixed: Design 6 and Verification 9 now require the
  host-group and events-permission failures, with no daemon stderr claim.

Assumptions and blind spots reviewer `ses_dbf7be22bffeOvOn3hmWf6ej3e`:

- Important: notification setup errors were over-sanitized by logging only
  the exception class. Fixed: setup keeps the safe ref key
  (`teams_webhook_ref`) and class, while delivery logs only run, event, and
  class; tests assert the ref key and class remain.
- Important: `0660` plus `--group-add` was proven only on macOS Docker
  29.3.0; WSL2 bind-mount gid behavior is unproven and
  `_append_event_file` swallows `OSError`. Fixed: Assumptions marks WSL2
  Unverified, and Verification 3 and 8 require a real event-write check on
  WSL2 before alert 8 is considered closed across supported hosts.
- Important: AE-SBX-020 remediation text still said retry once and inspect
  daemon stderr, which fits neither permanent failure. Fixed: Design 6
  specifies the new Meaning and Correct response wording, and Verification 9
  asserts both docs name the two permanent failures, reserve retry for
  transient start/attach, and stop claiming a daemon tail.
- Minor: Evidence called the recipe assertions substring checks, but they are
  exact tuple membership. Fixed: Evidence now says exact tuple membership and
  explains the count form.
- Minor: the `cluster_views` missing-manifest test named the wrong seam
  because `_vendor_files` is imported by value. Fixed: the test plan names
  `cluster_views._vendor_files` explicitly, with `server._vendor_files`
  patched separately.
- Minor: the Recreate rollout's full outage and session invalidation were not
  documented. Fixed: Design 5, the deployment doc entry, and Decision 5 record
  that the endpoint is briefly removed and every browser must log in again.

Because Important findings remained after round 2, a final round-3 pair was
run. Round 3 supersedes the earlier host-group wording with the file's actual
`st_gid` and an append probe, and replaces the global session cap with a
per-identity cap. No implementation was performed.

### Round 3

Round 3 used two fresh read-only reviewers against `11d9e4e`. It is the
workflow's final allowed round: findings are applied and any remainder is
reported, not patched in a fourth round.

Structure and coverage reviewer `ses_dbf708a02ffe5itQf1RzHJkJ6F`:

- Critical: the AE-SBX-020 wording conflated a missing host group with an
  events-file permission failure, claimed the proxy had started for a write
  failure the code currently swallows, and gave WSL2 advice for a chmod
  failure on any host. Fixed: Design 6 now has three causes. Missing host
  group and chmod failure both raise before proxy start, so the command did
  not run; the host-group response is WSL2 or a supported Unix host, while the
  chmod response is to fix the named path permissions with no WSL2 advice. The
  plan does not claim a started-proxy write failure. Transient start/attach
  keeps retry-once and daemon-stderr guidance. The assumptions round then
  refined this further to use the file's actual `st_gid` and a pre-proxy
  append probe, recorded below.
- Minor: Decisions 3 and 5, Verification 10, and Assumptions used unmapped
  alert numbers 10 through 16. Fixed: they now name the seven scanner-backed
  thread IDs, while default alerts remain numbered 1 through 8 in Evidence.
- Naming alignment, removal completeness, all-eight coverage, and
  decision-to-Files/Tests/Verification mapping passed.

Assumptions and blind spots reviewer `ses_dbf7089ffffePXXgKQkiddZusg`:

- Important: adding `0660` and `--group-add` while assuming the events file's
  group equals `os.getgid()` does not cover files whose group differs, and
  `_append_event_file` swallows `OSError`, so a bind-mount group mismatch
  silently loses every enforcement event. Fixed: the plan now reads the file's
  actual `st_gid`, prepares mkdir/touch/chmod/stat under one `AE-SBX-020`
  handler, and runs a one-shot append probe in the proxy image with the same
  mount and group before the proxy starts. Failure aborts with `AE-SBX-020`
  and the path/stderr. Verification requires the real probe and write on WSL2
  and a Linux-engine backend, or a narrowed supported matrix.
- Important: a global `MAX_SESSIONS` eviction lets one authenticated viewer
  create enough sessions to evict every other viewer. Fixed: the map is capped
  per identity key at 8 sessions, evicts only that identity's oldest session,
  and has no global oldest-entry eviction; tests prove no cross-identity
  eviction and that total memory is bounded by configured identities times the
  cap.
- Minor: only `os.chmod` was wrapped in `AE-SBX-020`; `mkdir`, `touch`, and
  `stat` could escape as raw `OSError`, making the documented events-permission
  failure unreachable. Fixed: all preparation calls are inside the one
  `AE-SBX-020` handler, with tests for mkdir/touch/chmod/stat failures.
- Minor: revalidating the session before the first SSE snapshot could write a
  terminal frame before `send_response` if logout raced the check. Fixed:
  `do_GET` resolves the session once before `_stream` and before headers;
  `_stream` sends the initial authorized snapshot, then revalidates only at the
  top of each poll. A test covers logout between `do_GET` and the first frame
  and asserts a clean HTTP 200 plus terminal frame on the next poll.

No route to the eight defect classes beyond default alert 8's events-file
group coverage was found. The plan is handed over with all three review rounds
recorded; no fourth round is allowed by the workflow.

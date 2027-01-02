# LLM Provider and Authentication

**Files:** `src/fabriek/engine/llm.py`, `src/fabriek/engine/provider_wire.py`,
`src/fabriek/engine/claude_auth.py`, `src/fabriek/engine/copilot_auth.py`

**Criticality:** STANDARD.

## Role

`build_llm` constructs the OpenHands `LLM` from `LlmConfig`: model, `base_url`,
`api_key`, `timeout`, `reasoning_effort`, `extra_headers`. The key comes from
`resolve_api_key`: a file-backed `api_key_secret` (via
`secrets.resolve_secret_spec`) else `os.environ[api_key_env]`; a missing key
raises `SecretResolutionError` (fail fast, never a fallback variable). `llm.py`
patches the SDK to (a) gate `reasoning_content` passback on the
engine-configured effort, (b) validate tool-call pairing / response shape on
request and response, (c) merge split choices at the transport boundary, and
(d) widen the SDK retry predicate to non-deterministic provider API errors.

## Auth flows (host-side CLI only, never during a run)

- **Claude (`fabriek claude-login`)**: OAuth PKCE (`pkce_pair` = 32 bytes of
  `os.urandom` + S256), CSRF `state = secrets.token_urlsafe(32)` validated in
  `_CallbackHandler.do_GET`, loopback callback server on `127.0.0.1:0`
  (`_CallbackServer`), token exchange via system `curl` with the code verifier
  in the JSON body (not the URL), token written with `os.open(..., 0o600)` +
  `os.chmod`. The refresh token is persisted but no refresh flow exists yet.
- **Copilot (`fabriek copilot-login`)**: GitHub device flow; `write_token`
  creates the file 0600 and `read_token` fails fast when missing/expired.

## Constraints

- Both token files live at `~/.fabriek/auth/*.json` (mode 600) and are read by
  the `file` secret provider; they are outside the workspace by construction.
- The OAuth client ids are pinned defaults overridable by env var - they are
  third-party first-party app ids, not secrets of this project.
- The device/PKCE endpoints use stdlib `urllib` except the Claude exchange,
  which shells out to `curl`; the authorization code appears in `argv` there.

## Related

- [Secrets Management](entities/secrets_management.md)
- [CWE-200](vulnerabilities/CWE-200.md)

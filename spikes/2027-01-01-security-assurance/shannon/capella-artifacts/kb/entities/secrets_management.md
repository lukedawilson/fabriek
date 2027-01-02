# Secrets Management

**Files:** `src/fabriek/engine/secrets.py`, `src/fabriek/engine/outputs.py`

**Criticality:** CRITICAL (confidentiality of API keys and operator credentials).

## Role

Secrets are **refs in config, values in the host environment or a 0600 file**,
resolved host-side once at run start.

- Providers: `EnvProvider` (reads `os.environ[key]`) and `FileProvider`
  (reads a file, optionally one JSON string field via `json_key`).
- `resolve_secrets` resolves every declared ref plus file-backed LLM key specs
  and raises `SecretResolutionError` naming ref, step(s), provider and the
  provider's own error - never a silent fallback.
- `step_secret_env` injects **only** the refs that step declares, keyed by the
  env name the step reads.
- `scan_env_files` bans `.env*` in the workspace root (except
  `.env.example` / `.env.template` / `.env.sample`) and fails fast.
- `redact_values` (longest-first string replacement with `[REDACTED]`) is
  applied to captured agent artifacts (`outputs.CapturedOutput`), verdict-retry
  notes, structural failure reports, `last-error.md`, printed tracebacks and
  command/action output in `engine/stages.py`.

## Constraints / limits

- Scrubbing is **exact-value substring replacement**: it covers engine-written
  outputs, not what the sandbox itself prints to the operator's terminal, and
  not values transformed (base64, URL-encoded, truncated) before reaching an
  output path.
- Resolved values are passed to `docker exec -e KEY=VALUE` and
  `docker run --env KEY=VALUE`, i.e. they appear on the host process argv.
- A step that declares a secret ref puts that value in the sandbox env, so the
  agent inside the sandbox can read (and therefore exfiltrate) it within its
  egress policy.
- Audit records store only env **key names** (`_request_digest`), never values.

## Related

- [LLM Provider and Auth](entities/llm_provider_and_auth.md)
- [CWE-200](vulnerabilities/CWE-200.md)

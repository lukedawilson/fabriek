# datadog-saist spike

This package runs the official `v0.0.38` Linux arm64 release against a bounded
source bundle built from the pinned fixture. SAIST returned and verified C1
and C2 with three DeepSeek calls. It returned no benign-control finding.
Location refinement exceeded the call cap, so SARIF uses detection regions.

## Prerequisites

- Run from the repository root. Python 3 and Docker are required.
- `gh` is required only when the pinned release archive is not already in the
  scratch install directory. The runner downloads the official release asset
  outside the repository and verifies its SHA-256.
- The fixture must remain at
  `/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-security-fixture`,
  revision `6acc529cd80881b5b0e782921d4a73d97f2dc6a1`.
- `OPENAI_API_KEY` must be set for DeepSeek. The host proxy keeps the real
  key. The container receives only a random client token, which the proxy
  requires before replacing it with the real key on the upstream request.
- Network access to `api.deepseek.com` is required. Each invocation can make
  three new DeepSeek calls. `OPENAI_BEARER_TOKEN` must be unset so SAIST uses
  the supplied random client token rather than ambient credentials.

## One command

```sh
.venv/bin/python spikes/2027-01-01-security-assurance/datadog-saist/run_spike.py
```

The command exits with the SAIST process status and overwrites captured files
in `artifacts/`. It does not commit or push. The pinned tool install is under
`/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/security-assurance-tools/datadog-saist-v0.0.38-release`.

Run the focused tests separately:

```sh
.venv/bin/python -m pytest spikes/2027-01-01-security-assurance/datadog-saist/test_run_spike.py -q
```

## Exact input, prompt, and limits

- Official release: `v0.0.38`, commit
  `8e84b29d5a233b0ac36acf68b8214003ea8c6d35`. The archive SHA-256 is
  `1ba8d936ed69fa96b49197c0bf63f6160fa0d706627841e20c00465d58dd8d8a`.
- `scan-config.json` selects exact source ranges and hard limits. The input
  contains `agents.py` lines 45-156, `sync_back.py` lines 177-239, and the
  separately labelled `benign_control.py` section. It is 9129 bytes. This is a
  bounded derived input, not a full-repository scan.
- `datadog-python-hostboundary.md` is the custom local rule, passed with
  `--local-prompts --local-prompt-file` and its SHA-256. It supplies the
  validated SDK MCP behaviour for C1, so this tests use of a supplied threat
  model rather than independent discovery of SDK internals.
- `driver.json` restricts SAIST to the single file/rule pair. Indexing is
  disabled and file concurrency is one. The benign control is assessed in the
  same detection prompt, not in an independent scan.
- `artifacts/scan-command.json` is the exact Docker and SAIST argv. The input,
  prompt, and binary are read-only Docker mounts; only `/out` is writable.
  The container root is read-only, capabilities are dropped, and resource
  limits are fixed.
- Custom models are accepted by this release only with `--ai-gateway`, so the
  command uses that documented mode with placeholder organization ID 1. The
  configured OpenAI-compatible base URL points to the local proxy, which
  forwards only to `https://api.deepseek.com/v1/chat/completions` with model
  `deepseek-flash`.
- Hard limits are three forwarded LLM calls, 120 seconds per call, 600 seconds
  for the scan process, 200000 bytes per model request, and 60000 bytes for
  the bounded source input. Other models are rejected before forwarding.

## What to inspect

1. `findings.md` maps both SARIF results to C1/C2 and distinguishes model
   verification from the independent ground-truth proof.
2. `results.md` records detection, false positives, timing, tokens, cost,
   blocked location work, and provider-fallback attempts.
3. `artifacts/report.sarif` is the scanner report. `artifacts/run.txt` is the
   scanner console output and `artifacts/run.json` is the process record.
4. `artifacts/calls.json` is the authoritative call and token record.
   `request-*.json` and `response-*.json` preserve every accepted or blocked
   model request and its response without credentials.
5. `artifacts/input-manifest.json` records source hashes and ranges.
   `artifacts/bounded_fixture.txt` is the ASCII-escaped review copy; the exact
   source and prompt sent to the model are in `artifacts/request-001.json`.

Non-ASCII characters in console and review copies are represented with Python
backslash escapes so the package remains ASCII-only. JSON payloads are
pretty-printed with non-ASCII code points escaped.

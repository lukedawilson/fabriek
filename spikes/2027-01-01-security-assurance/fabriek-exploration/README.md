# fabriek exploration pipeline spike

This package runs a real fabriek agent pipeline against the pinned fixture.
The completed run returned one C1 candidate, one C2 candidate, and no benign
control finding. C1 remains a source-only candidate because the model did not
inspect the SDK subprocess implementation.

## Prerequisites

- Run from the repository root with `.venv` containing fabriek and OpenHands.
- Docker must be running with the pinned fabriek development image available,
  or accessible for a pull.
- The fixture must remain at
  `/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-security-fixture`,
  revision `6acc529cd80881b5b0e782921d4a73d97f2dc6a1`.
- `OPENAI_API_KEY` must be set for DeepSeek. The parent proxy keeps the real
  key. The pipeline child and Docker sandbox receive only a random client
  token, and the proxy replaces it with the real key only on the upstream
  DeepSeek request.
- Network access to `api.deepseek.com` is required. Each invocation can make
  three new DeepSeek calls.

## One command

```sh
OPENHANDS_SUPPRESS_BANNER=1 .venv/bin/python spikes/2027-01-01-security-assurance/fabriek-exploration/run_spike.py
```

The command exits with the pipeline status. It writes a fresh disposable
workspace under the approved temporary directory and overwrites the captured
run files in `artifacts/`. It does not commit or push.

Run the focused tests separately:

```sh
.venv/bin/python -m pytest spikes/2027-01-01-security-assurance/fabriek-exploration/test_run_spike.py -q
```

## Exact input and limits

- `pipeline.yaml` is the pipeline template. The exact materialized run config
  is `artifacts/materialized-pipeline.yaml`.
- `plan.md` is the threat-model prompt. `sdk_agents/security.agent.md` is the
  agent instruction and JSON evidence schema.
- Source is limited to `agents.py` lines 45-156, `sync_back.py` lines 177-239,
  and `benign_control.py`. The fixture is a read-only Docker companion at
  `/companions/fixture`; the run workspace is also read-only and agent network
  access is disabled.
- Model wiring is `openai/deepseek-flash` in fabriek, sent as
  `deepseek-flash` to the direct DeepSeek chat endpoint. Reasoning effort is
  `medium`, the LLM timeout is 120 seconds, and each proxy upstream call also
  has a 120-second timeout.
- Hard limits are three forwarded LLM calls, three agent iterations, one
  pipeline attempt, 600 seconds for the child run, and 200000 bytes per model
  request. Requests for any other model are rejected.
- The runner uses `git init` only in the disposable workspace and creates no
  commit. Fixed read-only tooling is listed in `.git/info/exclude` so Docker
  can resolve ignored paths without exposing those control files to the agent.
  The initial non-Git attempt made no model calls and is preserved as
  `artifacts/preflight-no-git-run.txt` and `.json`.

## What to inspect

1. `findings.md` maps every model result and separates source review from the
   independent ground-truth proof.
2. `results.md` has detection, false-positive, runtime, token, cost, and
   blocker results.
3. `artifacts/exploration-findings.json` is the captured final agent response.
4. `artifacts/calls.json` is the authoritative call and token record.
   `request-*.json` and `response-*.json` contain the sanitized exact model
   payloads. `run.txt` and `run.json` capture the pipeline execution.
5. `artifacts/run.txt` also shows that the first source-read command was
   rejected as `forbidden: docker`, after which the model used a `dock*` glob
   to read the same authorized file. The mount remained read-only.

Credentials are redacted. Non-ASCII console characters are represented with
Python backslash escapes so the package remains ASCII-only. JSON payloads are
pretty-printed with non-ASCII code points escaped.

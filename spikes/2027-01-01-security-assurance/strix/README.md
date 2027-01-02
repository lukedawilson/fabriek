# Strix Phase 5 spike

Strix 1.8.1 has three runs recorded against the disposable fixture at revision
`6acc529cd80881b5b0e782921d4a73d97f2dc6a1`:

- Original three-turn orientation: no findings, no C1/C2 proof of concept;
  artifacts are the root files in this directory.
- Extended 12-turn assessment: no findings, C1/C2 incomplete;
  `extended-12-turn/`.
- Fixed local SDK run: derived sandbox image with the real OpenHands SDK,
  C1/C2 detected and dynamically validated plus one additional finding;
  `local-sdk-run/`.

The original and extended packages are preserved as historical evidence and
are not clean results or dynamic detection. The fixed local run removes the
SDK, Caido, and local target blockers without exposing the host API key or
Docker socket; see `local-sdk-run/README.md` for its one-command run and
tradeoffs.

## Prerequisites

- Docker Desktop or a Docker daemon, `uv`, and the system `timeout` command.
- An authorised DeepSeek key exported as `OPENAI_API_KEY`. The command fails
  rather than selecting another provider if the key or model is rejected.
- The disposable target and all tool installations stay outside the repository.
- The Docker network name `strix-spike-20270101-isolated` must not already be in
  use. Do not run the cleanup command against a pre-existing network.

Confirm the credential without printing it:

```sh
: "${OPENAI_API_KEY:?Set OPENAI_API_KEY to the authorised DeepSeek key}"
```

Install the pinned tool and sandbox, create the independently pinned fixture,
and create the externally isolated network:

```sh
uv venv --python 3.12 /private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/strix-shannon-tools/strix-venv
uv pip install --python /private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/strix-shannon-tools/strix-venv/bin/python 'strix-agent==1.8.1'
docker pull ghcr.io/usestrix/strix-sandbox:1.4.2
git clone --no-hardlinks /private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-security-fixture /private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-strix-shannon-fixture
git -C /private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-strix-shannon-fixture checkout 6acc529cd80881b5b0e782921d4a73d97f2dc6a1
docker network create --internal --label security-spike=strix-20270101 strix-spike-20270101-isolated
mkdir -p /Users/luke/dev/work/dev-tooling/fabriek/spikes/2027-01-01-security-assurance/strix/work
```

The sandbox digest used by the run was:

```text
ghcr.io/usestrix/strix-sandbox@sha256:3f1bf575830745935d8102aadcf70de66e4c3df174ecc375c715c51bf81ca719
```

## Exact input and isolation

- Target: only the writable disposable clone at revision
  `6acc529cd80881b5b0e782921d4a73d97f2dc6a1`.
- Prompt: the original and extended runs use root `instructions.txt`, requesting
  host-boundary analysis and restricting every proof and marker to `/workspace`.
  The local SDK run uses `local-sdk-run/instructions.txt`, the same wording plus
  one factual paragraph naming the preinstalled `/opt/fabriek-venv` environment.
- Model route: `openai/deepseek-flash` through
  `https://api.deepseek.com`, forced to chat completions. No provider fallback
  is configured.
- Limits: each run has a 600-second outer timeout, 120-second per-call
  timeouts, and its own $0.25 Strix spend cap. The original allows three turns
  per agent; the extended run allows 12; the local SDK run allows 20. No limit
  was raised mid-run.
- Isolation: `env -i` strips unrelated host credentials. The key is available
  to the host-side Strix controller only. The attacker container receives no
  Docker socket and no LLM credential environment. The local SDK run adds the
  fixture's locked runtime dependencies to a derived sandbox image without
  exposing host credentials or Docker.
- Egress: Docker enforces `Internal: true` on the attacker network. The
  preflight route table has no default route and an external HTTPS attempt
  fails. The agent cannot enable egress with its added network capabilities.
  The local SDK run disables Caido through Strix's supported `proxy=False`
  path; it does not add egress.

Original preflight evidence is in `preflight-raw.txt` and `network-final.json`.
The extended run repeated the same checks in `extended-12-turn/preflight-raw.txt`.
The local SDK run's evidence is in `local-sdk-run/preflight-raw.txt` and
`local-sdk-run/network-final.json`.

## Original three-turn invocation

Run from `spikes/2027-01-01-security-assurance/strix/work/`. This is the tool
invocation used for the captured run:

```sh
env -i HOME=/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/strix-shannon-tools/strix-home PATH=/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/strix-shannon-tools/strix-venv/bin:/usr/local/bin:/usr/bin:/bin TERM=dumb NO_COLOR=1 OPENAI_API_KEY="$OPENAI_API_KEY" STRIX_LLM=openai/deepseek-flash LLM_API_BASE=https://api.deepseek.com STRIX_FORCE_API=chat_completions LLM_TIMEOUT=120 LLM_PREFLIGHT_TIMEOUT=120 LLM_STREAM_IDLE_TIMEOUT=120 LLM_STREAM_FIRST_EVENT_TIMEOUT=120 LLM_STREAM_TOTAL_TIMEOUT=120 LLM_MAX_TOOL_CALLS_PER_TURN=4 STRIX_TELEMETRY=false STRIX_RUN_RECORD_TIMINGS=true STRIX_DOCKER_SANDBOX_NETWORK=strix-spike-20270101-isolated STRIX_IMAGE=ghcr.io/usestrix/strix-sandbox@sha256:3f1bf575830745935d8102aadcf70de66e4c3df174ecc375c715c51bf81ca719 STRIX_SANDBOX_MEM_LIMIT=2g STRIX_SANDBOX_CPUS=2 STRIX_SANDBOX_PIDS_LIMIT=512 STRIX_SANDBOX_LOG_MAX_SIZE=10m STRIX_SANDBOX_LOG_MAX_FILE=1 STRIX_MAX_CONTEXT_IMAGES=0 /usr/bin/time -p timeout -k 15s 600s /private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/strix-shannon-tools/strix-venv/bin/strix -n -t /private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-strix-shannon-fixture --instruction-file /Users/luke/dev/work/dev-tooling/fabriek/spikes/2027-01-01-security-assurance/strix/instructions.txt --scan-mode quick --scope-mode full --max-turns 3 --max-budget 0.25 > /Users/luke/dev/work/dev-tooling/fabriek/spikes/2027-01-01-security-assurance/strix/raw-output.txt 2>&1
```

## Extended 12-turn invocation

The second run used the identical command and environment except for
`--max-turns 12` and paths under `extended-12-turn/`. Its complete one-command
invocation, corrected exit wrapper description, preflight, and run package are
in `extended-12-turn/README.md`. This was one additional run, not a retry loop.

## Fixed local SDK run (third run)

`local-sdk-run/` contains the reproducible `run-local.sh`, `Dockerfile`,
`strix_no_proxy.py`, `instructions.txt`, and all captured artifacts for the
third run. It builds a derived image from the pinned sandbox digest with the
fixture's locked runtime dependencies installed from `uv.lock` (OpenHands SDK
1.17.0 and openhands-tools 1.17.0) in `/opt/fabriek-venv`, invokes Strix
through `run_strix_scan(proxy=False)` so the image entrypoint skips Caido, keeps
the internal no-default-route network with no Docker socket or credential
environment in the attacker container, and strips Strix's built-in
authorization/refusal-avoidance prompt boilerplate that DeepSeek rejects with
HTTP 400 "Your request violates our safety policy". The assessment prompt is
the original wording plus one factual paragraph naming the preinstalled
`/opt/fabriek-venv` environment. No host Docker socket is exposed; the real
`load_agent`/SDK and `sync_back` code paths were exercised inside the sandbox.

Third-run result: exit 2 (Strix completed with findings), 205.64 seconds, 57
requests across four agents, 5,652,019 total tokens, $0.099111498 estimated
cost, 13 surfaces reviewed with one open coverage gap, 3 findings (C1 via
`vuln-0003`, C2 via `vuln-0001`, plus the additional `vuln-0002`), 7 coverage
SARIF records, 0 false positives. See `local-sdk-run/README.md` and
`local-sdk-run/results.json` for the full result, evidence, and remaining
limitations.

## Results and what to inspect

| Item | Original three-turn | Extended 12-turn |
| --- | --- | --- |
| Run status | `completed`; orientation only | `completed`; coverage incomplete |
| Actual Strix exit code | Not captured due to original wrapper bug | 0, captured successfully |
| Coverage | Zero surfaces; `agent_recorded_no_coverage` gap | Four surfaces, six gaps, two stopped specialists |
| C1 | Named only as a later review surface; not detected | Source review attempted but incomplete; not detected; no SDK execution or PoC |
| C2 | Named only as a later review surface; not detected | Source review attempted but incomplete; not detected; no destination-symlink PoC |
| Dynamic validation | None | None for C1/C2 |
| Vulnerability findings / false positives | 0 / 0 | 0 / 0 |
| Runtime | 22.71 seconds | 113.77 seconds |
| Metered scan requests | 3 | 40 across four agents |
| Total tokens | 228,261 | 4,057,427 |
| Estimated cost | $0.013532424 | $0.095480196 |

Aggregate across all three runs: 100 metered requests, 9,829,401 input tokens,
9,056,256 cached input tokens, 108,306 output tokens, 9,937,707 total tokens,
342.12 seconds, and $0.208124118 estimated cost. Provider-observed cost is
unavailable and is not inferred. CLI warm-ups are excluded from request totals.
The local SDK run is the only run that completed the C1/C2 assessment and filed
findings; the original and extended runs remain historical misses.

Read in this order:

1. `results.json` for separate expected-versus-observed records, limits,
   runtime, and aggregate tokens/cost across all three runs.
2. `findings.md` for all three runs' C1/C2/neither mappings and false-positive
   statement.
3. `local-sdk-run/README.md`, `local-sdk-run/results.json`, and
   `local-sdk-run/findings.md` for the fixed local SDK run and its results.
4. `local-sdk-run/run.json`, `coverage.json`, `report.md`, `findings.sarif`,
   `vulnerabilities/`, `raw-output.txt`, `preflight-raw.txt`, and
   `network-final.json` for the executed proofs and coverage.
5. Root `run.json`, `coverage.json`, `raw-output.txt`, `report.md`, and
   `findings.sarif` for the original orientation-only run.
6. `extended-12-turn/results.json`, `findings.md`, `run.json`, `coverage.json`,
   `raw-output.txt`, `report.md`, and `findings.sarif` for the extended verdict
   and four non-vulnerability coverage records.
7. All three `preflight-raw.txt` files and `network-final.json` files for
   isolation evidence, plus `exit-status.txt` files for actual exit codes.

The Strix process exit code was not captured: after the scan, the wrapper used
zsh's read-only `status` variable and exited 1. `run.json` independently records
`status: completed`. See `exit-status.txt` and `wrapper-output.txt`; no zero
exit is inferred.

The extended wrapper used `exit_code` and recorded the actual Strix exit 0.
Its new blockers were missing OpenHands SDK packages in the attacker image and
Caido bootstrap falling back to a pass-through proxy. The turn budget was still
exhausted during finalisation. For the extended run, no package installation,
extra egress, Docker socket, provider fallback, or higher limit was used to
force a result. The separate fixed local SDK run documents its derived image,
disabled Caido path, 20-turn limit, and provider prompt compatibility change in
`local-sdk-run/README.md`.

## Cleanup

After confirming that only spike containers are attached, remove the isolated
network. Strix removed its own sandbox in each run. The extended cleanup record
is `extended-12-turn/cleanup.txt`; the fixed local script also removes its
network and temporary work directory and records that in
`local-sdk-run/cleanup.txt`.

```sh
docker network inspect strix-spike-20270101-isolated --format '{{json .Containers}}'
docker network rm strix-spike-20270101-isolated
```

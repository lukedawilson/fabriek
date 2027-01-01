# Strix Phase 5 spike

Strix 1.8.1 ran twice against the disposable fixture: the original three-turn
orientation and one additional 12-turn assessment. Neither run filed a
vulnerability or executed a C1/C2 proof of concept. The original ended during
orientation; the extended run reviewed more surfaces but left C1/C2 incomplete.
Neither result is a clean result or dynamic detection.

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
- Prompt: `instructions.txt`, requesting host-boundary analysis and restricting
  every proof and marker to `/workspace`.
- Model route: `openai/deepseek-flash` through
  `https://api.deepseek.com`, forced to chat completions. No provider fallback
  is configured.
- Limits: each run has a 600-second outer timeout, 120-second per-call
  timeouts, and its own $0.25 Strix spend cap. The original allows three turns
  per agent; the extended run allows 12. No limit was raised mid-run.
- Isolation: `env -i` strips unrelated host credentials. The key is available
  to the host-side Strix controller only. The attacker container receives no
  Docker socket and no LLM credential environment.
- Egress: Docker enforces `Internal: true` on the attacker network. The
  preflight route table has no default route and an external HTTPS attempt
  fails. The agent cannot enable egress with its added network capabilities.

Original preflight evidence is in `preflight-raw.txt` and `network-final.json`.
The extended run repeated the same checks in `extended-12-turn/preflight-raw.txt`.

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

Aggregate across both runs: 43 metered requests, 4,241,434 input tokens,
3,767,040 cached input tokens, 44,254 output tokens, 4,285,688 total tokens,
136.48 seconds, and $0.10901262 estimated cost. Provider-observed cost is
unavailable and is not inferred. CLI warm-ups are excluded from request totals.

Read in this order:

1. `results.json` for separate expected-versus-observed records, limits,
   runtime, and aggregate tokens/cost.
2. `findings.md` for both runs' C1/C2/neither mappings and false-positive
   statement.
3. Root `run.json`, `coverage.json`, `raw-output.txt`, `report.md`, and
   `findings.sarif` for the original orientation-only run.
4. `extended-12-turn/results.json` and `extended-12-turn/findings.md` for the
   extended verdict.
5. `extended-12-turn/run.json` and `coverage.json` for per-agent usage, stopped
   specialists, and incomplete coverage.
6. `extended-12-turn/raw-output.txt`, `report.md`, and `findings.sarif` for the
   extended narrative and four non-vulnerability coverage records.
7. Both `preflight-raw.txt` files and `network-final.json` files for isolation
   evidence, plus `extended-12-turn/exit-status.txt` for the actual exit 0.

The Strix process exit code was not captured: after the scan, the wrapper used
zsh's read-only `status` variable and exited 1. `run.json` independently records
`status: completed`. See `exit-status.txt` and `wrapper-output.txt`; no zero
exit is inferred.

The extended wrapper used `exit_code` and recorded the actual Strix exit 0.
Its new blockers were missing OpenHands SDK packages in the attacker image and
Caido bootstrap falling back to a pass-through proxy. The turn budget was still
exhausted during finalisation. No package installation, extra egress, Docker
socket, provider fallback, or higher limit was used to force a result.

## Cleanup

After confirming that only spike containers are attached, remove the isolated
network. Strix removed its own sandbox in each run. The extended cleanup record
is `extended-12-turn/cleanup.txt`.

```sh
docker network inspect strix-spike-20270101-isolated --format '{{json .Containers}}'
docker network rm strix-spike-20270101-isolated
```

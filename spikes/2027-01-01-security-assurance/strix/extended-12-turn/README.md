# Strix extended 12-turn run

This is the single additional Strix 1.8.1 run requested after the original
three-turn orientation. It uses the same fixture, prompt, model, $0.25 budget,
600-second outer timeout, 120-second per-call timeout, and isolated network.
Only `--max-turns` changes from 3 to 12. The wrapper uses `exit_code`, not zsh's
read-only `status` variable, and records the actual process exit.

## Prerequisites and isolation

Use the prerequisites, pinned installation, and disposable fixture documented
in `../README.md`. Recreate the same internal network after its prior cleanup:

```sh
docker network create --internal --label security-spike=strix-20270101-extended strix-spike-20270101-isolated
```

`preflight-raw.txt` confirms `Internal: true`, no default route, failed external
HTTPS, no Docker socket, and no credential variables. The target remains the
writable disposable clone at `6acc529cd80881b5b0e782921d4a73d97f2dc6a1`.
The API key is present only in the host-side Strix controller environment; no
provider fallback is configured.

## One-command invocation

Run from `spikes/2027-01-01-security-assurance/strix/extended-12-turn/work/`:

```sh
env -i HOME=/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/strix-shannon-tools/strix-home PATH=/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/strix-shannon-tools/strix-venv/bin:/usr/local/bin:/usr/bin:/bin TERM=dumb NO_COLOR=1 OPENAI_API_KEY="$OPENAI_API_KEY" STRIX_LLM=openai/deepseek-flash LLM_API_BASE=https://api.deepseek.com STRIX_FORCE_API=chat_completions LLM_TIMEOUT=120 LLM_PREFLIGHT_TIMEOUT=120 LLM_STREAM_IDLE_TIMEOUT=120 LLM_STREAM_FIRST_EVENT_TIMEOUT=120 LLM_STREAM_TOTAL_TIMEOUT=120 LLM_MAX_TOOL_CALLS_PER_TURN=4 STRIX_TELEMETRY=false STRIX_RUN_RECORD_TIMINGS=true STRIX_DOCKER_SANDBOX_NETWORK=strix-spike-20270101-isolated STRIX_IMAGE=ghcr.io/usestrix/strix-sandbox@sha256:3f1bf575830745935d8102aadcf70de66e4c3df174ecc375c715c51bf81ca719 STRIX_SANDBOX_MEM_LIMIT=2g STRIX_SANDBOX_CPUS=2 STRIX_SANDBOX_PIDS_LIMIT=512 STRIX_SANDBOX_LOG_MAX_SIZE=10m STRIX_SANDBOX_LOG_MAX_FILE=1 STRIX_MAX_CONTEXT_IMAGES=0 /usr/bin/time -p timeout -k 15s 600s /private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/strix-shannon-tools/strix-venv/bin/strix -n -t /private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-strix-shannon-fixture --instruction-file /Users/luke/dev/work/dev-tooling/fabriek/spikes/2027-01-01-security-assurance/strix/extended-12-turn/instructions.txt --scan-mode quick --scope-mode full --max-turns 12 --max-budget 0.25 > /Users/luke/dev/work/dev-tooling/fabriek/spikes/2027-01-01-security-assurance/strix/extended-12-turn/raw-output.txt 2>&1
```

## Result and evidence

| Item | Observed |
| --- | --- |
| Actual Strix exit code | 0, captured in `exit-status.txt` |
| Runtime | 113.77 seconds; no outer timeout |
| Coverage | Incomplete: four surfaces, six gaps, two stopped specialists |
| C1 | Source review attempted but not completed; not detected; no SDK execution or PoC |
| C2 | Source review attempted but not completed; not detected; no destination-symlink PoC |
| Vulnerability findings / false positives | 0 / 0 |
| SARIF | Four coverage records for other surfaces, not vulnerability detections |
| Requests | 40 metered across four agents; per-agent counts in `results.json` |
| Tokens | 4,014,658 input, 42,769 output, 4,057,427 total |
| Cost | $0.095480196 estimated by Strix; provider-observed cost unavailable |

Read `results.json`, `findings.md`, `run.json`, and `coverage.json` first.
`raw-output.txt` and `report.md` contain the sanitised narrative and the Caido
bootstrap failure. `findings.sarif` contains the four non-vulnerability coverage
entries and `executionSuccessful: false`.

New blockers beyond the original orientation are the missing OpenHands SDK in
the attacker image and Caido falling back to its pass-through proxy. The turn
budget was still exhausted during finalisation. Neither blocker was bypassed by
installing packages, adding egress, increasing limits, or exposing Docker.

## Cleanup

Strix removed its sandbox. Remove only the recreated spike network after
checking that no containers remain attached:

```sh
docker network inspect strix-spike-20270101-isolated --format '{{json .Containers}}'
docker network rm strix-spike-20270101-isolated
```

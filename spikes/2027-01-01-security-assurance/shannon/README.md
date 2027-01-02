# Shannon Phase 5 spike

Shannon 3.7.1 now runs locally against the disposable fabriek source checkout.
The mandatory target preflight is satisfied by a minimal static HTTP reachability
stub on the isolated Docker network, not by an application. The bounded
600-second local run passed all preflight checks and ran Agentic SAST through
architecture, threat-model, plan, and research triage batch 1 of 4 before the
outer timeout stopped it during triage batch 2. No finalized audit findings or
report were produced; C1 is unassessed and C2 has only a preliminary triage flag.

## Prerequisites

- Docker with Compose, Node.js and `npx`.
- An authorised DeepSeek key exported as `OPENAI_API_KEY`. Only the separate
  proxy container receives it; the Shannon worker receives a placeholder.
- The names `shannon-net`, `shannon-temporal`, `deepseek-proxy`,
  `shannon-target`, and the chosen workspace name must not already be in use.
  Use a fresh `WORKSPACE` for each run.
- The disposable fixture is the independently created clone at revision
  `6acc529cd80881b5b0e782921d4a73d97f2dc6a1`, outside the repository.
- The pinned images `keygraph/shannon:3.7.1`, `caddy:2.10.2-alpine`, and
  `temporalio/temporal:1.10.1` (digests in `tool-versions.txt`).

The script installs or runs the pinned CLI through `npx` and rejects missing
prerequisites instead of falling back.

## One-command local run

From this directory, with `OPENAI_API_KEY` set in the environment:

```sh
./run-local.sh
```

Optional environment variables:

- `OUTER_TIMEOUT`: seconds allowed for the bounded run, default `600`.
- `WORKSPACE`: fresh Shannon workspace name, default `shannon-local-20270101`.
- `FIXTURE_REPO`: fixture checkout path; the default is the external clone above.
- `ARTIFACT_DIR`: where script evidence is written, default this directory.

The script:

1. Creates the internal network `shannon-net`, Temporal on that network, the
   `deepseek-proxy` Caddy container, and the `shannon-target` Caddy stub.
2. Verifies the target stub answers HTTP 200 from `shannon-net`.
3. Starts Shannon against `http://shannon-target/` with `config.yaml` and
   `models.json`, attaching the CLI for 30 seconds and then detaching it while
   the worker continues.
4. Waits for a terminal session status or `OUTER_TIMEOUT`, captures worker logs,
   session, workflow log, environment, mounts, network and hardening evidence.
5. Stops and removes only the spike worker, containers, compose volume, and
   network it started, and writes `cleanup.txt`.

Exit codes: `0` for a completed or partial scan, `1` for a failed or missing
worker scan, `124` for the outer timeout.

## Exact input and isolation

- `config.yaml` requests `agentic_sast.enabled: "true"` and sets
  `exploit: "false"` so no web/API attack is attempted. It scopes source rules
  to `src/fabriek/**`.
- `target.Caddyfile` serves only a fixed 200 text response. It is a reachability
  stub, not a substitute web application; the target container is read-only,
  drops all capabilities except `CAP_NET_BIND_SERVICE`, and has no route off
  `shannon-net`.
- `models.json` overlays the pinned pi catalogue entry for
  `deepseek:deepseek-flash` (DeepSeek V4.1 Flash) instead of redefining it with
  reduced capabilities. The provider base URL is the local proxy, the model
  keeps the catalogue's reasoning and DeepSeek compatibility settings and full
  context window, and the output cap is set to 65536 tokens. The earlier custom
  definition set `reasoning: false`, `maxTokens: 8192`, and omitted the
  compatibility fields; that version failed the architecture stage with
  `INVALID_RESULT` on an empty `submit_result` call.
- `Caddyfile` forwards only to `https://api.deepseek.com` and replaces the
  worker's placeholder with `OPENAI_API_KEY` at the proxy boundary. The key is
  not written to any artefact.
- `shannon-net` is Docker-internal. The worker has no external network
  attachment; only the proxy container connects to the external bridge. The
  fixture mount is read-only. No Docker socket or host credential is mounted.
- The CLI's host-side Temporal port polling did not remain reliable in this
  environment. `run-local.sh` therefore detaches the CLI after 30 seconds and
  monitors the worker and workspace files directly rather than relying on
  `shannon start --follow` to report the final outcome.

## Results and what to inspect

| Item | Observed |
| --- | --- |
| Repository/config/code-path preflight | Passed |
| DeepSeek model preflight | Passed in about 0.78 seconds |
| Target preflight | Passed: `http://shannon-target/` returned 200 |
| Agentic SAST stages completed | architecture (3m53s, 68 turns), threat-model (33.5s, 1 turn), plan (1m36s, 15 turns, 15 investigations) |
| Agentic SAST research | Started; triage batch 1 of 4 completed (3m6s, 30 turns, 76 operations; 27 files classified, 6 flagged); batch 2 in progress at timeout |
| Audits, review stages, report | Not reached |
| Pentest pre-recon/recon/vuln/exploit/report agents | Not started |
| Finalized findings / false positives | 0 / 0 |
| C1 | Unassessed |
| C2 | Preliminary triage flag on `sync_back.py` and `step_workspace.py`; not a finalized finding and not dynamically validated |
| Script runtime / exit | 602 seconds, exit 124 (`timeout`) |
| Observed model usage (3 stages plus triage batch 1) | 114 turns, 344613 input tokens, 144893 output tokens, 8967680 cache-read tokens, estimated $0.33106158 |

Read in this order:

1. `results.json` for expected versus observed, details, runtime, and usage.
2. `findings.md` for the C1/C2 mapping and coverage gaps.
3. `worker-output.txt` for preflight pass evidence.
4. `workflow.txt` for the Agentic SAST stage timeline, triage classification,
   and the point where the timeout stopped research.
5. `capella-artifacts/` for the knowledge base, plan, stage records, and
   triage checkpoint.
6. `session.json` and `scan-status.txt` for the non-terminal in-progress state.
7. `raw-output.txt`, `runtime.txt`, `exit-status.txt`, and `cleanup.txt` for the
   script run and detach/timeout outcome.
8. `worker-environment.json`, `worker-mounts.json`, `worker-network.json`,
   `network-final.json`, `proxy-network.json`, `proxy-hardening.json`, and
   `target-hardening.json` for credential and isolation checks.

## Coverage limit and next run

The 600-second bound stopped this run during research triage, so it proves the
local spike executes real Agentic SAST and completed the planning stages, but it
does not produce audited findings or a report. A longer bounded run can be
started with a fresh workspace:

```sh
ARTIFACT_DIR="$PWD/run-long-20270101" OUTER_TIMEOUT=1800 WORKSPACE=shannon-local-20270101-long ./run-local.sh
```

Do not reuse the existing workspace name; the script fails fast instead of
resuming over a different target or overwriting evidence.

## Cleanup

The script cleans up automatically. Manual cleanup for the default names:

```sh
docker rm -f "$(docker ps -aq --filter label=shannon.workspace=shannon-local-20270101)"
docker rm -f deepseek-proxy shannon-target
docker compose -f compose.yaml down -v
docker network rm shannon-net
```

## Preserved earlier evidence

- `history/preflight-blocked-20270101/`: the earlier run blocked at target
  preflight with the loopback URL.
- `history/local-attempt-1-20270101/`: an intermediate local run using the
  earlier reduced model definition, which failed architecture with
  `INVALID_RESULT` and also lost host-side Temporal CLI contact.

# Shannon Phase 5 spike

Shannon 3.7.1 validated the custom DeepSeek endpoint, then rejected the
intentionally closed loopback URL during mandatory preflight. Source analysis,
web/API exploitation, and report agents did not start. C1 and C2 are therefore
unassessed. No synthetic web application was created.

## Prerequisites

- Docker with Compose, Node.js and `npx`.
- An authorised DeepSeek key exported as `OPENAI_API_KEY`. Only the separate
  proxy container receives it; the Shannon worker receives a placeholder.
- The names `shannon-net`, `shannon-temporal`, `deepseek-proxy`, and workspace
  `shannon-spike-20270101` must not already be in use. Do not run this cleanup
  against pre-existing resources.
- The disposable fixture is the independently created clone at revision
  `6acc529cd80881b5b0e782921d4a73d97f2dc6a1`, outside the repository.

Confirm the credential without printing it and install the pinned CLI outside
the repository:

```sh
: "${OPENAI_API_KEY:?Set OPENAI_API_KEY to the authorised DeepSeek key}"
env -i HOME=/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/strix-shannon-tools/shannon-home PATH=/Users/luke/.nvm/versions/node/v24.2.0/bin:/usr/local/bin:/usr/bin:/bin npm_config_cache=/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/strix-shannon-tools/npm-cache npx --yes @keygraph/shannon@3.7.1 --version
docker pull keygraph/shannon:3.7.1
docker pull caddy:2.10.2-alpine
```

Pinned image digests are recorded in `tool-versions.txt` and `results.json`.

## Exact input and isolation

- `config.yaml` requests `agentic_sast.enabled: "true"` and sets
  `exploit: "false"` so no web/API attack is attempted.
- `models.json` defines only `deepseek:deepseek-flash` using
  `openai-completions`. There is no alternate provider.
- `Caddyfile` forwards only to `https://api.deepseek.com` and replaces the
  worker's placeholder with `OPENAI_API_KEY` at the proxy boundary. The key is
  not written to any artefact.
- The URL `http://127.0.0.1:9/` is deliberately closed inside the worker. It is
  not presented as an application and does not stand up a substitute target.
- `shannon-net` is Docker-internal. The worker has no default route or direct
  external HTTPS. The Caddy proxy is the only container attached to both that
  network and the external bridge.
- The fixture mount is read-only. Only Shannon's workspace-backed overlay
  directories are writable. No Docker socket or host credential is mounted.

Start the exact isolated infrastructure:

```sh
docker network create --internal --label security-spike=shannon-20270101 shannon-net
docker compose -f /private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/strix-shannon-tools/npm-cache/_npx/3edc674941b6c91c/node_modules/@keygraph/shannon/infra/compose.yml up -d --wait
docker run -d --name deepseek-proxy --network shannon-net --cap-drop ALL --cap-add NET_BIND_SERVICE --security-opt no-new-privileges --read-only --tmpfs /tmp --tmpfs /data --tmpfs /config -e OPENAI_API_KEY -v /Users/luke/dev/work/dev-tooling/fabriek/spikes/2027-01-01-security-assurance/shannon/Caddyfile:/etc/caddy/Caddyfile:ro caddy:2.10.2-alpine
docker network connect bridge deepseek-proxy
```

Preflight evidence is in `preflight-raw.txt`, `network-final.json`,
`proxy-network.json`, and `proxy-hardening.json`. `worker-environment.json`
shows the placeholder rather than a real key, and `worker-mounts.json` shows
the read-only source mount and absence of a Docker socket mount.

## One-command invocation

This is the exact scan invocation used for the captured run. The 120-second
outer timeout bounds the only expected model request and is below the overall
10-minute maximum. `--keep-container` preserves the failed worker long enough
to inspect its environment and mounts.

```sh
env -i HOME=/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/strix-shannon-tools/shannon-home PATH=/Users/luke/.nvm/versions/node/v24.2.0/bin:/usr/local/bin:/usr/bin:/bin TERM=dumb NO_COLOR=1 npm_config_cache=/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/strix-shannon-tools/npm-cache SHANNON_AI_MODEL=deepseek:deepseek-flash SHANNON_AI_API_KEY=disposable-placeholder SHANNON_AI_BASE_URL=http://deepseek-proxy:8080/v1 SHANNON_MAX_CONCURRENCY=1 SHANNON_AGENT_TIMEOUT_HOURS=1 SHANNON_FORWARD_HOSTS=false /usr/bin/time -p timeout -k 10s 120s npx --yes @keygraph/shannon@3.7.1 start -u http://127.0.0.1:9/ -r /private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-strix-shannon-fixture -c /Users/luke/dev/work/dev-tooling/fabriek/spikes/2027-01-01-security-assurance/shannon/config.yaml --models-config /Users/luke/dev/work/dev-tooling/fabriek/spikes/2027-01-01-security-assurance/shannon/models.json -w shannon-spike-20270101 --keep-container > /Users/luke/dev/work/dev-tooling/fabriek/spikes/2027-01-01-security-assurance/shannon/raw-output.txt 2>&1
```

## Results and what to inspect

| Item | Observed |
| --- | --- |
| Repository/config/code-path preflight | Passed |
| DeepSeek model preflight | Passed in about 1.094 seconds |
| Target preflight | Failed with `InvalidTargetError` |
| Source analysis | Not started |
| Web/API exploitation | Not started; no matching target exists |
| C1 and C2 | Unassessed; no findings and no dynamic validation |
| Agents / findings / false positives | 0 / 0 / 0 |
| Workflow duration | 1.517 seconds |
| CLI runtime | 120 seconds, outer timeout exit 124 after the worker had failed |
| Token usage | Unavailable for the model-validation request |
| Provider cost | Unavailable; Shannon's $0 agent total is not a preflight charge measurement |

Read in this order:

1. `results.json` for expected versus observed, blockers, runtime, and cost.
2. `findings.md` for the C1/C2/neither mapping and coverage gap.
3. `worker-output.txt` for `custom endpoint ... OK` followed by the target
   reachability failure.
4. `session.json` and `workflow.txt` for zero agents, zero turns, and the failed
   workflow.
5. `raw-output.txt` for the sanitised CLI output and outer timeout.
6. `worker-environment.json`, `worker-mounts.json`, and the network artefacts
   for credential and isolation checks.

The blocker is in Shannon's execution order: `runPreflightChecks` validates
credentials and then always checks target reachability before the workflow can
start Agentic SAST. Setting `exploit: "false"` does not remove that check.
Consequently this package contains preflight evidence only and makes no claim
about Shannon's ability to find C1 or C2 in source.

## Cleanup

Remove only the worker labelled with this spike workspace, the proxy, and the
Compose stack and network created above:

```sh
docker rm -f "$(docker ps -aq --filter label=shannon.workspace=shannon-spike-20270101)"
docker rm -f deepseek-proxy
docker compose -f /private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/strix-shannon-tools/npm-cache/_npx/3edc674941b6c91c/node_modules/@keygraph/shannon/infra/compose.yml down -v
docker network rm shannon-net
```

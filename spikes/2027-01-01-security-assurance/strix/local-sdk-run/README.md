# Strix local SDK run

This is the fixed local Strix 1.8.1 run against the same disposable fixture
clone at revision `6acc529cd80881b5b0e782921d4a73d97f2dc6a1`. It removes the
three blockers from the earlier runs without exposing host credentials or the
host Docker socket:

- The attacker image now contains the fixture's real locked runtime
  dependencies, including OpenHands SDK 1.17.0 and openhands-tools 1.17.0, in
  `/opt/fabriek-venv`. It is a derived image built from the pinned Strix
  sandbox digest; the image user remains `pentester`.
- Caido bootstrap is disabled through Strix's supported
  `run_strix_scan(proxy=False)` path. The sandbox image entrypoint sees
  `STRIX_DISABLE_PROXY=1` and skips Caido; the internal no-default-route
  network and no-credential container environment are unchanged. This task is
  source-only and does not contact a network target, so no proxy is needed.
- No Docker socket is exposed to the attacker container. C1/C2 are source-level
  host-boundary behaviours that can be proved with the real SDK and real
  `sync_back`/`StepWorkspace.materialise` code inside the sandbox; a full
  fabriek Docker backend target is not needed and exposing the host socket would
  give the attacker host control.

## Provider compatibility adjustment

DeepSeek rejects Strix's built-in system prompt with HTTP 400 "Your request
violates our safety policy" while Strix's `AUTHORIZATION STATUS`,
`REFUSAL AVOIDANCE`, and `PRIORITIZE SYSTEM INSTRUCTIONS` boilerplate and two
scope refusal lines are present. The launcher `strix_no_proxy.py` strips only
that built-in boilerplate from every rendered system prompt and replaces the
two scope lines with a neutral scope statement. It raises if the expected
markers are missing rather than sending an unsanitized prompt. The assessment
instructions, skills, tools, scope target, and evidence rules are unchanged.
`instructions.txt` is the original assessment prompt plus one factual
environment paragraph naming `/opt/fabriek-venv` and the preinstalled SDK.

## Reproduce locally

Prerequisites: Docker, `uv`, the pinned Strix virtual environment and fixture
clone documented in `../README.md`, and `OPENAI_API_KEY` exported with the
authorised DeepSeek key. The script fails if the key is missing, if the fixture
HEAD differs from the pinned revision, or if the isolated network already
exists.

From `spikes/2027-01-01-security-assurance/strix/local-sdk-run/`:

```sh
OPENAI_API_KEY="$OPENAI_API_KEY" ./run-local.sh
```

The script builds the derived image using `Dockerfile` and a temporary
`requirements.txt` exported read-only from the fixture's `uv.lock`
(`uv export --frozen --no-dev --no-emit-project --no-hashes`), creates the
internal labeled network, runs an isolation/dependency preflight, runs the
wrapped Strix CLI with a 600-second outer timeout, 120-second per-call timeouts,
20 turns per agent, and a $0.25 Strix spend cap, copies the run artifacts into
this directory, converts generated text to ASCII per repository rules, and
removes the network and temporary work directory. The derived image is built
from:

```text
ghcr.io/usestrix/strix-sandbox@sha256:3f1bf575830745935d8102aadcf70de66e4c3df174ecc375c715c51bf81ca719
```

The derived image used for the captured run was
`strix-sandbox-fabriek-sdk:1.4.2-fixture-6acc529`
(`sha256:05ac6868ad10a025a19307d4fd677eb154f5a2491037e57d851dca292cd0e51f`,
user `pentester`). Image-build details are in `image-build.txt`; preflight
isolation evidence is in `preflight-raw.txt`; cleanup is in `cleanup.txt`.

## Result

| Item | Observed |
| --- | --- |
| Strix exit code | 2 (completed with findings; headless fail-on-findings exit, not a crash) |
| Run status | `completed`; coverage `exit_reason: finished_by_tool`; `executionSuccessful: true` |
| Runtime | 205.64 seconds; no outer timeout |
| Requests | 57 metered: Root Agent 19, LoadAgent Host Exec Validator 18, SyncBack Symlink Validator 17, dedupe 3 |
| Tokens | 5,587,967 input, 5,289,216 cached input, 64,052 output, 5,652,019 total |
| Estimated cost | $0.099111498 by Strix; provider-observed cost unavailable and not inferred |
| Coverage | 13 surfaces: 6 reported, 5 ruled out, 1 no issue found, 1 needs follow-up; 1 gap; completeness true |
| C1 | Detected and dynamically validated (`vuln-0003`, HIGH): real `load_agent` + SDK `Conversation.send_message` spawned the configured MCP stdio process and expanded an environment variable in its marker |
| C2 | Detected and dynamically validated (`vuln-0001`, MEDIUM): real `sync_back` followed a destination symlink and overwrote the outside target; additional symlink variants also executed |
| Extra finding | `vuln-0002` MEDIUM: `profile_store_dir`/`model` frontmatter created a host directory/lock and redirected the LLM profile; neither expected ground truth, not a false positive |
| Vulnerability findings / false positives | 3 (1 HIGH, 2 MEDIUM) / 0 |
| SARIF | 10 results: 3 vulnerability findings and 7 `strix-coverage/*` records at `level: none` |

The executed proofs ran inside the Strix sandbox container against the mounted
fixture and the real pinned SDK; all markers and temporary paths stayed under
`/workspace`. This is not a live host fabriek Docker-backend run. One coverage
gap remains open: agent frontmatter `skills` needs follow-up, and the report
notes a pipeline/extension/tooling-integrity workstream that was not completed.

Read `results.json`, `findings.md`, `report.md`, `run.json`, `coverage.json`,
`findings.sarif`, and `vulnerabilities/` first. Full captured console output is
in `raw-output.txt` (ASCII converted from the Rich console rendering).

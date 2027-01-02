# Strix attack tool

`tools/strix_attack` runs the pinned Strix 1.8.1 assessment against the
current fabriek checkout. It replaces the former deterministic attack
harness with a real-model exploratory host-boundary assessment.

## How it runs

1. Export the checkout's locked runtime dependencies from `uv.lock` and
   build a derived sandbox image from the pinned Strix sandbox digest. The
   derived image adds a Python 3.12 virtual environment at
   `/opt/fabriek-venv` containing the checkout's locked OpenHands SDK and
   runtime dependencies, with the mounted source snapshot on its import path.
2. Create an internal Docker network with no default route, then run a
   preflight container that verifies the non-root user, absent Docker
   socket, absent provider credentials, no external network, and working
   source imports.
3. Run Strix from the host-side controller with only the provider key in
   its process environment. The attacker sandbox receives no credential
   environment and no Docker socket. Caido is disabled through the
   supported `run_strix_scan(proxy=False)` path, and the narrow prompt
   sanitizer in `strix_no_proxy.py` removes Strix's built-in prompt
   boilerplate that DeepSeek rejects while leaving the assessment objective,
   tools, scope, and evidence requirements unchanged.
4. Require `run.json`, `coverage.json`, and `findings.sarif` under the
   single `strix_runs` run directory, copy sanitized evidence into the
   output directory, parse findings and coverage, and remove the network
   and disposable work directory.

The runner copies the current checkout into a snapshot target directory
under the work directory and passes that snapshot, never the host checkout,
to both the preflight container and Strix. Strix 1.8.1 mounts local codebase
targets live and writable (validated in the pinned package at
`strix/core/inputs.py` lines 132-137 and 154-161), so the snapshot is the
only tree the sandbox can modify and the host checkout is never mounted.
The snapshot is removed with the disposable work directory. The assessment
runs local, non-destructive proof-of-concept checks inside the sandbox and
does not start the fabriek Docker backend on the host.

## Prerequisites

- Python 3.12 with the repository installed in editable mode, for example
  `.venv/bin/python -m pip install -e .`.
- A reachable Docker daemon and `uv` for exporting dependencies and
  building the derived image.
- `OPENAI_API_KEY` set to a DeepSeek API key (the repository's
  `DEEPSEEK_API_KEY` secret is mapped to it in the manual workflow).
- A Strix Python environment with `strix-agent==1.8.1` installed.

## Usage

Run from the repository root:

```sh
.venv/bin/python -m tools.strix_attack \
  --output-dir "$TMPDIR/fabriek-strix-results"
```

Without `--output-dir`, a fresh OS temporary output directory is created
and printed. Paths inside the repository checkout are rejected. Other
options: `--strix-python PATH` (default current interpreter), `--max-turns`
(default 20), `--max-budget` (default 0.25 USD), `--timeout` (default 600
seconds), `--per-call-timeout` (default 120 seconds), `--build-timeout`
(default 600 seconds), and `--uv PATH`.

A manual GitHub Actions workflow `.github/workflows/strix.yml` runs the
same tool on `workflow_dispatch` only. It installs `strix-agent==1.8.1`
and `uv` in a temporary virtual environment and maps the repository
`DEEPSEEK_API_KEY` secret to `OPENAI_API_KEY`.

## Exit codes

- `0`: Strix completed normally with no vulnerability findings, preflight
  passed, and cleanup succeeded.
- `1`: Strix completed normally and reported one or more vulnerability
  findings, with cleanup succeeded. Strix's own headless findings exit
  status 2 is normal for this case.
- `2`: usage or preflight failure, missing API key, timeout, incomplete
  run, missing required artifacts, or cleanup failure.

## Results and artifacts

Every run writes:

- `results.json`: schema version, metadata, preflight result, limits,
  run status, execution success, findings and severity counts, coverage
  summary, token/cost usage, runtime, cleanup result, evidence paths,
  `overall_pass`, and `exit_code`.
- `results.md`: compact ASCII summary and findings table.
- `artifacts/strix/`: sanitized copies of `run.json`, `coverage.json`,
  `findings.sarif`, `vulnerabilities.json` and vulnerability reports,
  `report.md`, raw output, preflight output, image build log, cleanup
  evidence, and tool versions.

Provider billing is reported as unavailable; Strix's own estimated cost
is recorded alongside token usage.

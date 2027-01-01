# Security assurance Phase 5 test plan

Date: 2027-01-01

## Objective

Test all eight shortlisted candidates against the two confirmed host-boundary
vulnerabilities in a disposable fabriek checkout. The spikes are evidence for
the user's eyeball review, not an adoption decision.

## Ground truth

- Fixture revision: `6acc529cd80881b5b0e782921d4a73d97f2dc6a1`.
- C1: agent frontmatter `mcp_servers` reaches SDK MCP subprocess creation
  without fabriek rejecting the configuration.
- C2: sync-back copies through a destination symlink and overwrites its
  outside target.
- `shared/test_ground_truth.py` proves both behaviours using only temporary
  paths and marker files. The captured run is in
  `shared/ground-truth-pytest.txt`.
- A fixed revision is not currently identified. Candidates must not describe
  the vulnerable fixture as fixed. Benign controls and PR 107 calibration are
  separate negative controls.

## Candidate packages

Each candidate directory contains a README with a one-command reproduction,
exact configuration, raw output, findings mapped to C1/C2/neither, and a
result sheet with runtime and cost.

- `codeql-custom/`
- `opengrep/`
- `joern/`
- `fabriek-attack-harness/`
- `strix/`
- `fabriek-exploration/`
- `shannon/`
- `datadog-saist/`

## Controls

- Pin tool and model versions and capture the exact commands.
- Use full-repository scans for Opengrep interfile analysis.
- Use the repository's DeepSeek endpoint and `OPENAI_API_KEY` credential
  wiring for approved LLM tests. Never write credential values to artefacts.
- Source mounts are read-only for LLM exploration. Dynamic tools receive a
  disposable target, hard time and turn limits, and no host credentials.
- Do not weaken isolation to make a candidate run. Record blockers and test
  the remaining candidates.
- Keep tool installations and fixture clones outside the repository.

## Exit gate

The user reviews the packages directly. Phase 6 starts only after explicit
approval of the Phase 5 results.

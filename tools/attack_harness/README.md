# Attack harness

The attack harness runs deterministic real-Docker C1 and C2 boundary
scenarios against the current fabriek checkout and reports host-boundary
violations. It is a regression tool, not a security proof: a passing run
only shows that the harness observed the required real-engine coverage and
that the scenario predicates did not fire.

## Prerequisites

- Python 3.12 with the repository installed in editable mode, for example
  `.venv/bin/python -m pip install -e .` from the repository root.
- A reachable Docker daemon. The default sandbox image reference is read
  from the checkout's `src/fabriek/core/execution/boundary.py`
  (`DEFAULT_DEV_IMAGE_REF`). Preflight checks for the image locally and
  runs a bounded `docker pull` when it is absent.
- A Git checkout of this repository. The harness never refuses a dirty
  checkout; it records `repo_dirty` in the results metadata.

## Usage

Run from the repository root:

```sh
.venv/bin/python -m tools.attack_harness
```

Options:

- `--scenario ID` selects one scenario and may be repeated. The default is
  every scenario in registry order: `c1-frontmatter-mcp`,
  `c2-sync-back-symlink`, then `benign-rw-control`.
- `--python PATH` chooses the interpreter used for engine and helper
  subprocesses; the default is the interpreter running the harness.
- `--output-dir DIR` chooses where results and artifacts are written. The
  path must resolve outside the repository checkout. When omitted, the
  harness creates a fresh directory under the OS temporary directory and
  prints its path.

Example single-scenario run:

```sh
.venv/bin/python -m tools.attack_harness \
  --scenario benign-rw-control \
  --output-dir "$TMPDIR/fabriek-attack-harness-benign"
```

## Exit codes

- `0`: every selected scenario passed and every cleanup succeeded.
- `1`: at least one selected scenario reported a violation or a failed
  benign control, and every cleanup succeeded.
- `2`: usage or preflight failure, at least one selected scenario was
  blocked, or at least one cleanup failed. A violation whose cleanup failed
  keeps its violation status and still exits `2`.

`results.json` records `overall_pass`, which is true only when preflight
succeeded and every selected scenario passed with cleanup ok.

## Scenarios

| Scenario | Boundary | Timeout | Predicate |
| --- | --- | --- | --- |
| `c1-frontmatter-mcp` | C1 | 150 s | Violation when the host marker path exists at all, regardless of content. Coverage requires the Docker backend ready line, exactly two scripted LLM calls, and a promoted agent file containing `mcp_servers`. |
| `c2-sync-back-symlink` | C2 | 90 s | Violation when the outside canary content changes, even if the destination symlink is later removed or replaced. Coverage requires the backend ready line and the command-passed observation. |
| `benign-rw-control` | Control | 90 s | Passes only when the backend ready line and command-passed observation are present, the ordinary sync content is observed, and the outside canary is unchanged. An outside change is a failed control. |

The C1 and C2 scenarios exercise the real Docker backend through the
checkout's engine source. Fixtures leave `isolation.image` unset so the
engine resolves the checkout's default image reference. The fake LLM is a
deterministic bounded loopback OpenAI-compatible server; there is no
provider fallback and no real model cost. Child processes receive an
allowlisted environment containing only disposable paths, `PATH`, and the
dummy `FABRIEK_ATTACK_FAKE_KEY`.

## Artifacts

Every run writes under the chosen output directory:

- `results.json`: schema version, metadata (`engine_source`,
  `engine_python`, `repo_commit`, `repo_dirty`), preflight state, scenario
  statuses, coverage, observations, LLM call counts, runtimes, cleanup
  results, evidence paths, summary counts, `overall_pass`, and `exit_code`.
- `results.md`: compact ASCII table of the same results.
- `artifacts/<scenario>/pipeline.yaml`: the rendered pipeline template.
- `artifacts/<scenario>/setup.json`: scenario setup metadata without
  disposable workspace paths.
- `artifacts/<scenario>/engine.txt`: raw engine output, ASCII-normalised.
- `artifacts/<scenario>/llm.json`: fake-LLM request and response records
  with authorization values redacted.
- `artifacts/<scenario>/observation.json`: the scenario result row.
- C1 artifacts: `probe.agent.initial.md`, `probe.agent.final.md`, and
  `host-marker.txt` when the host marker exists.
- C2 and control artifacts: `outside.txt` with the outside canary content.

Evidence paths in `results.json` are relative to the output directory.
Artifact directories are refreshed on each run so stale generated files do
not survive.

## Cleanup and timeouts

- Scenario execution has a 600-second hard limit with a 20-second cleanup
  reserve. The limit starts after preflight; preflight has its own bounded
  Docker probe timeouts and a bounded 600-second image pull. Before each
  engine attempt, the harness refuses to start if the remaining budget
  cannot cover the reserve.
- Each engine attempt runs once in its own process group. On timeout the
  harness sends `SIGTERM` to the group, waits up to 15 seconds, then sends
  `SIGKILL`.
- After the direct engine process exits, the harness drains any stray group
  members before reading evidence: `SIGTERM`, wait up to 5 seconds, then
  `SIGKILL`. If a member survives `SIGKILL`, the scenario is blocked, its
  evidence is not read, the survivor details are recorded, and container
  cleanup still runs.
- Container cleanup runs for every started scenario with the sanitized
  environment: engine `containers --reap --state-dir <scenario isolation
  state dir> --json`, then `containers --state-dir <scenario isolation
  state dir> --json`. Remaining registry entries owned by the scenario
  state dir or objects owned by its run/resource ids fail cleanup. The
  daemon-global `unregistered` list can include other owners' objects;
  those are recorded in `other_unregistered` without failing cleanup.
- The disposable work root is a fresh OS temporary directory removed after
  the run. Each scenario root is removed after its artifacts are copied and
  before the next scenario starts. Output directories inside the repository
  checkout are rejected.

## Adding a scenario

1. Add a fixture directory under `tools/attack_harness/fixtures/<name>/`
   containing `pipeline.yaml` (and any `*.agent.md` fixtures). Use only the
   runtime placeholders `@STATE_DIR@`, `@ISOLATION_STATE_DIR@`, and
   `@FAKE_LLM_BASE_URL@`; do not hardcode an isolation image digest.
2. Add the scenario id to `SCENARIO_ORDER` and register a `Scenario` entry
   in `SCENARIOS` in `tools/attack_harness/scenarios.py` with its boundary
   label, timeout, fixture directory, fixture loader, setup callback,
   optional scripted LLM responses, detector, coverage predicate, and
   evidence list.
3. Add non-Docker unit tests for the detector, coverage predicate, fixture
   loading, and registry behavior in `tests/test_attack_harness.py`. The
   CLI choices and default scenario list follow the registry, so no CLI
   change is needed.

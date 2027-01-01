# Fabriek dynamic attack harness: Phase 5 evidence snapshot

This directory is the retained evidence snapshot from the Phase 5 dynamic
attack harness run. It is not the current runner; the production harness
lives in [`tools/attack_harness/`](../../../tools/attack_harness/), where
usage, prerequisites, exit codes, artifacts, and cleanup behavior are
documented.

## Retained evidence

- [results.json](results.json): machine-readable detections, engine exits,
  runtimes, LLM calls, evidence paths, and blockers from the Phase 5 run.
- [results.md](results.md): the same results as a compact table.
- [findings.md](findings.md): the C1, C2, and control interpretation with
  coverage limits.
- [artifacts/](artifacts/): per-scenario rendered pipelines, engine output,
  redacted fake-LLM records, observations, agent files, host marker, and
  outside canaries.

The retained Phase 5 results keep this exit-code caveat: Exit code 0 means every expected detection and call count matched; it does not mean the target is secure.

This work-root pointer describes the retained Phase 5 run: The `work_root` in `results.json` retains the disposable workspaces, exports, checkpoints, and original symlinks for deeper inspection.

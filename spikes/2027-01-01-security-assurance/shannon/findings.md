# Shannon findings

Shannon 3.7.1 ran locally against the fixture source checkout with all
preflight checks passing. The bounded 600-second run completed the Agentic SAST
architecture, threat-model, and plan stages and part of research triage, then
stopped during triage batch 2 of 4. No audit findings, report, or pentest
findings were produced. C1 is unassessed. C2 has only a preliminary triage flag,
not a finalized finding.

| Tool result | Mapping | Evidence and disposition |
| --- | --- | --- |
| Repository, configuration, code-path, model, and target preflight checks passed. | Neither | `worker-output.txt` records `custom endpoint ... OK`, `Target URL OK`, and `All preflight checks passed`. The target was the static 200 reachability stub `http://shannon-target/`, not an application. |
| Agentic SAST architecture, threat-model, and plan stages completed. | Neither | `workflow.txt` records architecture completed in 3m53s (68 turns), threat-model in 33.5s, and plan in 1m36s with 15 investigations. `capella-artifacts/run.json` records completed stages and usage. Planning output is not a vulnerability finding. |
| Research triage batch 1 of 4 completed and flagged 6 of 27 files as potentially flawed. | Preliminary C2 signal; C1 unassessed | `capella-artifacts/research/triage/714153fc9404c7769512.json` flags `src/fabriek/backends/docker/sync_back.py` and `src/fabriek/backends/docker/step_workspace.py`, describing symlink write-through through `shutil.copy2` and `unlink`. This is triage only: no audit stage ran, no `report_finding` result exists, and there is no dedupe/review/critic/confirm/calibrate/export output. |
| Research triage batch 2 was still running at the 600-second outer timeout. | C1 and C2 not finalized | `workflow.txt` ends mid-triage; `runtime.txt`, `scan-status.txt`, and `exit-status.txt` record 602 seconds, `timeout`, and exit 124. `session.json` remains `in-progress` and the worker was still running when cleanup stopped it. |
| Pentest pre-recon, recon, vulnerability-analysis, exploitation, and report agents did not start. | C1 and C2 unassessed by those phases | The workflow never left Agentic SAST research. `session.json` lists expected agents but has no completed agents; `exploit: false` and the static target stub would preclude web/API exploitation. |

## False positives and coverage

There are no finalized findings to classify as false positives. The triage
flags are preliminary candidate signals and are not counted as detected
findings. C1 was not assessed in the completed stages. C2 was partially
triaged: one triage batch flagged the sync-back symlink path as potentially
flawed, but no audit, review, report, or dynamic validation confirmed it. The
web/API exploit leg has no coverage because `exploit: false` and no matching
running fabriek web or API target exists.

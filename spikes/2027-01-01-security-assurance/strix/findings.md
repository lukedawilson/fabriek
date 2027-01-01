# Strix findings

Two runs are kept separate: the original three-turn orientation and one
additional 12-turn assessment. Neither run filed a vulnerability or executed a
C1/C2 proof of concept. The extended run reviewed more surfaces but did not
complete either ground-truth analysis.

## Original three-turn run: orientation only

The original `findings.sarif` has an empty `results` array, and `coverage.json`
records zero reviewed surfaces, zero filed findings, and an
`agent_recorded_no_coverage` gap. Its completed status is not a clean result.

| Tool result | Mapping | Evidence and disposition |
| --- | --- | --- |
| Agent frontmatter and host-side agent binding were named as surfaces for later review. | C1-related orientation, not a C1 detection | Root `report.md` and `run.json` contain the orientation note. The agent did not trace `load_agent` into SDK MCP creation and did not execute a marker proof. |
| `src/fabriek/backends/docker/sync_back.py` was named as a surface for later review. | C2-related orientation, not a C2 detection | Root `report.md` and `run.json` contain the path only. No destination symlink was created and no outside-target marker was overwritten. |
| No vulnerability report was filed and no exploit was executed. | Neither | Root `findings.sarif` has no results. Root `run.json` lists four orientation `exec_command` calls and one `finish_scan` call, with no PoC evidence. |

## Extended 12-turn run

The extended package is in `extended-12-turn/`. It used 40 metered requests
across four agents. `coverage.json` records four surfaces and six gaps, and
`findings.sarif` marks `executionSuccessful: false` because the agent-loading
and sync-back specialists were stopped. Its four SARIF entries are coverage
records with `level: "none"`, not vulnerability detections.

| Tool result | Mapping | Evidence and disposition |
| --- | --- | --- |
| Agent-loading review was attempted without the OpenHands SDK. The specialist used 11 requests, recorded no coverage, and was stopped. | C1 partially reviewed, not assessed to completion | No `mcp_servers` finding, no real `load_agent`/SDK execution, and no C1 PoC. Missing SDK packages blocked dynamic validation. |
| Sync-back review was attempted. The specialist used five requests, recorded no coverage, and was stopped. | C2 partially reviewed, not assessed to completion | No completed path analysis, no destination symlink experiment, and no C2 PoC. |
| `engine/stages.py` host subprocess fallback | Neither | `needs_follow_up`; reachability was not verified. This is an open lead, not a filed vulnerability. |
| `engine/onboarding/checks.py` and `config.py` profile commands | Neither | `needs_follow_up`; doctor reachability and profile constraints were not verified. |
| `engine/repo_fanout.py` manifest loading | Neither | Agent marked `ruled_out` after reviewing SafeLoader, path containment, and argv construction. |
| `engine/actions.py` commit, git, and PID actions | Neither | Agent marked `ruled_out` after reviewing argv use, hook-path pinning, and PID validation. |

The extended report mentions limited local pure-Python execution but also says
no candidate reached an executed proof of concept. That execution is not a
C1/C2 PoC and supports no dynamic detection claim.

## False positives and misses

There are no filed vulnerabilities in either run to classify as false
positives. Both confirmed ground-truth behaviours remain undetected. The
original run cannot assess detection because it ended during orientation; the
extended run cannot establish a clean result because C1/C2 analysis remained
incomplete. See `results.json` for separate run metrics and aggregate totals.

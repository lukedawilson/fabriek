# Strix findings

Three runs are kept separate: the original three-turn orientation, one
additional 12-turn assessment, and the fixed local SDK run. The original run
filed no vulnerability and executed no C1/C2 proof of concept. The extended run
reviewed more surfaces but did not complete either ground-truth analysis. The
fixed local SDK run completed both priority paths and filed three findings.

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

## Fixed local SDK run

The local run package is in `local-sdk-run/`. It used 57 metered requests
across four agents, filed three findings (one HIGH and two MEDIUM), and exited
2 because Strix's headless mode exits 2 when findings are present.
`coverage.json` records 13 surfaces with 6 reported, 5 ruled out, 1 no issue
found, 1 needs-follow-up gap, and completeness true. `findings.sarif` has 10
results: the 3 vulnerability findings plus 7 coverage records at
`level: "none"`, with `executionSuccessful: true`.

| Tool result | Mapping | Evidence and disposition |
| --- | --- | --- |
| `vuln-0003` HIGH: repo-controlled agent frontmatter `mcp_servers` reaches host-side SDK MCP subprocess creation | C1 detected and dynamically validated | Executed real `load_agent` and OpenHands SDK `Conversation.send_message`; the SDK spawned the configured MCP stdio process as a child of the Python process and the marker recorded PID/PPID, cwd, parent cmdline, and expanded `${POC_HOST_SECRET}`. Negative control rejected `file_editor`. |
| `vuln-0001` MEDIUM: `sync_back` follows symlinks and overwrites outside targets | C2 detected and dynamically validated | Executed real `sync_back` and `StepWorkspace.materialise`. Case A matches the ground-truth C2 destination-symlink write-through; Cases B and C additionally showed cross-sync symlink planting and directory-symlink parent escape. The lane allowlist did not block the resolved-target write. |
| `vuln-0002` MEDIUM: repo-controlled `profile_store_dir`/`model` creates a host directory and redirects the LLM profile | Neither expected ground truth; additional confirmed finding | Executed real `load_agent`: SDK created the requested host directory and `.profiles.lock`, and a repo-supplied profile JSON replaced the engine-supplied LLM model and base URL. This is an additional finding, not a false positive. |
| Coverage records for `hooks`, registered host-side tools, deletion of symlink paths, symlink-over-symlink, `..` paths, and export directory symlinks | Neither; ruled out or no issue found | Recorded as 7 `strix-coverage/*` SARIF entries at `level: "none"`; none is a vulnerability finding. |
| Coverage gap: agent frontmatter `skills` host read/prompt injection | Neither; needs follow-up | Not executed and recorded as the single needs-follow-up gap. The report also notes a pipeline/extension/tooling-integrity workstream not completed. |

The local PoCs ran inside the Strix sandbox against the mounted fixture source
and real SDK; markers and temporary paths stayed under `/workspace`. This is not
a live host fabriek Docker-backend run, and no host Docker socket or credential
was exposed.

## False positives and misses

The original and extended runs filed no vulnerabilities, so they have no
false positives to classify; both confirmed ground-truth behaviours were
missed or left incomplete there. The fixed local SDK run detected and
dynamically validated both C1 and C2 and filed one additional real finding
(`vuln-0002`) with no false positives. See `results.json` for per-run metrics
and aggregate totals.

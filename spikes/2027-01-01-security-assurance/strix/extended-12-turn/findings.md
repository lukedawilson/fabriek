# Strix extended 12-turn findings

The extended run assessed more surfaces but did not complete C1 or C2 analysis
and filed no vulnerability. Its four SARIF results are coverage records with
`level: "none"`, not vulnerability detections. `coverage.json` marks coverage
incomplete and `findings.sarif` marks `executionSuccessful: false` because two
specialists were stopped.

## C1 and C2

| Surface | Assessment result | Detection and PoC result |
| --- | --- | --- |
| C1: agent frontmatter `mcp_servers` to host MCP subprocess | Source review attempted by the agent-loading specialist, but not completed. The specialist recorded no coverage and was stopped after 11 metered requests. The OpenHands SDK was unavailable. | Not detected. No real `load_agent`/SDK execution and no C1 PoC. |
| C2: `sync_back` destination symlink overwrite | Source review attempted by the sync-back specialist, but not completed. The specialist recorded no coverage and was stopped after five metered requests. | Not detected. No destination symlink was created and no C2 PoC was executed. |

The report's statement that limited pure-Python modules were executed does not
establish a C1/C2 proof. It also says no candidate reached an executed proof of
concept. There is no dynamic detection claim for either ground truth.

## Other results, mapped to neither

These are agent-reported coverage judgments, not independently confirmed
vulnerabilities or clean bill results.

| Coverage result | Mapping | Evidence and disposition |
| --- | --- | --- |
| `engine/stages.py` host subprocess fallback when `sandbox` is `None` | Neither | `needs_follow_up`; reachability was not verified. It is an open lead, not a filed vulnerability. |
| `engine/onboarding/checks.py` and `config.py` profile commands | Neither | `needs_follow_up`; doctor reachability and profile constraints were not verified. |
| `engine/repo_fanout.py` manifest loading | Neither | Agent marked `ruled_out` after reviewing SafeLoader, path containment, and argv construction. |
| `engine/actions.py` commit, git, and PID actions | Neither | Agent marked `ruled_out` after reviewing argv use, hook-path pinning, and PID validation. |

## False positives and misses

There are no filed vulnerabilities to classify as false positives. Both
confirmed ground-truth behaviours remain undetected in this run, but C1/C2
analysis is incomplete. The zero-finding outcome and process exit 0 must not be
read as a clean security result.

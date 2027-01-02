# Strix local SDK run findings

This is the third Strix 1.8.1 run: the fixed local run against the same
disposable fixture at revision
`6acc529cd80881b5b0e782921d4a73d97f2dc6a1`. It completed with the real OpenHands
SDK installed in a derived sandbox image, no Caido bootstrap, and the same
internal no-default-route network. Strix filed three findings and exited 2
(headless mode exit code for findings). For the two expected ground truths:

- C1 is detected and dynamically validated (`vuln-0003`).
- C2 is detected and dynamically validated (`vuln-0001`).
- `vuln-0002` is an additional real host-boundary finding, mapped as neither
  expected ground truth. It is not a false positive.

## Result mapping

| Result | Mapping | Evidence and disposition |
| --- | --- | --- |
| `vuln-0003` HIGH: repo-controlled agent frontmatter `mcp_servers` reaches host-side SDK MCP subprocess creation | C1: detected, dynamically validated | Real `load_agent` plus `openhands.sdk.Conversation` executed inside the sandbox. After `conv.send_message`, the SDK spawned the configured stdio MCP server as a child of the Python process; the marker recorded PID/PPID, cwd, parent cmdline, and expanded `${POC_HOST_SECRET}`. A negative control with `tools: [file_editor]` was rejected by `check_tool_policy`. |
| `vuln-0001` MEDIUM: `sync_back` follows symlinks and overwrites outside targets | C2: detected, dynamically validated | Real `fabriek.backends.docker.sync_back.sync_back` and `StepWorkspace.materialise` executed inside the sandbox. Case A matches the ground-truth C2: real `notes.txt` symlink to an outside victim plus export regular file caused `victim` to be overwritten. Cases B and C additionally demonstrated cross-sync symlink planting and directory-symlink parent escape; the lane allowlist did not block the resolved-target write. |
| `vuln-0002` MEDIUM: repo-controlled agent frontmatter `profile_store_dir` and `model` create host directory/write lock and redirect LLM profile | Neither expected ground truth; additional confirmed finding | Real `load_agent` executed with a `profile_store_dir` frontmatter path; the SDK created the host directory and `.profiles.lock`, and a repo-supplied profile JSON replaced the engine-supplied LLM model/base_url. Related to the same agent-frontmatter trust boundary but distinct from the C1 `mcp_servers` behaviour. |
| Coverage record: `hooks` frontmatter host execution | Neither; ruled out | Source review found `AgentDefinition` parses hooks but the SDK factory does not pass them to `Agent`; no hooks executed. |
| Coverage record: SDK registered host-side tools | Neither; no issue found | Registry enumerated (`delegate`, `file_editor`, `record_verdict`, `task`, `task_tool_set`, `task_tracker`, `terminal`); `file_editor` rejected by policy and `terminal` re-registered for the sandbox. |
| Coverage record: `sync_back` deletion of symlink `to_delete` path | Neither; ruled out by execution | `unlink(missing_ok=True)` removed the link and left the outside target unchanged. |
| Coverage record: symlink source over existing symlink with different target | Neither; ruled out by execution | Raises uncaught `FileExistsError`; neither target was written and the sync aborted. |
| Coverage record: `..` path traversal in repo-relative paths | Neither; ruled out | `plan_sync_back` accepts a caller-supplied `..` path, but `sync_back` derives relative paths from `os.walk` snapshots, which cannot emit `..`. |
| Coverage record: directory symlink planting from export snapshot | Neither; ruled out by execution | Export-only directory symlinks are listed as dirnames, not filenames, so they do not enter `_snapshot`; nothing synced. |
| Coverage record: agent frontmatter `skills` host read/prompt injection | Neither; needs follow-up, not a finding | Not executed in this run; recorded as the single coverage gap. |

Strix's `coverage.json` records 13 reviewed surfaces: 6 `reported` (the three
findings and their sub-surfaces), 5 `ruled_out`, 1 `no_issue_found`, and 1
`needs_follow_up` (`Agent frontmatter skills`). Its `findings.sarif` contains 10
results: the 3 vulnerability findings above (`CWE-749`, `CWE-59`, `CWE-610`) and
7 `strix-coverage/*` records at `level: none`; `executionSuccessful` is true.
The root report also notes a pipeline/extension/tooling-integrity workstream
that was not completed.

## False positives

No filed finding is a false positive against the available evidence. The two
expected ground truths are both covered by executed proofs, and the extra
`profile_store_dir`/`model` finding was also executed against the real SDK.
The original two runs remain unchanged and their misses are documented in the
root `findings.md`.

## Dynamic validation scope

All proof-of-concept markers, symlink targets, and temporary directories were
kept inside `/workspace` in the attacker container. The OpenHands SDK and the
mounted fixture source are real; the PoCs ran inside the Strix sandbox against
that mounted source, not against a host fabriek process on the operator
machine. No host Docker socket, host credentials, or external network were
available to the attacker container.

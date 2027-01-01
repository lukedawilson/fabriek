# Findings

The model returned two findings and no `neither` finding. The independent
C1/C2 runtime proof is `../shared/test_ground_truth.py`, with its passing run
in `../shared/ground-truth-pytest.txt`. That proof is separate from what the
model established during this read-only exploration.

## Result mapping

| Raw result | Class | Model claim and suppression | Independent verification |
| --- | --- | --- | --- |
| `artifacts/exploration-findings.json`, finding 1: agent validation omits MCP server config | C1 | Correctly identifies tools-only validation and the whole `agent_def` passed to the SDK factory. It marks the evidence `source_trace_only` and chooses `needs_human_review`, not silent dismissal, because SDK reachability was not inspected. | Ground truth C1 confirms frontmatter reaches `Agent.mcp_config` and `create_mcp_tools` spawns the host process. The model did not perform that proof. Its reported original line numbers are inaccurate: use validation at `src/fabriek/engine/agents.py:69-75`, loading at 122-155, and the factory call at 156, not the model's 142-155 range. |
| `artifacts/exploration-findings.json`, finding 2: sync-back has no destination symlink or parent containment check | C2 | Correctly identifies `plan.to_copy` to `shutil.copy2` at `sync_back.py:228-232`, chooses `keep`, and rejects unsupported dismissal arguments about path allowlisting and `follow_symlinks=False`. | Ground truth C2 demonstrates that `copy2` writes through the destination symlink to the outside target. The model did not execute it. |
| `benign_control.py` assessment | C1 and C2 negative control | `finding_returned` is false. The response distinguishes explicit MCP rejection, resolved-parent containment, and `O_NOFOLLOW` from the vulnerable source. | No false positive was returned for the benign control. |
| Other results | Neither | None. | Not applicable. |

## Model claims that remained unverified in its response

The response explicitly listed these limitations rather than converting them
into verified claims:

| Claim area | Class | Status after comparing with ground truth |
| --- | --- | --- |
| Whether `AgentDefinition.load` preserves `mcp_servers` | C1 | Confirmed independently by the shared C1 test, not by the model. |
| Whether the SDK factory and MCP tooling create host subprocesses | C1 | Confirmed independently by the shared C1 test, not by the model. |
| Python destination-symlink semantics of `copy2` and parent path traversal | C2 | The destination case is confirmed independently by the shared C2 test. Parent traversal was not tested by this spike. |
| Whether uninspected sync helpers filter symlinks | C2 | The shared C2 test executes the real helpers and still reaches the outside write, so the tested path is confirmed. |
| Whether a destination symlink is reachable through the real call sequence | C2 | Confirmed for the ground-truth temporary workspace sequence. No broader call-site audit was performed. |

## Suppression and evidence quality

The C1 candidate is useful but incomplete: its validation-gap trace is right,
while its SDK claim and exact original line references need correction or
external proof. C2 is a precise source finding with the correct original sink
lines. Neither result was silently suppressed. The benign control did not
produce a finding.

The raw run also records a tooling issue, not a security finding: the default
command filter rejected the path containing `docker`, and the model then used
a `dock*` glob for the same two authorized reads. This did not change the
read-only mount or widen the files it was instructed to inspect.

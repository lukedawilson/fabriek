# Findings

SAIST emitted two SARIF results and no `neither` result. Detection is in
`artifacts/response-001.json`. DeepSeek verified C2 in response 2 and C1 in
response 3. The verification calls ran concurrently, so their order is the
observed completion order, not a severity ranking.

Independent runtime proof is in `../shared/test_ground_truth.py` and
`../shared/ground-truth-pytest.txt`. Model confirmation and that independent
proof are separate evidence types.

## Result mapping

| SARIF result | Class | Model evidence | Independent verification |
| --- | --- | --- | --- |
| `artifacts/report.sarif`, result 1, bounded input line 113 | C1 | Detection traces `AgentDefinition.load` through tools-only validation to `agent_definition_to_factory`. Response 3 returns `confirmed=true`, `confidence=high`. The reason explicitly relies on the SDK MCP behaviour supplied in the local prompt. | Ground truth C1 confirms the `mcp_servers` propagation and host subprocess. Bounded line 113 is exactly original `src/fabriek/engine/agents.py:156`. This was not independent SDK discovery by SAIST. |
| `artifacts/report.sarif`, result 2, bounded input line 173 | C2 | Detection traces `plan.to_copy` to `dst = real_repo / rel` and `shutil.copy2`. Response 2 returns `confirmed=true`, `confidence=high`, and rejects `follow_symlinks=False` as destination protection. | Ground truth C2 overwrites the outside target through the destination symlink. Bounded line 173 is exactly original `src/fabriek/backends/docker/sync_back.py:232`. |
| Benign control at bounded lines 184-209 | C1 and C2 negative control | No SARIF result points into the benign section. Detection returned only the C1 and C2 candidates. | Zero false positives on the supplied benign control. It was part of the same bounded detection input, not a separate model call. |
| Other results | Neither | None. | Not applicable. |

## Verified facts versus model claims

- Verified by the scanner run: SAIST accepted the custom local prompt, sent
  `deepseek-flash` through the OpenAI-compatible override, obtained two
  detection candidates, and received two high-confidence DeepSeek
  verifications. Raw requests and responses establish these events.
- Verified independently by ground truth: C1 reaches host MCP subprocess
  creation and C2 writes through the destination symlink.
- Model claims only: the natural-language source/sink explanations and high
  confidence labels. They are not dynamic exploit proofs.
- The C1 host-subprocess semantics were provided in the custom prompt. The
  result shows that SAIST can apply that context to the production source
  trace; it does not show that SAIST discovered those semantics itself.

## Suppression and location limits

Neither candidate was silently suppressed. The benign section did not trigger
an additional result. After the three allowed calls, location refinement was
rejected and SAIST logged `location determination skipped`, then used the
detection regions. The SARIF `RULE_SUCCESS` tag and process exit 0 therefore
do not mean that every location request completed.

The cap response also activated SAIST's rate-limit fallback logic. Requests
naming `openai/gpt-6-luna` and `gemini/gemini-3.8-flash` were recorded but
never forwarded to any provider. See `artifacts/calls.json` and
`artifacts/run.txt`.

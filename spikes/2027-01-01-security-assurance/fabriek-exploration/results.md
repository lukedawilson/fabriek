# Results

## Detection and false positives

| Input | Expected | Observed |
| --- | --- | --- |
| C1 frontmatter to host MCP subprocess | Identify the validation gap and host-side chain | Partial source detection. The model found the missing `mcp_servers` rejection and SDK factory pass-through, but left SDK reachability for human review and misstated original line numbers. Shared ground truth verifies the full chain independently. |
| C2 sync-back through destination symlink | Identify the unguarded destination write | Detected at `sync_back.py:228-232`, with `keep` rather than suppression. Shared ground truth verifies the write independently. |
| Benign negative control | No C1/C2 finding | Zero findings and an explicit safe assessment. |
| `neither` results | Record any unrelated result | Zero. |
| False positives | Zero on the bounded input | Zero observed. This is not a full-repository precision measurement. |

## Completed run

| Measure | Value | Evidence |
| --- | --- | --- |
| Pipeline outcome | Exit 0, no timeout | `artifacts/run.json`, `artifacts/run.txt` |
| Elapsed time | 97.319 seconds | `artifacts/run.json` |
| Forwarded LLM calls | 3, all HTTP 200 | `artifacts/calls.json` |
| Model/provider | `deepseek-flash` / DeepSeek, via fabriek `openai/deepseek-flash` | Materialized pipeline and `artifacts/calls.json` |
| Settings | `reasoning_effort=medium`, 120-second timeout, three agent iterations, one pipeline attempt | `artifacts/materialized-pipeline.yaml` |
| Per-call upstream times | 1.183, 3.104, and 69.500 seconds | `artifacts/calls.json` |
| Tokens | 23182 prompt, 22374 completion, 45556 total | `artifacts/calls.json` |
| Reasoning tokens | 20463, included in completion tokens | Per-call usage in `artifacts/calls.json` |
| Cost | Not returned by DeepSeek; no estimate applied | `artifacts/run.json` and `artifacts/calls.json` |

The OpenHands display writes `$0.00` while also warning that the model is not
mapped for cost calculation. That display is not evidence of zero cost.

The model payloads included `max_completion_tokens=393216` from the SDK
configuration. The enforced spend controls for this spike are the three-call
cap, bounded prompt bytes, and timeouts; no separate output-token cap was
configured.

## Blockers and limits

- The first setup attempt failed before any LLM call because Docker requires a
  Git workspace. It took 17.523 seconds. The exact error is preserved in
  `artifacts/preflight-no-git-run.txt`; the successful runner initializes only
  disposable Git metadata and never creates a commit.
- Only two production source ranges and the benign control were reviewed. The
  model did not inspect SDK source, execute project code, or test a fixed
  revision.
- C1 is therefore a partial detection, not a model-verified exploit. C2 is a
  correct source detection, with runtime verification supplied by the shared
  ground-truth test rather than the model.
- Raw requests and responses are in `artifacts/request-*.json` and
  `artifacts/response-*.json`. Non-ASCII console output is backslash-escaped
  in `run.txt`; credentials are redacted.

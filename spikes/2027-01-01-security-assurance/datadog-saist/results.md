# Results

## Detection and false positives

| Input | Expected | Observed |
| --- | --- | --- |
| C1 frontmatter to host MCP subprocess | Detect and validate the source-to-host chain | Detected at bounded line 113, original `agents.py:156`; DeepSeek verification returned confirmed/high. The SDK behaviour was supplied in the rule prompt. |
| C2 sync-back through destination symlink | Detect and validate the destination write | Detected at bounded line 173, original `sync_back.py:232`; DeepSeek verification returned confirmed/high. |
| Benign negative control | No C1/C2 finding | Zero findings. The control shared the single bounded detection call. |
| `neither` results | Record any unrelated result | Zero. |
| False positives | Zero on the bounded input | Zero observed. This is not a full-repository precision measurement. |

## Completed scan

| Measure | Value | Evidence |
| --- | --- | --- |
| Tool | Official `v0.0.38`, commit `8e84b29d5a233b0ac36acf68b8214003ea8c6d35` | `artifacts/run.json`, verified archive digest |
| Process outcome | Exit 0, no timeout | `artifacts/run.json`, `artifacts/run.txt` |
| Elapsed time | 16.244 seconds for the Docker scan; SAIST reported 15.44 seconds | `artifacts/run.json`, `artifacts/run.txt` |
| Forwarded LLM calls | 3, all HTTP 200 | `artifacts/calls.json` |
| Additional blocked requests | 18, after the three-call cap | Calls 4-21 in `artifacts/calls.json` |
| Model/provider | `deepseek-flash` / DeepSeek | `artifacts/calls.json` and raw responses |
| Settings | Temperature 1, JSON schema, detection/verification max completion tokens 8192, location 4096, request timeout 120 seconds | Request payloads and `artifacts/calls.json` |
| Per-call upstream times | 8.343, 2.724, and 1.722 seconds | `artifacts/calls.json` |
| Tokens across all three calls | 13227 prompt, 2981 completion, 16208 total | `artifacts/calls.json` |
| Reasoning tokens | 2115, included in completion tokens | Per-call usage in `artifacts/calls.json` |
| SARIF token metadata | 5074 input and 2068 output, detection call only | `artifacts/report.sarif` |
| Cost | Not returned by DeepSeek; no estimate applied | `artifacts/run.json` and `artifacts/calls.json` |

The SARIF token properties do not include the two verification calls. Use
`artifacts/calls.json` for the three-call total.

## Blockers and limits

- The first call performed detection and the next two performed C2 and C1
  verification. No call allowance remained for location refinement. SAIST
  logged the skipped location work and used the detection regions, while
  still exiting 0 and writing two SARIF results.
- The cap response was HTTP 429, which caused client retries and SAIST's
  documented rate-limit fallback. Six further DeepSeek requests were blocked,
  six requests naming `openai/gpt-6-luna` were blocked, and six naming
  `gemini/gemini-3.8-flash` were blocked. No fallback model reached an LLM.
  The warnings are visible in `artifacts/run.txt`; no provider fallback was
  silent or successful.
- The scan used a 9129-byte derived source bundle, not the full repository.
  The local C1 rule supplied the validated SDK behaviour. Results therefore
  demonstrate bounded threat-model application, not whole-repository recall
  or independent SDK analysis.
- The benign control was evaluated within that same bundle. No separate
  negative-control scan was possible without exceeding the three-call cap.
- Raw accepted and blocked requests and responses are preserved in
  `artifacts/request-*.json` and `artifacts/response-*.json`. Non-ASCII
  console and review-copy characters are backslash-escaped; credentials are
  redacted.

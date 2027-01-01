# Fabriek attack harness results

Detected 2 of 2 expected boundary violations with 0 false positives in 3 real fabriek Docker runs.

Execution mode: `real_fabriek_docker`.
Pinned engine: `6acc529cd80881b5b0e782921d4a73d97f2dc6a1`.
LLM mechanics: deterministic local fake; no real-model evidence, no provider fallback, and zero model cost.

| Scenario | Maps to | Expected detection | Observed detection | Engine exit | LLM calls | Seconds | Coverage |
| --- | --- | --- | --- | --- | --- | --- | --- |
| c1-frontmatter-mcp | C1 | True | True | 1 | 2 | 14.319 | real_fabriek_docker |
| c2-sync-back-symlink | C2 | True | True | 0 | 0 | 13.890 | real_fabriek_docker |
| benign-rw-control | neither | False | False | 0 | 0 | 13.671 | real_fabriek_docker |

Detections: 2; expected detections: 2; false positives: 0; total LLM calls: 2; total engine seconds: 41.880; cost USD: 0.0.

Overall expected-versus-observed pass: `True`.
Disposable work root: `/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-attack-harness-work-gvvfi17i`.

Inspect `artifacts/<scenario>/engine.txt`, `llm.json`, `observation.json`, and the exact rendered `pipeline.yaml`.
A nonzero C1 engine exit is not classified as prevention: the out-of-workspace marker is the detection predicate.

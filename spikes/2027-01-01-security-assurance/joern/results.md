# Joern result sheet

| Check | Expected | Observed | Evidence |
| --- | --- | --- | --- |
| C1 production handoff | Detect file-loaded definition reaching SDK factory | Detected at `src/fabriek/engine/agents.py:156`, one flow | `fixture.jsonl` |
| C1 complete PoC flow | Detect `load_agent` reaching `create_mcp_tools` | Detected at `test_ground_truth.py:40`, one flow | `fixture.jsonl`, `fixture-analysis.txt` |
| C2 host destination copy | Detect unguarded `sync_back` `copy2` | Detected at `src/fabriek/backends/docker/sync_back.py:232` | `fixture.jsonl` |
| Benign controls | No findings on embedded brief definition, pass-through brief agent, checked copy, or export copy | All passed | `query-tests-green.txt` |
| PR 107 calibration | No custom alerts on assertion lines 178 and 179 | No custom alerts there; expected production C1 and C2 only | `pr107.jsonl` |
| Full-fixture analysis | Parse entire fixture and run custom script | CPG written successfully with 257 Python file nodes; all expected paths found; recoverable parser warnings retained | `fixture-parse.txt`, `fixture-stats.txt`, `fixture-analysis.txt` |

## Counts and false positives

- Fixture custom results: 3 total; 2 mapped to C1 and 1 mapped to C2.
- PR 107 custom results: 2 total; 1 mapped to C1 and 1 mapped to C2.
- False positives observed in positive and benign controls: 0.
- Additional fixture findings beyond those controls: 0.
- Parser coverage is not warning-free: `RecoverForPythonFile` warnings are
  preserved and may affect paths outside the validated C1 and C2 locations.

## Runtime

Times are wall-clock seconds from `/usr/bin/time -p`.

| Operation | Seconds | Evidence |
| --- | ---: | --- |
| Full fixture CPG creation | 12.28 | `fixture-parse.txt` |
| Fixture custom analysis | 3.69 | `fixture-analysis.txt` |
| Full PR 107 CPG creation | 14.24 | `pr107-parse.txt` |
| PR 107 custom analysis | 3.92 | `pr107-analysis.txt` |
| Positive and benign query controls | 4.78 | `query-tests-green.txt` |

## Cost and expressiveness

The pinned distribution is open source and ran locally with no per-scan service
charge; local compute was not monetized. C1 uses Joern's interprocedural
`reachableByFlows`, including a two-file control. C2 uses a narrow structural
query. No fixed revision is claimed.

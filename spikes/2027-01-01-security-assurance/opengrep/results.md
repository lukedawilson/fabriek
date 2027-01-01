# Opengrep result sheet

| Check | Expected | Observed | Evidence |
| --- | --- | --- | --- |
| C1 production handoff | Detect file-loaded definition reaching SDK factory | Detected at `src/fabriek/engine/agents.py:156` | `fixture.json`, `fixture.sarif` |
| C1 complete PoC flow | Detect `load_agent` reaching `create_mcp_tools` | Detected at `test_ground_truth.py:40`, with source line 35 in the text trace | `fixture-findings.txt` |
| C2 host destination copy | Detect unguarded `sync_back` `copy2` | Detected at `src/fabriek/backends/docker/sync_back.py:232` | `fixture.json`, `fixture.sarif` |
| Full-repository interfile requirement | Scan the whole fixture, including tests and untracked PoC | All 257 Python files scanned; PoC and test tree present; Python interfile graph used | `fixture.json`, `fixture-scan.txt` |
| Benign controls | No findings on embedded brief definition, pass-through brief agent, checked copy, or export copy | All passed | `rule-tests-green.txt` |
| PR 107 calibration | No custom alerts on assertion lines 178 and 179 | No custom alerts there; expected production C1 and C2 only | `pr107.json`, `pr107.sarif` |

## Counts and false positives

- Fixture custom results: 3 total; 2 mapped to C1 and 1 mapped to C2.
- PR 107 custom results: 2 total; 1 mapped to C1 and 1 mapped to C2.
- False positives observed in positive and benign controls: 0.
- Additional fixture findings beyond those controls: 0.
- Two C1 depth-limit warnings remain. They are coverage warnings, not findings.
- `--max-target-bytes=0` includes `src/fabriek/viz/page.py`; no Python file is skipped.

## Runtime

Times are wall-clock seconds from `/usr/bin/time -p`.

| Operation | Seconds | Evidence |
| --- | ---: | --- |
| Full fixture interfile scan | 0.84 | `fixture-scan.txt` |
| Full PR 107 interfile scan | 0.98 | `pr107-scan.txt` |
| Scoped positive and benign controls | 0.15 | `rule-tests-green.txt` |

The first control run discovered the parent repository and took 222.47 seconds.
The test harness now sets `--project-root` to its three-file test project. This
change affects only the controls, not the recorded full-fixture or PR 107 scans.

## Cost and expressiveness

The pinned binary is open source and ran locally with no per-scan service
charge; local compute was not monetized. Both C1 rules use full-project taint
tracking. C2 uses a narrow structural rule because the relevant fact is the
unguarded host destination operation, not only value taint. No fixed revision is
claimed.

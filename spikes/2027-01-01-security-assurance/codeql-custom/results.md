# CodeQL result sheet

| Check | Expected | Observed | Evidence |
| --- | --- | --- | --- |
| C1 production handoff | Detect `AgentDefinition.load` reaching the SDK factory | Detected at `src/fabriek/engine/agents.py:156` | `fixture.sarif` |
| C1 complete PoC flow | Detect `load_agent` reaching `create_mcp_tools` | Detected at `test_ground_truth.py:40`, source at line 35 | `fixture.sarif` path result |
| C2 host destination copy | Detect unguarded `sync_back` `copy2` | Detected at `src/fabriek/backends/docker/sync_back.py:232` | `fixture.sarif` |
| Benign controls | No findings on embedded brief definition, pass-through brief agent, checked copy, or export copy | All passed | `query-tests-green.txt` |
| PR 107 custom calibration | No custom alerts on assertion lines 178 and 179 | No custom alerts there; only the expected C1 and C2 structural findings | `pr107-custom.sarif` |
| PR 107 stock calibration | Reproduce supplied stock false positives | Both `py/incomplete-url-substring-sanitization` alerts reproduced at lines 178 and 179 | `pr107-stock.sarif` |

## Counts and false positives

- Fixture custom results: 3 total; 2 mapped to C1 and 1 mapped to C2.
- PR 107 custom results: 2 total; 1 mapped to C1 and 1 mapped to C2.
- Custom false positives observed in the positive and benign controls: 0.
- Stock PR 107 results: 203, all mapped to neither C1 nor C2 for this spike.
- Confirmed stock calibration false positives: 2. The other stock results were
  not manually adjudicated and are not counted as false positives.

## Runtime

Times are wall-clock seconds from `/usr/bin/time -p` in the raw text files.

| Operation | Seconds | Evidence |
| --- | ---: | --- |
| Fixture database creation | 9.46 | `fixture-database.txt` |
| PR 107 database creation | 8.94 | `pr107-database.txt` |
| Fixture custom analysis, forced rerun | 8.26 | `fixture-analysis.txt` |
| PR 107 custom analysis, forced rerun | 8.12 | `pr107-custom.txt` |
| PR 107 stock analysis | 16.30 | `pr107-stock.txt` |
| Positive and benign query controls | 8.98 | `query-tests-green.txt` |

Database creation was initially run once and reused for the recorded analyses.
`run.sh` recreates both databases, so a complete reproduction takes the sum of
the applicable steps plus pack setup.

## Cost and coverage

The CodeQL CLI/engine is proprietary, with free use for public repositories
under its licence. The CodeQL queries and packs are MIT-licensed. The analysis
ran locally with no per-scan service charge; local compute was not monetized. The fixture database
contains the full Python checkout, including the ground-truth PoC and tests.
The stock suite reports 255 Python files and 5 GitHub Actions files for PR 107.
No fixed revision is claimed.

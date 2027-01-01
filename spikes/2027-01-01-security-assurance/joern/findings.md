# Joern findings

Fixture revision: `6acc529cd80881b5b0e782921d4a73d97f2dc6a1`.
PR 107 revision: `94b9a4fb9e9127e6b47dc6fedc1f2718caa5eaec`.

## Full fixture CPG analysis

Every result in `fixture.jsonl` and the marked section of `fixture-analysis.txt`
is listed here.

| Rule and location | Mapping | Evidence and limit |
| --- | --- | --- |
| `fabriek.c1.loaded-agent-to-mcp-tools`, `spikes/2027-01-01-security-assurance/shared/test_ground_truth.py:40` | C1 | `reachableByFlows` found one path from `load_agent` at line 35 to the first argument of `create_mcp_tools`. `flowCount` is 1. |
| `fabriek.c1.agent-definition-to-sdk-factory`, `src/fabriek/engine/agents.py:156` | C1 | `reachableByFlows` found one path from `AgentDefinition.load(path)` at line 147 through validation to the SDK factory argument. This stops at the SDK handoff, not its internal subprocess implementation. `flowCount` is 1. |
| `fabriek.c2.sync-back-copy-through-destination`, `src/fabriek/backends/docker/sync_back.py:232` | C2 | A `copy2` call in `sync_back` with `follow_symlinks=False` and no `is_symlink` call in that method. This is a structural result, so `flowCount` is 0. |

There are no other results. In particular, the fresh-export copy at
`src/fabriek/backends/docker/step_workspace.py:160` and embedded brief-agent
factory at `src/fabriek/engine/agents.py:174` are absent.

The parser completed and wrote the full CPG. `fixture-stats.txt` reports 257
Python file nodes and one ground-truth file node. `fixture-parse.txt` retains many
`RecoverForPythonFile` warnings for field structures, especially `Path(__file__)
expressions. The C1 and C2 paths of interest are present and their data-flow or
structural predicates succeeded, but these warnings mean other paths may be
incomplete. They are not silently discarded.

## PR 107 calibration

Every result in `pr107.jsonl` and the marked section of `pr107-analysis.txt` is
listed here.

| Rule and location | Mapping |
| --- | --- |
| `fabriek.c1.agent-definition-to-sdk-factory`, `src/fabriek/engine/agents.py:156` | C1 production handoff |
| `fabriek.c2.sync-back-copy-through-destination`, `src/fabriek/backends/docker/sync_back.py:232` | C2 |

No result points at `tests/test_setup_removal.py:178-179`. The loaded-agent rule
has no result because the new PoC is absent from this revision. PR 107 parsing
also completed with recoverable AST warnings, preserved in `pr107-parse.txt`.

## Positive and benign controls

`test_queries.py` creates a real CPG from four Python files and runs the actual
Scala analysis. The red run is in `query-tests-red.txt`; the passing run is in
`query-tests-green.txt`.

- A two-file provider and consumer produce the complete C1 flow and are detected.
- A pass-through brief-agent provider does not create a C1 result.
- `AgentDefinition.load` reaching the SDK factory is detected.
- An embedded `AgentDefinition(...)` is not detected by the file-backed rule.
- Vulnerable `sync_back` is detected.
- A checked `sync_back` control and ordinary copy into an export directory are
  not detected.

The C1 queries use Joern's interprocedural data-flow engine. They do not parse
Markdown frontmatter themselves or include SDK source code. C2 is deliberately
a method-scoped structural predicate, not a claim of complete path provenance.
The ground-truth PoC establishes the destination-side exploit behavior.

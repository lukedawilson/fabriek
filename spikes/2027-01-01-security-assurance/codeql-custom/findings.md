# CodeQL findings

Fixture revision: `6acc529cd80881b5b0e782921d4a73d97f2dc6a1`.
PR 107 revision: `94b9a4fb9e9127e6b47dc6fedc1f2718caa5eaec`.

## Custom fixture SARIF

Every result in `fixture.sarif` is listed here.

| Rule and location | Mapping | Evidence and limit |
| --- | --- | --- |
| `py/fabriek-c1-loaded-agent-to-mcp-tools`, `spikes/2027-01-01-security-assurance/shared/test_ground_truth.py:40` | C1 | Global taint flow from `load_agent` at line 35 through the modeled `agent.mcp_config` read to `create_mcp_tools`. The SARIF contains the path. |
| `py/fabriek-c1-agent-definition-to-sdk-factory`, `src/fabriek/engine/agents.py:156` | C1 | Flow from `AgentDefinition.load(path)` at line 147 to `agent_definition_to_factory(agent_def)`. This proves the production handoff into the SDK factory. It does not parse Markdown values or follow SDK internals to the subprocess call. |
| `py/fabriek-c2-sync-back-copy-through-destination`, `src/fabriek/backends/docker/sync_back.py:232` | C2 | `shutil.copy2(src, dst, follow_symlinks=False)` inside `sync_back`, with no `is_symlink` call in that function. The destination-side behavior is confirmed by the ground-truth PoC. |

There are no other custom fixture results. In particular, the query does not flag
`src/fabriek/backends/docker/step_workspace.py:160` or
`load_brief_agent` at `src/fabriek/engine/agents.py:174`.

## Custom PR 107 SARIF

Every result in `pr107-custom.sarif` is listed here.

| Rule and location | Mapping |
| --- | --- |
| `py/fabriek-c1-agent-definition-to-sdk-factory`, `src/fabriek/engine/agents.py:156` | C1 production handoff |
| `py/fabriek-c2-sync-back-copy-through-destination`, `src/fabriek/backends/docker/sync_back.py:232` | C2 |

The loaded-agent query has no PR 107 result because this revision does not contain
the new ground-truth PoC. No custom result points at
`tests/test_setup_removal.py:178-179`.

## Stock PR 107 calibration SARIF

`pr107-stock.sarif` contains 203 results from the pinned
`python-security-and-quality` suite. Every stock result is classified as neither
C1 nor C2 for this spike. That classification is about mapping, not a claim that
all 203 alerts are false positives.

| Stock rule | Result count | Mapping |
| --- | ---: | --- |
| `py/catch-base-exception` | 12 | Neither |
| `py/clear-text-storage-sensitive-data` | 1 | Neither |
| `py/cyclic-import` | 31 | Neither |
| `py/empty-except` | 36 | Neither |
| `py/illegal-raise` | 1 | Neither |
| `py/implicit-string-concatenation-in-list` | 9 | Neither |
| `py/import-and-import-from` | 9 | Neither |
| `py/incomplete-url-substring-sanitization` | 7 | Neither |
| `py/ineffectual-statement` | 24 | Neither |
| `py/multiple-definition` | 2 | Neither |
| `py/path-injection` | 1 | Neither |
| `py/polynomial-redos` | 1 | Neither |
| `py/repeated-import` | 3 | Neither |
| `py/should-use-with` | 11 | Neither |
| `py/side-effect-in-assert` | 3 | Neither |
| `py/unused-global-variable` | 3 | Neither |
| `py/unused-import` | 36 | Neither |
| `py/unused-local-variable` | 13 | Neither |

The two supplied calibration false positives are present as
`py/incomplete-url-substring-sanitization` at
`tests/test_setup_removal.py:178` and `:179`. Both assert that documentation
contains the literal strings `proxy.golang.org` and `sum.golang.org`; they are
not URL sanitization boundaries.

## Controls and expressiveness

`test_queries.py` builds a real CodeQL database from four small Python files and
runs the real queries. The red run is in `query-tests-red.txt`; the passing run
is in `query-tests-green.txt`.

- The two-file `load_agent` to `create_mcp_tools` control is detected.
- A pass-through brief-agent provider is not detected by that rule.
- `AgentDefinition.load` reaching the SDK factory is detected.
- An embedded `AgentDefinition(...)` used for the brief agent is not detected.
- The vulnerable `sync_back` copy is detected.
- A `sync_back` control with an `is_symlink` guard and a copy into an export
  directory are not detected.

The C1 queries recognize the direct call forms used by this repository, not every
possible import alias. The C2 query is deliberately a narrow structural query;
it does not claim to reconstruct all path provenance. The ground-truth test
establishes exploitability, while the static query locates the unguarded host
copy responsible for it.

# Opengrep findings

Fixture revision: `6acc529cd80881b5b0e782921d4a73d97f2dc6a1`.
PR 107 revision: `94b9a4fb9e9127e6b47dc6fedc1f2718caa5eaec`.

## Full fixture interfile scan

Every result in `fixture.json` and `fixture.sarif` is listed here.

| Rule and location | Mapping | Evidence and limit |
| --- | --- | --- |
| `fabriek.c1.loaded-agent-to-mcp-tools`, `spikes/2027-01-01-security-assurance/shared/test_ground_truth.py:40` | C1 | Interfile taint result with source `load_agent` at line 35 and sink `create_mcp_tools(agent.mcp_config)` at line 40. |
| `fabriek.c1.agent-definition-to-sdk-factory`, `src/fabriek/engine/agents.py:156` | C1 | Interfile taint result from `AgentDefinition.load(path)` at line 147 to `agent_definition_to_factory(agent_def)`. This locates the production SDK handoff; it does not parse Markdown values or follow the SDK's internal subprocess creation. |
| `fabriek.c2.sync-back-copy-through-destination`, `src/fabriek/backends/docker/sync_back.py:232` | C2 | `shutil.copy2(src, dst, follow_symlinks=False)` in `sync_back`, without an `is_symlink` guard. The ground-truth PoC establishes the destination-side overwrite. |

There are no other findings. The similar copy into a fresh export at
`src/fabriek/backends/docker/step_workspace.py:160` is not reported, nor is the
embedded brief-agent factory at `src/fabriek/engine/agents.py:174`.

The scan analyzed all 257 Python files, including the ground-truth PoC,
`tests/test_agents.py`, and `tests/test_sync_back.py`. The JSON field
`interfile_languages_used` is `['Python']`. This was a full-repository `scan`
with `--enable-interfile`, not a changed-files or baseline scan.
`--no-git-ignore` and `--x-ignore-semgrepignore-files` were required to include
the untracked PoC and the test tree in both ordinary scanning and the interfile
call graph.

Two warnings say the C1 interfile search stopped at depth 5 with calls beyond
it. The expected paths were still found, but longer paths may be missed. The
final invocation sets `--max-target-bytes=0`, so the 1.5 MB generated
`src/fabriek/viz/page.py` file is included and no Python file is skipped.

## PR 107 calibration

Every result in `pr107.json` and `pr107.sarif` is listed here.

| Rule and location | Mapping |
| --- | --- |
| `fabriek.c1.agent-definition-to-sdk-factory`, `src/fabriek/engine/agents.py:156` | C1 production handoff |
| `fabriek.c2.sync-back-copy-through-destination`, `src/fabriek/backends/docker/sync_back.py:232` | C2 |

The scan analyzed all 256 Python files, including `tests/test_setup_removal.py`.
No result points at lines 178 or 179. The loaded-agent rule has no result because
the new PoC is absent from this revision. One C1 depth-limit warning remains.

## Positive and benign controls

`test_rules.py` invokes the real binary with full-project interfile analysis.
The red run is in `rule-tests-red.txt`; the passing run is in
`rule-tests-green.txt`.

- A two-file provider and consumer express the complete C1 flow and are detected.
- A pass-through brief-agent provider does not create a false C1 result.
- `AgentDefinition.load` reaching the SDK factory is detected.
- An embedded `AgentDefinition(...)` is not detected by the file-backed rule.
- Vulnerable `sync_back` is detected.
- A checked `sync_back` control and an ordinary copy into an export directory
  are not detected.

The C1 rules recognize the direct call forms used by the repository, not every
import alias. C2 is intentionally contextual pattern matching, not a claim of
complete path provenance. Its precision depends on the `sync_back` function
boundary and the syntactic guard check documented in `rules/host_boundary.yml`.

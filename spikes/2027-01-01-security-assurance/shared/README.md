# Shared ground-truth fixture

The positive fixture is a disposable clone at revision
`6acc529cd80881b5b0e782921d4a73d97f2dc6a1`.

Run from that clone with the fabriek virtualenv used for this spike:

```sh
PYTHONPATH="$PWD/src" /Users/luke/dev/work/dev-tooling/fabriek/.venv/bin/python -m pytest spikes/2027-01-01-security-assurance/shared/test_ground_truth.py -q
```

Expected result on the vulnerable fixture: two passed tests. The tests assert
the vulnerable behaviour, so rejection of the MCP configuration or containment
of the destination symlink makes the corresponding test fail.

- C1 loads an agent through `fabriek.engine.agents.load_agent`, passes its MCP
  configuration to `create_mcp_tools`, and checks a temporary host marker.
- C2 calls the real `sync_back` implementation with temporary export and
  workspace directories and checks the outside symlink target.

Raw output: `ground-truth-pytest.txt` (2 passed in 2.47 seconds).

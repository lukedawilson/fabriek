# CodeQL custom-query spike

## Reproduce

Prerequisites: macOS with the pinned CLI and packs installed as below, Python 3,
`git`, and the two scratch checkouts at the paths in `run.sh`. Override `CODEQL`,
`FIXTURE`, `PR107`, `WORK`, or `PYTHON` with environment variables if needed.

Run everything with one command:

```sh
bash run.sh
```

The script checks both source revisions, runs positive and benign controls,
creates full Python databases, performs forced custom analyses, and runs the
stock PR 107 calibration. Tool caches, databases, and checkouts stay outside the
repository. `--rerun` is intentional: without it, an earlier analysis reused
stale results after the C1 query changed.

## Pinned official installation

The captured installation used CLI 2.27.7, query pack 1.7.3, and Python library
pack 5.0.3. The following commands reproduce the CLI installation on this host.
Set `SCRATCH` to a directory outside the repository before running them.

```sh
SCRATCH=/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-phase5-tools
mkdir -p "$SCRATCH/codeql"
curl -fL --retry 3 \
  -o "$SCRATCH/codeql/codeql-osx64.zip" \
  https://github.com/github/codeql-cli-binaries/releases/download/v2.27.7/codeql-osx64.zip
curl -fL --retry 3 \
  -o "$SCRATCH/codeql/codeql-osx64.zip.checksum.txt" \
  https://github.com/github/codeql-cli-binaries/releases/download/v2.27.7/codeql-osx64.zip.checksum.txt
cd "$SCRATCH/codeql"
shasum -a 256 -c codeql-osx64.zip.checksum.txt
unzip -q codeql-osx64.zip
./codeql/codeql version
./codeql/codeql pack download codeql/python-queries@1.7.3
./codeql/codeql pack download codeql/python-all@5.0.3 codeql/suite-helpers@1.0.38
```

The official archive checksum and pack versions are in `release.txt`.
`codeql-pack.lock.yml` pins transitive query dependencies. `run.sh` contains the
exact database and analysis commands used for the final artifacts.

## What to inspect

- `results.md`: expected versus observed detections, false positives, runtimes,
  and cost.
- `findings.md`: every custom and stock result mapped to C1, C2, or neither,
  plus query limitations.
- `LoadedAgentToMcpTools.ql`: global C1 taint flow and the explicit
  `mcp_config` attribute step.
- `AgentDefinitionToFactory.ql`: production C1 frontmatter-to-SDK handoff.
- `SyncBackDestinationSymlink.ql`: narrow C2 host-copy query.
- `fixture.sarif` and `fixture-analysis.txt`: final full-fixture output.
- `pr107-custom.sarif`, `pr107-stock.sarif`, and their text files: calibration.
- `query-tests-red.txt` and `query-tests-green.txt`: test-driven query check.
- `test/src/` and `test_queries.py`: real positive and benign controls.

The C1 production query stops at the SDK factory because SDK implementation
code is outside this repository database. The loaded-agent query demonstrates
the complete boundary against the actual PoC. Neither limitation is hidden in
the result sheet.

# Joern custom-analysis spike

## Reproduce

Prerequisites: macOS arm64, Java, Python 3, `git`, GNU coreutils providing
`greadlink`, the pinned Joern distribution, and the two scratch checkouts at the
paths in `run.sh`. Override `TOOL_ROOT`, `JOERN_HOME`, `COREUTILS_BIN`, `FIXTURE`,
`PR107`, `WORK`, or `PYTHON` with environment variables if needed.

Run controls, full CPG creation, custom analysis, and PR 107 calibration with one
command:

```sh
bash run.sh
```

The script checks source revisions and keeps CPGs and Joern working copies in
scratch space. Joern creates a `workspace/` directory under its current working
directory, so analysis commands deliberately run from `WORK`, not the repository.

## Pinned official installation

The captured installation used Joern 4.0.722 and coreutils 9.13. Set `SCRATCH`
outside the repository. These commands reproduce the Joern archive installation:

```sh
SCRATCH=/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-phase5-tools
mkdir -p "$SCRATCH/joern"
curl -fL --retry 3 \
  -o "$SCRATCH/joern/joern-cli-macos-arm64.zip" \
  https://github.com/joernio/joern/releases/download/v4.0.722/joern-cli-macos-arm64.zip
curl -fL --retry 3 \
  -o "$SCRATCH/joern/joern-cli-macos-arm64.zip.sha512" \
  https://github.com/joernio/joern/releases/download/v4.0.722/joern-cli-macos-arm64.zip.sha512
cd "$SCRATCH/joern"
mkdir -p target
ln -sf ../joern-cli-macos-arm64.zip target/joern-cli-macos-arm64.zip
shasum -a 512 -c joern-cli-macos-arm64.zip.sha512
unzip -q joern-cli-macos-arm64.zip
```

The checksum file names `target/joern-cli-macos-arm64.zip`, hence the `target`
symlink. The captured coreutils installation used the official Homebrew bottle:

```sh
brew fetch --force-bottle coreutils
cache=$(brew --cache coreutils)
mkdir -p "$SCRATCH/coreutils"
tar -xzf "$cache" -C "$SCRATCH/coreutils"
PATH="$SCRATCH/coreutils/coreutils/9.13/bin:$PATH" \
  "$SCRATCH/joern/joern-cli/joern" --version
```

`release.txt` records the archive checksum and observed Java and coreutils
versions. `run.sh` contains the exact final parse and analysis commands.

## What to inspect

- `results.md`: expected versus observed detections, false positives, runtimes,
  and cost.
- `findings.md`: every result mapped to C1, C2, or neither, plus parser and SDK
  coverage limits.
- `host_boundary.sc`: custom `reachableByFlows` C1 queries and structural C2
  query, emitting JSON Lines between explicit markers.
- `fixture.jsonl` and `fixture-analysis.txt`: custom findings and raw analysis.
- `fixture-parse.txt`: full parser output, elapsed time, and recoverable AST
  warnings.
- `fixture-stats.txt`: 257 Python file nodes and direct ground-truth file count.
- `pr107.jsonl`, `pr107-analysis.txt`, and `pr107-parse.txt`: calibration.
- `query-tests-red.txt` and `query-tests-green.txt`: test-driven query check.
- `test/src/` and `test_queries.py`: real cross-file positive controls and
  benign negative controls.

No stock Joern rules are presented as custom detections. All reported results
come from `host_boundary.sc` against the actual fixture paths.

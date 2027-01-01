# Opengrep custom-rule spike

## Reproduce

Prerequisites: macOS arm64, Python 3, `git`, the pinned binary installed as
below, and the two scratch checkouts at the paths in `run.sh`. Override
`OPENGREP`, `FIXTURE`, or `PR107` with environment variables if needed.

Run controls, the full-repository interfile fixture scan, and PR 107 calibration
with one command:

```sh
bash run.sh
```

The script checks both source revisions and writes JSON, SARIF, and text output.
It never uses changed-files or baseline mode. Tool installation and checkouts
stay outside the repository.

## Pinned official installation

The captured installation used Opengrep 2.3.0. Set `SCRATCH` outside the
repository and run:

```sh
SCRATCH=/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-phase5-tools
mkdir -p "$SCRATCH/opengrep"
curl -fL --retry 3 \
  -o "$SCRATCH/opengrep/opengrep" \
  https://github.com/opengrep/opengrep/releases/download/v2.3.0/opengrep_osx_arm64
chmod +x "$SCRATCH/opengrep/opengrep"
"$SCRATCH/opengrep/opengrep" --version
shasum -a 256 "$SCRATCH/opengrep/opengrep"
```

The release URL, asset name, publication time, and observed SHA-256 are in
`version.txt`. `run.sh` contains the exact final scan commands.

## What to inspect

- `results.md`: expected versus observed detections, false positives, runtimes,
  and cost.
- `findings.md`: every result mapped to C1, C2, or neither, with coverage notes.
- `rules/host_boundary.yml`: two interfile C1 taint rules and the contextual C2
  rule.
- `fixture.json` and `fixture.sarif`: complete machine-readable fixture output.
- `fixture-findings.txt` and `fixture-scan.txt`: source-to-sink text traces,
  console warnings, and elapsed time. JSON `paths.scanned` gives file coverage.
- `pr107.json`, `pr107.sarif`, and corresponding text files: calibration output.
- `rule-tests-red.txt` and `rule-tests-green.txt`: test-driven rule check.
- `test/` and `test_rules.py`: real cross-file positive controls and benign
  negative controls.

The `--x-ignore-semgrepignore-files` option is explicitly experimental in the
pinned binary. It is used here to prove full-target coverage, including the
untracked ground-truth PoC. The raw scan output preserves that warning and two
interfile depth-limit warnings. `--max-target-bytes=0` includes the generated
1.5 MB `src/fabriek/viz/page.py`, so all Python files are analyzed.

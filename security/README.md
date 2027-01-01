# Security assurance tools

Advisory security checks beyond the fixed CI baseline.

## CodeQL host-boundary queries

`codeql/` contains the custom CodeQL Python query pack for host-boundary
flows. `.github/codeql/codeql-config.yml` adds the pack to the existing
CodeQL job alongside `security-extended`, so results appear with the other
CodeQL alerts without replacing baseline coverage.

Run the query regression test with the CodeQL CLI installed:

```sh
CODEQL=/path/to/codeql python security/codeql/test_queries.py -v
```

## datadog-saist scan

`datadog_saist/run_scan.py` runs the pinned official datadog-saist v0.0.38
binary against a bounded read-only bundle of the two host-boundary source
files. The host-side proxy sends requests only to `https://api.deepseek.com`
with model `deepseek-flash`, enforces a three-call cap, and keeps the API key
out of the container. The scan runs on pull requests, pushes to `main`, the
weekly schedule, and manual dispatch in `.github/workflows/security-llm.yml`.
Findings are uploaded as SARIF and artifacts; scan execution errors fail the
check, while reported findings do not fail the job.

The workflow requires a `DEEPSEEK_API_KEY` repository secret. To run it
locally:

```sh
OPENAI_API_KEY=... python3 security/datadog_saist/run_scan.py \
  --repo-root . \
  --artifacts-dir /tmp/datadog-saist-artifacts
```

The command prints the run record and writes SARIF, call usage, bounded input,
and command/manifest evidence to the artifact directory. Provider billing is
reported as unavailable; only token usage and the hard call cap are recorded.

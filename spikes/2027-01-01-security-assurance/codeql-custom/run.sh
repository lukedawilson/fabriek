#!/usr/bin/env bash
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
cd "$HERE"

CODEQL=${CODEQL:-/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-phase5-tools/codeql/codeql/codeql}
FIXTURE=${FIXTURE:-/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-security-fixture}
PR107=${PR107:-/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-phase5-work/pr107}
WORK=${WORK:-/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-phase5-work}
PYTHON=${PYTHON:-python3}

for required in "$CODEQL" "$FIXTURE" "$PR107"; do
  if [[ ! -e "$required" ]]; then
    echo "Required path is missing: $required" >&2
    exit 2
  fi
done

fixture_revision=$(git -C "$FIXTURE" rev-parse HEAD)
if [[ "$fixture_revision" != "6acc529cd80881b5b0e782921d4a73d97f2dc6a1" ]]; then
  echo "Unexpected fixture revision: $fixture_revision" >&2
  exit 2
fi
pr107_revision=$(git -C "$PR107" rev-parse HEAD)
if [[ "$pr107_revision" != "94b9a4fb9e9127e6b47dc6fedc1f2718caa5eaec" ]]; then
  echo "Unexpected PR 107 revision: $pr107_revision" >&2
  exit 2
fi
mkdir -p "$WORK"

"$CODEQL" version > cli-version.txt
"$CODEQL" pack install > pack-install.txt 2>&1
"$CODEQL" pack download codeql/python-queries@1.7.3 >> pack-install.txt 2>&1
"$PYTHON" -m unittest -v test_queries.py > query-tests-green.txt 2>&1

/usr/bin/time -p "$CODEQL" database create "$WORK/codeql-fixture-db" \
  --language=python --source-root="$FIXTURE" --overwrite \
  > fixture-database.txt 2>&1
/usr/bin/time -p "$CODEQL" database create "$WORK/codeql-pr107-db" \
  --language=python --source-root="$PR107" --overwrite \
  > pr107-database.txt 2>&1

/usr/bin/time -p "$CODEQL" database analyze "$WORK/codeql-fixture-db" \
  host-boundary.qls --rerun --format=sarif-latest --output=fixture.sarif \
  --threads=2 > fixture-analysis.txt 2>&1
/usr/bin/time -p "$CODEQL" database analyze "$WORK/codeql-pr107-db" \
  host-boundary.qls --rerun --format=sarif-latest --output=pr107-custom.sarif \
  --threads=2 > pr107-custom.txt 2>&1
/usr/bin/time -p "$CODEQL" database analyze "$WORK/codeql-pr107-db" \
  'codeql/python-queries@1.7.3:codeql-suites/python-security-and-quality.qls' \
  --rerun --format=sarif-latest --output=pr107-stock.sarif \
  --threads=2 > pr107-stock.txt 2>&1

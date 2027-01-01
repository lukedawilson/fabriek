#!/usr/bin/env bash
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
cd "$HERE"

OPENGREP=${OPENGREP:-/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-phase5-tools/opengrep/opengrep}
FIXTURE=${FIXTURE:-/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-security-fixture}
PR107=${PR107:-/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-phase5-work/pr107}

for required in "$OPENGREP" "$FIXTURE" "$PR107"; do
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

"$OPENGREP" --version > cli-version.txt
python3 -m unittest -v test_rules.py > rule-tests-green.txt 2>&1

run_scan() {
  local target=$1
  local prefix=$2
  /usr/bin/time -p "$OPENGREP" scan \
    --quiet \
    --no-git-ignore \
    --x-ignore-semgrepignore-files \
    --max-target-bytes=0 \
    --enable-interfile \
    --interfile-depth=5 \
    --interfile-timeout=300 \
    --no-rewrite-rule-ids \
    --json-output="$prefix.json" \
    --sarif-output="$prefix.sarif" \
    --text-output="$prefix-findings.txt" \
    --config rules/host_boundary.yml \
    "$target" > "$prefix-scan.txt" 2>&1
}

run_scan "$FIXTURE" fixture
run_scan "$PR107" pr107

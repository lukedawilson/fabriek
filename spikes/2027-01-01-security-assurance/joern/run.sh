#!/usr/bin/env bash
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
TOOL_ROOT=${TOOL_ROOT:-/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-phase5-tools}
JOERN_HOME=${JOERN_HOME:-$TOOL_ROOT/joern/joern-cli}
COREUTILS_BIN=${COREUTILS_BIN:-$TOOL_ROOT/coreutils/coreutils/9.13/bin}
FIXTURE=${FIXTURE:-/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-security-fixture}
PR107=${PR107:-/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-phase5-work/pr107}
WORK=${WORK:-/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-phase5-work}
PYTHON=${PYTHON:-python3}
export PATH="$COREUTILS_BIN:$PATH"

for required in "$JOERN_HOME/joern" "$JOERN_HOME/joern-parse" "$COREUTILS_BIN/greadlink" "$FIXTURE" "$PR107"; do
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

"$JOERN_HOME/joern" --version > cli-version.txt 2> version-warnings.txt
"$PYTHON" -m unittest -v test_queries.py > query-tests-green.txt 2>&1

parse_source() {
  local source=$1
  local prefix=$2
  rm -f "$WORK/joern-$prefix.cpg"
  /usr/bin/time -p "$JOERN_HOME/joern-parse" "$source" \
    --language PYTHONSRC --output "$WORK/joern-$prefix.cpg" \
    > "$HERE/$prefix-parse.txt" 2>&1
}

analyze_cpg() {
  local prefix=$1
  (
    cd "$WORK"
    /usr/bin/time -p "$JOERN_HOME/joern" "$WORK/joern-$prefix.cpg" \
      --script "$HERE/host_boundary.sc" --nocolors \
      > "$HERE/$prefix-analysis.txt" 2>&1
  )
  "$PYTHON" - "$HERE/$prefix-analysis.txt" "$HERE/$prefix.jsonl" <<'PY'
from pathlib import Path
import sys

lines = Path(sys.argv[1]).read_text(encoding="utf-8").splitlines()
start = lines.index("JOERN_RESULTS_BEGIN") + 1
end = lines.index("JOERN_RESULTS_END")
Path(sys.argv[2]).write_text("\n".join(lines[start:end]) + "\n", encoding="utf-8")
PY
}

parse_source "$FIXTURE" fixture
analyze_cpg fixture
parse_source "$PR107" pr107
analyze_cpg pr107

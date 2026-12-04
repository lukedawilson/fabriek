#!/usr/bin/env bash
#
# qa-e2e.sh - real fanout demo.
#
# Two modes:
#
# Cross-repo (default) builds two sibling git repositories under a temporary
# workspace, each with a tiny mechanical pipeline (no LLM), commits them,
# writes a fanout manifest, and runs the real `fabriek fanout` parent against
# both. Each repo's child creates its own worktree and live graph page; the
# parent serves a live fanout landing page plus flat history and stats for the
# whole fanout.
#
# In-repo (--in-repo) builds one git repository with the same mechanical
# pipeline and two committed plan docs, then runs the bare in-repo fanout
# (`python -m fabriek --plan ... --plan ...`) so one parent serves the live
# fanout landing page over two planned entries from the same repo.
#
# Both modes use command steps only, so they need Docker but no API key.
# Ctrl+c stops the parent; the temporary workspace is removed unless --keep
# is passed. Use --dry-run to build the workspace and print the plan without
# starting Docker or any run.
#
# Usage:
#   ./qa-e2e.sh [--in-repo] [--port N] [--keep] [--dry-run] [--workdir PATH]
#
# Environment:
#   PYTHON   Python interpreter with fabriek dependencies
#            (default: ./.venv/bin/python, then ./.venv-sandbox/bin/python,
#             then python3)
#   QA_E2E_WORKDIR  temporary workspace path (same as --workdir)
#   QA_E2E_SECONDS  total demo duration per child run in seconds (default: 180)

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT=8321
DEMO_SECONDS="${QA_E2E_SECONDS:-180}"
DRY_RUN=0
KEEP=0
IN_REPO=0
WORK_OVERRIDE=""

usage() {
  sed -n '2,32p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --port)
      [[ $# -ge 2 ]] || { echo "--port needs a value" >&2; exit 2; }
      PORT="$2"
      shift 2
      ;;
    --in-repo)
      IN_REPO=1
      shift
      ;;
    --keep)
      KEEP=1
      shift
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --workdir)
      [[ $# -ge 2 ]] || { echo "--workdir needs a value" >&2; exit 2; }
      WORK_OVERRIDE="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if ! [[ "$DEMO_SECONDS" =~ ^[1-9][0-9]*$ ]] || [[ "$DEMO_SECONDS" -lt 2 ]]; then
  echo "QA_E2E_SECONDS must be an integer of at least 2." >&2
  exit 2
fi
STEP_SECONDS=$((DEMO_SECONDS / 2))

if [[ -n "$WORK_OVERRIDE" ]]; then
  WORK="$WORK_OVERRIDE"
elif [[ -n "${QA_E2E_WORKDIR:-}" ]]; then
  WORK="$QA_E2E_WORKDIR"
else
  WORK="$(mktemp -d "${TMPDIR:-/tmp}/fabriek-qa-e2e.XXXXXX")"
fi

# Resolve to an absolute path before any directory change: a relative
# --workdir or QA_E2E_WORKDIR would otherwise double against the later cd.
mkdir -p "$WORK"
WORK="$(cd "$WORK" && pwd)"

case "$WORK" in
  ""|"/")
    echo "Refusing to use an unsafe workspace path: $WORK" >&2
    exit 2
    ;;
esac

if [[ -e "$WORK" && -n "$(ls -A "$WORK" 2>/dev/null || true)" ]]; then
  echo "Workspace is not empty: $WORK" >&2
  echo "Choose an empty path with --workdir or unset QA_E2E_WORKDIR." >&2
  exit 2
fi

cleanup() {
  local status=$?
  if [[ "$KEEP" -eq 1 || "$DRY_RUN" -eq 1 ]]; then
    echo
    echo "Workspace kept: $WORK"
  else
    rm -rf "$WORK"
  fi
  exit "$status"
}
trap cleanup EXIT

if [[ -n "${PYTHON:-}" ]]; then
  :
elif [[ -x "$ROOT/.venv/bin/python" ]]; then
  PYTHON="$ROOT/.venv/bin/python"
elif [[ -x "$ROOT/.venv-sandbox/bin/python" ]]; then
  PYTHON="$ROOT/.venv-sandbox/bin/python"
else
  PYTHON="python3"
fi

# A path-valued override (./.venv/bin/python) has to be absolute before the
# later cd "$WORK", or the fanout invocation cannot find it. Bare command
# names (python3) resolve through PATH at every use, so leave them alone.
if [[ "$PYTHON" == */* && "$PYTHON" != /* ]]; then
  if ! PYTHON_DIR="$(cd "$(dirname "$PYTHON")" 2>/dev/null && pwd)"; then
    echo "PYTHON directory does not exist: $(dirname "$PYTHON")" >&2
    exit 2
  fi
  PYTHON="$PYTHON_DIR/$(basename "$PYTHON")"
fi

export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
# The demo has no agent steps, but PipelineConfig still requires an LLM
# block. build_llm resolves its configured key eagerly, so provide a dummy
# value. No request is ever made.
export QA_E2E_UNUSED="${QA_E2E_UNUSED:-demo-no-llm-key}"
export OPENHANDS_SUPPRESS_BANNER="${OPENHANDS_SUPPRESS_BANNER:-1}"
# This script is a top-level driver. A child token or runs list inherited from
# the caller would make the bare in-repo invocation run in place instead of
# orchestrating its two entries, so clear the parent-child protocol variables.
unset FABRIEK_FANOUT_TOKEN FABRIEK_FANOUT_PARENT_TOKEN FABRIEK_FANOUT_RUNS

if ! "$PYTHON" -c "import fabriek" >/dev/null 2>&1; then
  echo "Cannot import fabriek with $PYTHON." >&2
  echo "Set PYTHON to a Python that has this checkout's dependencies." >&2
  exit 2
fi

if [[ "$DRY_RUN" -eq 0 ]]; then
  if ! command -v docker >/dev/null 2>&1; then
    echo "Docker is required for the real run; use --dry-run to skip it." >&2
    exit 2
  fi
  if ! docker info >/dev/null 2>&1; then
    echo "The Docker daemon is not available; use --dry-run to skip it." >&2
    exit 2
  fi
fi

write_repo() {
  local name="$1"
  local repo="$2"
  local description="$3"
  shift 3
  mkdir -p "$repo/fabriek" "$repo/planning-docs" "$repo/agents"

  cat > "$repo/README.md" <<EOF
# $name

Tiny repository used by qa-e2e.sh to exercise $description.
EOF

  cat > "$repo/fabriek/pipeline.yaml" <<YAML
name: qa-e2e-$name
max_attempts: 1
deps_policy: open
llm:
  model: unused-by-mechanical-demo
  api_key_env: QA_E2E_UNUSED
agents_dir: agents
steps:
  - name: write
    command: >-
      python -c "import pathlib, time; pathlib.Path('artifact.txt').write_text('$name'); time.sleep($STEP_SECONDS)"
    mounts: [{path: ".", mode: rw}]
    on_pass: verify
  - name: verify
    command: >-
      python -c "import pathlib, time; time.sleep($STEP_SECONDS); assert pathlib.Path('artifact.txt').read_text() == '$name'"
    mounts: [{path: ".", mode: ro}]
    on_pass: success
YAML

  local plan
  for plan in "$@"; do
    cat > "$repo/$plan" <<EOF
# Demo plan for $name

Status: IN PROGRESS

This plan exists so the $description has a real document source.
EOF
  done

  (
    cd "$repo"
    git init -q
    git add -A
    git -c user.name="qa-e2e" \
        -c user.email="qa-e2e@example.invalid" \
        commit -q -m "Initial QA demo repository"
  )
}

if [[ "$IN_REPO" -eq 1 ]]; then
  write_repo in-repo "$WORK/repo" "in-repo fanout" \
    planning-docs/demo.md planning-docs/demo-two.md

  echo "QA_E2E workspace: $WORK"
  echo "In-repo fanout: $WORK/repo"
  echo "Duration: about ${DEMO_SECONDS}s per entry (${STEP_SECONDS}s per step)"

  cd "$WORK/repo"
  fanout_args=(--plan planning-docs/demo.md --plan planning-docs/demo-two.md
               --viz-port "$PORT")
else
  mkdir -p "$WORK/repos"
  write_repo alpha "$WORK/repos/alpha" "cross-repo fanout" \
    planning-docs/demo.md
  write_repo beta "$WORK/repos/beta" "cross-repo fanout" \
    planning-docs/demo.md

  cat > "$WORK/fanout.yaml" <<'YAML'
repos:
  alpha:
    path: repos/alpha
    runs:
      - plan: planning-docs/demo.md
  beta:
    path: repos/beta
    runs:
      - plan: planning-docs/demo.md
YAML

  echo "QA_E2E workspace: $WORK"
  echo "Repos: $WORK/repos/alpha, $WORK/repos/beta"
  echo "Manifest: $WORK/fanout.yaml"
  echo "Duration: about ${DEMO_SECONDS}s per repo (${STEP_SECONDS}s per step)"

  cd "$WORK"
  fanout_args=(fanout "$WORK/fanout.yaml" --viz-port "$PORT")
fi

if [[ "$DRY_RUN" -eq 1 ]]; then
  fanout_args+=(--dry-run)
fi

"$PYTHON" -m fabriek "${fanout_args[@]}"

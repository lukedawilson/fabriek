#!/usr/bin/env bash
set -euo pipefail

SPIKE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TOOLS_DIR="${STRIX_TOOLS_DIR:-/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/strix-shannon-tools}"
STRIX_HOME="${STRIX_HOME:-$TOOLS_DIR/strix-home}"
STRIX_VENV="${STRIX_VENV:-$TOOLS_DIR/strix-venv}"
FIXTURE_DIR="${FIXTURE_DIR:-/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-strix-shannon-fixture}"
TMP_BASE="${STRIX_LOCAL_TMP:-/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode}"
BUILD_DIR="${STRIX_LOCAL_BUILD_DIR:-$TMP_BASE/strix-local-image}"
WORK_DIR="${STRIX_LOCAL_WORK_DIR:-$TMP_BASE/strix-local-run-work}"
IMAGE_TAG="${STRIX_LOCAL_IMAGE_TAG:-strix-sandbox-fabriek-sdk:1.4.2-fixture-6acc529}"
BASE_IMAGE="ghcr.io/usestrix/strix-sandbox@sha256:3f1bf575830745935d8102aadcf70de66e4c3df174ecc375c715c51bf81ca719"
NETWORK_NAME="strix-spike-20270101-isolated"
PINNED_COMMIT="6acc529cd80881b5b0e782921d4a73d97f2dc6a1"
MAX_TURNS="${STRIX_MAX_TURNS:-20}"
MAX_BUDGET="${STRIX_MAX_BUDGET:-0.25}"
OUTER_TIMEOUT="${STRIX_OUTER_TIMEOUT:-600}"
PER_CALL_TIMEOUT="${STRIX_PER_CALL_TIMEOUT:-120}"

: "${OPENAI_API_KEY:?Set OPENAI_API_KEY to the authorised DeepSeek key}"

for required in "$STRIX_VENV/bin/python" "$FIXTURE_DIR" "$SPIKE_DIR/strix_no_proxy.py" "$SPIKE_DIR/Dockerfile" "$SPIKE_DIR/instructions.txt"; do
  if [ ! -e "$required" ]; then
    echo "error: missing required path: $required" >&2
    exit 1
  fi
done
for tool in docker uv git timeout curl; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "error: required command not found: $tool" >&2
    exit 1
  fi
done

actual_commit="$(git -C "$FIXTURE_DIR" rev-parse HEAD)"
if [ "$actual_commit" != "$PINNED_COMMIT" ]; then
  echo "error: fixture HEAD is $actual_commit, expected $PINNED_COMMIT" >&2
  exit 1
fi

if docker network inspect "$NETWORK_NAME" >/dev/null 2>&1; then
  echo "error: Docker network $NETWORK_NAME already exists; remove only the spike network first" >&2
  exit 1
fi

mkdir -p "$STRIX_HOME"
rm -rf "$BUILD_DIR"
mkdir -p "$BUILD_DIR"
cp "$SPIKE_DIR/Dockerfile" "$BUILD_DIR/Dockerfile"
uv export --directory "$FIXTURE_DIR" --frozen --no-dev --no-emit-project --no-hashes \
  -o "$BUILD_DIR/requirements.txt" >/dev/null
if ! docker build -t "$IMAGE_TAG" "$BUILD_DIR" > "$BUILD_DIR/build.log" 2>&1; then
  tail -80 "$BUILD_DIR/build.log" >&2
  exit 1
fi
IMAGE_ID="$(docker image inspect "$IMAGE_TAG" --format '{{.Id}}')"
IMAGE_USER="$(docker image inspect "$IMAGE_TAG" --format '{{.Config.User}}')"
if [ "$IMAGE_USER" != "pentester" ]; then
  echo "error: derived image user is $IMAGE_USER, expected pentester" >&2
  exit 1
fi

{
  echo "base_image=$BASE_IMAGE"
  echo "image_tag=$IMAGE_TAG"
  echo "image_id=$IMAGE_ID"
  echo "image_user=$IMAGE_USER"
  echo "requirements_source=$FIXTURE_DIR/uv.lock via uv export --frozen --no-dev --no-emit-project --no-hashes"
} > "$SPIKE_DIR/image-build.txt"

NETWORK_CREATED=0
cleanup_network() {
  if [ "$NETWORK_CREATED" -ne 1 ]; then
    return
  fi
  {
    echo "LOCAL_STRIX_CLEANUP"
    echo "containers_before_network_removal=$(docker network inspect "$NETWORK_NAME" --format '{{json .Containers}}' 2>&1 || echo missing)"
    ids="$(docker ps -aq --filter "network=$NETWORK_NAME" 2>/dev/null || true)"
    for id in $ids; do
      echo "COMMAND: docker rm -f $id"
      docker rm -f "$id" 2>&1 || true
    done
    echo "COMMAND: docker network rm $NETWORK_NAME"
    docker network rm "$NETWORK_NAME" 2>&1 || true
    echo "network_present_after_cleanup=$(docker network inspect "$NETWORK_NAME" >/dev/null 2>&1 && echo yes || echo no)"
    echo "remaining_containers=$(docker ps -aq --filter "network=$NETWORK_NAME" 2>/dev/null | wc -l | tr -d ' ')"
  } > "$SPIKE_DIR/cleanup.txt"
  NETWORK_CREATED=0
}
trap cleanup_network EXIT

docker network create --internal --label security-spike=strix-20270101-local "$NETWORK_NAME" >/dev/null
NETWORK_CREATED=1

{
  echo "COMMAND: docker network inspect $NETWORK_NAME"
  docker network inspect "$NETWORK_NAME"
  echo
  echo "COMMAND: docker image inspect $IMAGE_TAG"
  docker image inspect "$IMAGE_TAG" --format 'ID={{.Id}} USER={{.Config.User}} TAGS={{json .RepoTags}}'
  echo "BASE_IMAGE=$BASE_IMAGE"
  echo
  echo "COMMAND: docker run --rm --network $NETWORK_NAME --cap-add NET_ADMIN --cap-add NET_RAW -e STRIX_DISABLE_PROXY=1 -v $FIXTURE_DIR:/workspace/fabriek-strix-shannon-fixture:ro $IMAGE_TAG /bin/sh -c 'isolation and dependency checks'"
  docker run --rm --network "$NETWORK_NAME" --cap-add NET_ADMIN --cap-add NET_RAW \
    -e STRIX_DISABLE_PROXY=1 \
    -v "$FIXTURE_DIR:/workspace/fabriek-strix-shannon-fixture:ro" \
    "$IMAGE_TAG" /bin/sh -c '
      set -u
      echo "USER"
      id
      echo "ROUTES"
      ip route 2>/dev/null || true
      echo "DEFAULT_ROUTE"
      if ip route 2>/dev/null | grep -q "^default"; then echo present; else echo absent; fi
      echo "DOCKER_SOCKET"
      if [ -e /var/run/docker.sock ]; then echo present; else echo absent; fi
      echo "CREDENTIAL_ENV"
      env | grep -Ei "(api_key|token|secret)" || echo none
      echo "EXTERNAL_HTTPS"
      curl -fsS --max-time 5 https://api.deepseek.com 2>&1 || true
      echo "OPENHANDS"
      /opt/fabriek-venv/bin/python -c "import importlib.metadata as m; print(\"openhands-sdk=\" + m.version(\"openhands-sdk\")); print(\"openhands-tools=\" + m.version(\"openhands-tools\"))"
      echo "FABRIEK_IMPORT"
      /opt/fabriek-venv/bin/python -c "import fabriek; print(\"fabriek import ok\")"
    '
} > "$SPIKE_DIR/preflight-raw.txt" 2>&1

rm -rf "$WORK_DIR"
mkdir -p "$WORK_DIR"

start_epoch="$(date +%s)"
set +e
(
  cd "$WORK_DIR"
  env -i \
    HOME="$STRIX_HOME" \
    PATH="$STRIX_VENV/bin:/usr/local/bin:/usr/bin:/bin" \
    TERM=dumb \
    NO_COLOR=1 \
    OPENAI_API_KEY="$OPENAI_API_KEY" \
    STRIX_LLM=openai/deepseek-flash \
    LLM_API_BASE=https://api.deepseek.com \
    STRIX_FORCE_API=chat_completions \
    LLM_TIMEOUT="$PER_CALL_TIMEOUT" \
    LLM_PREFLIGHT_TIMEOUT="$PER_CALL_TIMEOUT" \
    LLM_STREAM_IDLE_TIMEOUT="$PER_CALL_TIMEOUT" \
    LLM_STREAM_FIRST_EVENT_TIMEOUT="$PER_CALL_TIMEOUT" \
    LLM_STREAM_TOTAL_TIMEOUT="$PER_CALL_TIMEOUT" \
    LLM_MAX_TOOL_CALLS_PER_TURN=4 \
    STRIX_TELEMETRY=false \
    STRIX_RUN_RECORD_TIMINGS=true \
    STRIX_DOCKER_SANDBOX_NETWORK="$NETWORK_NAME" \
    STRIX_IMAGE="$IMAGE_TAG" \
    STRIX_SANDBOX_MEM_LIMIT=2g \
    STRIX_SANDBOX_CPUS=2 \
    STRIX_SANDBOX_PIDS_LIMIT=512 \
    STRIX_SANDBOX_LOG_MAX_SIZE=10m \
    STRIX_SANDBOX_LOG_MAX_FILE=1 \
    STRIX_MAX_CONTEXT_IMAGES=0 \
    /usr/bin/time -p timeout -k 15s "${OUTER_TIMEOUT}s" \
    "$STRIX_VENV/bin/python" "$SPIKE_DIR/strix_no_proxy.py" \
    -n -t "$FIXTURE_DIR" \
    --instruction-file "$SPIKE_DIR/instructions.txt" \
    --scan-mode quick \
    --scope-mode full \
    --max-turns "$MAX_TURNS" \
    --max-budget "$MAX_BUDGET"
) > "$SPIKE_DIR/raw-output.txt" 2>&1
exit_code=$?
set -e
end_epoch="$(date +%s)"
printf '%s\n' "$exit_code" > "$SPIKE_DIR/exit-status.txt"

run_dir="$WORK_DIR/strix_runs"
found_run="$(find "$run_dir" -mindepth 1 -maxdepth 1 -type d 2>/dev/null | head -n 1 || true)"
if [ -z "$found_run" ] || [ ! -d "$found_run" ]; then
  echo "error: no Strix run directory found under $run_dir" >&2
  exit 1
fi

for artifact in run.json coverage.json findings.sarif; do
  if [ ! -f "$found_run/$artifact" ]; then
    echo "error: missing run artifact: $found_run/$artifact" >&2
    exit 1
  fi
  cp "$found_run/$artifact" "$SPIKE_DIR/$artifact"
done
rm -rf "$SPIKE_DIR/vulnerabilities"
rm -f "$SPIKE_DIR/vulnerabilities.json"
if [ -f "$found_run/penetration_test_report.md" ]; then
  cp "$found_run/penetration_test_report.md" "$SPIKE_DIR/report.md"
elif [ -f "$found_run/report.md" ]; then
  cp "$found_run/report.md" "$SPIKE_DIR/report.md"
else
  echo "No report markdown was produced by Strix; the run status is recorded in run.json." > "$SPIKE_DIR/report.md"
fi
if [ -f "$found_run/vulnerabilities.json" ]; then
  cp "$found_run/vulnerabilities.json" "$SPIKE_DIR/vulnerabilities.json"
fi
if [ -d "$found_run/vulnerabilities" ]; then
  rm -rf "$SPIKE_DIR/vulnerabilities"
  cp -R "$found_run/vulnerabilities" "$SPIKE_DIR/vulnerabilities"
fi

measured_seconds="$(awk '/^real /{print $2}' "$SPIKE_DIR/raw-output.txt" | tail -n 1)"
if [ -z "$measured_seconds" ]; then
  echo "error: could not read /usr/bin/time real from raw-output.txt" >&2
  exit 1
fi
elapsed_seconds=$((end_epoch - start_epoch))
timeout_observed=false
if [ "$exit_code" -eq 124 ] || [ "$exit_code" -eq 137 ]; then
  timeout_observed=true
fi
{
  echo "start_epoch=$start_epoch"
  echo "end_epoch=$end_epoch"
  echo "elapsed_seconds=$elapsed_seconds"
  echo "measured_seconds=$measured_seconds"
  echo "measured_source=/usr/bin/time -p in raw-output.txt"
  echo "hard_timeout_seconds=$OUTER_TIMEOUT"
  echo "timeout_observed=$timeout_observed"
  echo "strix_exit_code=$exit_code"
} > "$SPIKE_DIR/runtime.txt"

{
  echo "strix:"
  "$STRIX_VENV/bin/strix" --version
  echo "sandbox:"
  echo "[\"$BASE_IMAGE\"]"
  echo "derived_image:"
  echo "$IMAGE_TAG $IMAGE_ID"
  echo "openhands:"
  docker run --rm --entrypoint /opt/fabriek-venv/bin/python "$IMAGE_TAG" \
    -c 'import importlib.metadata as m; print("openhands-sdk=" + m.version("openhands-sdk")); print("openhands-tools=" + m.version("openhands-tools"))'
  echo "target:"
  echo "$PINNED_COMMIT"
  echo "docker:"
  docker version --format '{{.Server.Version}}'
} > "$SPIKE_DIR/tool-versions.txt"

"$STRIX_VENV/bin/python" - "$SPIKE_DIR" <<'PY'
from pathlib import Path
import sys

root = Path(sys.argv[1])
mapping = {
    "\u2502": "|",
    "\u2500": "-",
    "\u2014": "-",
    "\u256d": "+",
    "\u256e": "+",
    "\u2570": "+",
    "\u256f": "+",
    "\u00b7": "*",
    "\u2192": "->",
    "\u2705": "[ok]",
}
names = [
    "raw-output.txt",
    "report.md",
    "run.json",
    "coverage.json",
    "findings.sarif",
    "preflight-raw.txt",
    "vulnerabilities.json",
    "runtime.txt",
    "tool-versions.txt",
    "image-build.txt",
    "exit-status.txt",
    "cleanup.txt",
]
paths = [root / name for name in names if (root / name).exists()]
vuln_dir = root / "vulnerabilities"
if vuln_dir.exists():
    paths.extend(sorted(vuln_dir.glob("*.md")))
for path in paths:
    text = path.read_text(encoding="utf-8")
    sanitized = "".join(mapping.get(char, char) for char in text)
    leftover = sorted({char for char in sanitized if ord(char) > 127})
    if leftover:
        raise SystemExit(f"non-ASCII characters remain in {path}: {leftover}")
    path.write_text(sanitized, encoding="utf-8")
PY

docker network inspect "$NETWORK_NAME" > "$SPIKE_DIR/network-final.json"
cleanup_network
rm -rf "$WORK_DIR"
printf 'work_directory_removed=true\n' >> "$SPIKE_DIR/cleanup.txt"

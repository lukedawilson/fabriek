#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NODE_BIN_DIR="/Users/luke/.nvm/versions/node/v24.2.0/bin"
TOOLS_DIR="/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/strix-shannon-tools"
TOOLS_HOME="${TOOLS_HOME:-$TOOLS_DIR/shannon-home}"
NPM_CACHE="${NPM_CACHE:-$TOOLS_DIR/npm-cache}"
FIXTURE_REPO="${FIXTURE_REPO:-/private/var/folders/9_/y5nzr0ts3f75mxtnw3vpgy880000gn/T/opencode/fabriek-strix-shannon-fixture}"
EXPECTED_FIXTURE_REVISION="6acc529cd80881b5b0e782921d4a73d97f2dc6a1"
WORKSPACE="${WORKSPACE:-shannon-local-20270101}"
TARGET_URL="http://shannon-target/"
OUTER_TIMEOUT="${OUTER_TIMEOUT:-600}"
ARTIFACT_DIR="${ARTIFACT_DIR:-$SCRIPT_DIR}"

fail() {
	echo "ERROR: $*" >&2
	exit 1
}

: "${OPENAI_API_KEY:?Set OPENAI_API_KEY to the authorised DeepSeek key}"

if [[ ! "$OUTER_TIMEOUT" =~ ^[0-9]+$ ]] || [ "$OUTER_TIMEOUT" -lt 1 ]; then
	fail "OUTER_TIMEOUT must be a positive integer number of seconds"
fi

docker info >/dev/null 2>&1 || fail "Docker is not available"
[ -d "$FIXTURE_REPO" ] || fail "Fixture repository not found: $FIXTURE_REPO"
ACTUAL_REVISION="$(git -C "$FIXTURE_REPO" rev-parse HEAD)"
[ "$ACTUAL_REVISION" = "$EXPECTED_FIXTURE_REVISION" ] || fail "Fixture revision is $ACTUAL_REVISION, expected $EXPECTED_FIXTURE_REVISION"

for name in shannon-temporal deepseek-proxy shannon-target; do
	docker container inspect "$name" >/dev/null 2>&1 && fail "Container $name already exists; clean it up first"
done
docker network inspect shannon-net >/dev/null 2>&1 && fail "Network shannon-net already exists; clean it up first"

WORKSPACE_PATH="$TOOLS_HOME/.shannon/workspaces/$WORKSPACE"
[ ! -e "$WORKSPACE_PATH" ] || fail "Workspace $WORKSPACE_PATH already exists; choose a fresh WORKSPACE"

for image in keygraph/shannon:3.7.1 caddy:2.10.2-alpine temporalio/temporal:1.10.1; do
	if ! docker image inspect "$image" >/dev/null 2>&1; then
		echo "Pulling missing pinned image $image" >&2
		docker pull "$image" >/dev/null
	fi
done

mkdir -p "$ARTIFACT_DIR"
: > "$ARTIFACT_DIR/preflight-raw.txt"

CLEANED=0
cleanup_resources() {
	if [ "$CLEANED" -eq 1 ]; then
		return
	fi
	CLEANED=1
	set +e
	local removed=()
	local worker_ids
	worker_ids="$(docker ps -aq --filter "label=shannon.workspace=$WORKSPACE" 2>/dev/null)"
	if [ -n "$worker_ids" ]; then
		while IFS= read -r id; do
			[ -z "$id" ] && continue
			docker rm -f "$id" >/dev/null 2>&1
			removed+=("removed_worker=$id")
		done <<< "$worker_ids"
	fi
	for name in deepseek-proxy shannon-target; do
		if docker container inspect "$name" >/dev/null 2>&1; then
			docker rm -f "$name" >/dev/null 2>&1
			removed+=("removed_container=$name")
		fi
	done
	if docker container inspect shannon-temporal >/dev/null 2>&1; then
		docker compose -f "$SCRIPT_DIR/compose.yaml" down -v >/dev/null 2>&1
		removed+=("removed_temporal=shannon-temporal")
	else
		docker compose -f "$SCRIPT_DIR/compose.yaml" down -v >/dev/null 2>&1
	fi
	if docker network inspect shannon-net >/dev/null 2>&1; then
		docker network rm shannon-net >/dev/null 2>&1
		removed+=("removed_network=shannon-net")
	fi
	local remaining
	remaining="$(docker ps -aq --filter "label=shannon.workspace=$WORKSPACE" 2>/dev/null)"
	{
		echo "SHANNON_CLEANUP"
		for line in "${removed[@]}"; do
			echo "$line"
		done
		if [ -n "$remaining" ]; then
			echo "remaining_spike_containers=$remaining"
		else
			echo "remaining_spike_containers=none"
		fi
	} > "$ARTIFACT_DIR/cleanup.txt"
	set -e
}

log_preflight() {
	printf '%s\n' "$*" >> "$ARTIFACT_DIR/preflight-raw.txt"
}

trap cleanup_resources EXIT

log_preflight "COMMAND: docker network create --internal --label security-spike=shannon-20270101 shannon-net"
NETWORK_ID="$(docker network create --internal --label security-spike=shannon-20270101 shannon-net)"
log_preflight "$NETWORK_ID"

log_preflight "COMMAND: docker compose -f $SCRIPT_DIR/compose.yaml up -d --wait"
docker compose -f "$SCRIPT_DIR/compose.yaml" up -d --wait >> "$ARTIFACT_DIR/preflight-raw.txt" 2>&1

log_preflight "COMMAND: docker run deepseek-proxy"
PROXY_ID="$(docker run -d --name deepseek-proxy --network shannon-net --cap-drop ALL --cap-add NET_BIND_SERVICE --security-opt no-new-privileges --read-only --tmpfs /tmp --tmpfs /data --tmpfs /config -e OPENAI_API_KEY -v "$SCRIPT_DIR/Caddyfile:/etc/caddy/Caddyfile:ro" caddy:2.10.2-alpine)"
log_preflight "$PROXY_ID"
log_preflight "COMMAND: docker network connect bridge deepseek-proxy"
docker network connect bridge deepseek-proxy

log_preflight "COMMAND: docker run shannon-target"
TARGET_ID="$(docker run -d --name shannon-target --network shannon-net --cap-drop ALL --cap-add NET_BIND_SERVICE --security-opt no-new-privileges --read-only --tmpfs /tmp --tmpfs /data --tmpfs /config -v "$SCRIPT_DIR/target.Caddyfile:/etc/caddy/Caddyfile:ro" caddy:2.10.2-alpine)"
log_preflight "$TARGET_ID"

TARGET_READY=0
for _ in $(seq 1 30); do
	if docker run --rm --network shannon-net --entrypoint wget caddy:2.10.2-alpine -q -O /dev/null http://shannon-target/ >/dev/null 2>&1; then
		TARGET_READY=1
		break
	fi
	sleep 1
done
[ "$TARGET_READY" -eq 1 ] || fail "Minimal reachability target did not become reachable on shannon-net"
TARGET_PROBE="$(docker run --rm --network shannon-net --entrypoint wget caddy:2.10.2-alpine -S -O /dev/null http://shannon-target/ 2>&1 || true)"
log_preflight "COMMAND: target reachability probe from shannon-net"
log_preflight "$TARGET_PROBE"

START_EPOCH="$(date +%s)"
set +e
env -i \
	HOME="$TOOLS_HOME" \
	PATH="$NODE_BIN_DIR:/usr/local/bin:/usr/bin:/bin" \
	TERM=dumb \
	NO_COLOR=1 \
	npm_config_cache="$NPM_CACHE" \
	SHANNON_AI_MODEL=deepseek:deepseek-flash \
	SHANNON_AI_API_KEY=disposable-placeholder \
	SHANNON_AI_BASE_URL=http://deepseek-proxy:8080/v1 \
	SHANNON_MAX_CONCURRENCY=1 \
	SHANNON_AGENT_TIMEOUT_HOURS=1 \
	SHANNON_FORWARD_HOSTS=false \
	/usr/bin/time -p timeout -k 10s "30s" \
	npx --yes @keygraph/shannon@3.7.1 start \
		-u "$TARGET_URL" \
		-r "$FIXTURE_REPO" \
		-c "$SCRIPT_DIR/config.yaml" \
		--models-config "$SCRIPT_DIR/models.json" \
		-w "$WORKSPACE" \
		--keep-container \
		-f > "$ARTIFACT_DIR/raw-output.txt" 2>&1
CLI_STATUS=$?
set -e
printf '%s\n' "$CLI_STATUS" > "$ARTIFACT_DIR/cli-start-exit-code.txt"

WORKER_ID="$(docker ps -aq --filter "label=shannon.workspace=$WORKSPACE" | head -n 1)"
SCAN_STATUS="not-started"
if [ -n "$WORKER_ID" ]; then
	DEADLINE=$((START_EPOCH + OUTER_TIMEOUT))
	SCAN_STATUS="timeout"
	while :; do
		SESSION_STATUS=""
		if [ -f "$WORKSPACE_PATH/.shannon/session.json" ]; then
			SESSION_STATUS="$(/usr/bin/jq -r '.session.status // empty' "$WORKSPACE_PATH/.shannon/session.json" 2>/dev/null || true)"
		fi
		case "$SESSION_STATUS" in
			completed|partial|failed|cancelled)
				SCAN_STATUS="$SESSION_STATUS"
				for _ in $(seq 1 30); do
					WORKER_STATE="$(docker inspect "$WORKER_ID" --format '{{.State.Status}}' 2>/dev/null || echo missing)"
					if [ "$WORKER_STATE" = "exited" ] || [ "$WORKER_STATE" = "missing" ]; then
						break
					fi
					sleep 1
				done
				break
				;;
		esac
		WORKER_STATE="$(docker inspect "$WORKER_ID" --format '{{.State.Status}}' 2>/dev/null || echo missing)"
		if [ "$WORKER_STATE" = "exited" ] || [ "$WORKER_STATE" = "missing" ]; then
			SESSION_STATUS=""
			if [ -f "$WORKSPACE_PATH/.shannon/session.json" ]; then
				SESSION_STATUS="$(/usr/bin/jq -r '.session.status // empty' "$WORKSPACE_PATH/.shannon/session.json" 2>/dev/null || true)"
			fi
			if [ -n "$SESSION_STATUS" ]; then
				SCAN_STATUS="$SESSION_STATUS"
			else
				SCAN_STATUS="worker-exited-without-status"
			fi
			break
		fi
		if [ "$(date +%s)" -ge "$DEADLINE" ]; then
			SCAN_STATUS="timeout"
			break
		fi
		sleep 3
	done
	case "$SCAN_STATUS" in
		completed|partial)
			RUN_EXIT_CODE=0
			;;
		timeout)
			RUN_EXIT_CODE=124
			;;
		*)
			RUN_EXIT_CODE=1
			;;
	esac
else
	RUN_EXIT_CODE=1
	SCAN_STATUS="no-worker-container"
fi
END_EPOCH="$(date +%s)"
ELAPSED_SECONDS=$((END_EPOCH - START_EPOCH))

printf '%s\n' "$RUN_EXIT_CODE" > "$ARTIFACT_DIR/exit-status.txt"
printf '%s\n' "$SCAN_STATUS" > "$ARTIFACT_DIR/scan-status.txt"
{
	echo "start_epoch=$START_EPOCH"
	echo "end_epoch=$END_EPOCH"
	echo "elapsed_seconds=$ELAPSED_SECONDS"
} > "$ARTIFACT_DIR/runtime.txt"
if [ -n "$WORKER_ID" ]; then
	docker logs "$WORKER_ID" > "$ARTIFACT_DIR/worker-output.txt" 2>&1 || true
	WORKER_STATE="$(docker inspect "$WORKER_ID" --format '{{.State.Status}}' 2>/dev/null || echo unknown)"
	if [ "$WORKER_STATE" = "exited" ]; then
		docker inspect "$WORKER_ID" --format '{{.State.ExitCode}}' > "$ARTIFACT_DIR/worker-exit-code.txt" 2>/dev/null || true
	else
		echo "not-exited:$WORKER_STATE" > "$ARTIFACT_DIR/worker-exit-code.txt"
	fi
	docker inspect "$WORKER_ID" --format '{{json .Config.Env}}' |
		/usr/bin/jq '[.[] | select(test("^(TEMPORAL_ADDRESS|SHANNON_AI_MODEL|SHANNON_AI_BASE_URL|SHANNON_AI_API_KEY|SHANNON_MAX_CONCURRENCY|SHANNON_AGENT_TIMEOUT_HOURS|PATH|SSL_CERT_FILE|PLAYWRIGHT_BROWSERS_PATH|NODE_ENV|SHANNON_DOCKER|PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD|PLAYWRIGHT_MCP_EXECUTABLE_PATH|NO_UPDATE_NOTIFIER|HOME)="))]' > "$ARTIFACT_DIR/worker-environment.json"
	docker inspect "$WORKER_ID" --format '{{json .Mounts}}' | /usr/bin/jq . > "$ARTIFACT_DIR/worker-mounts.json"
	docker inspect "$WORKER_ID" --format '{{json .NetworkSettings.Networks}}' | /usr/bin/jq . > "$ARTIFACT_DIR/worker-network.json"
else
	echo "No worker container found for workspace $WORKSPACE" > "$ARTIFACT_DIR/worker-output.txt"
fi

if [ -f "$WORKSPACE_PATH/.shannon/session.json" ]; then
	cp "$WORKSPACE_PATH/.shannon/session.json" "$ARTIFACT_DIR/session.json"
fi
if [ -f "$WORKSPACE_PATH/.shannon/workflow.log" ]; then
	cp "$WORKSPACE_PATH/.shannon/workflow.log" "$ARTIFACT_DIR/workflow.txt"
fi
if [ -f "$WORKSPACE_PATH/Security-Assessment-Report.md" ]; then
	cp "$WORKSPACE_PATH/Security-Assessment-Report.md" "$ARTIFACT_DIR/Security-Assessment-Report.md"
fi
if [ -f "$WORKSPACE_PATH/.shannon/deliverables/report.json" ]; then
	cp "$WORKSPACE_PATH/.shannon/deliverables/report.json" "$ARTIFACT_DIR/report.json"
fi
if [ -f "$WORKSPACE_PATH/.shannon/deliverables/report.sarif" ]; then
	cp "$WORKSPACE_PATH/.shannon/deliverables/report.sarif" "$ARTIFACT_DIR/report.sarif"
fi

docker network inspect shannon-net | /usr/bin/jq '.[0]' > "$ARTIFACT_DIR/network-final.json"
docker inspect deepseek-proxy --format '{{json .NetworkSettings.Networks}}' | /usr/bin/jq . > "$ARTIFACT_DIR/proxy-network.json"
docker inspect deepseek-proxy --format '{{json .HostConfig}}' | /usr/bin/jq '{CapDrop, CapAdd, SecurityOpt, ReadonlyRootfs}' > "$ARTIFACT_DIR/proxy-hardening.json"
docker inspect shannon-target --format '{{json .HostConfig}}' | /usr/bin/jq '{CapDrop, CapAdd, SecurityOpt, ReadonlyRootfs}' > "$ARTIFACT_DIR/target-hardening.json"

cleanup_resources
exit "$RUN_EXIT_CODE"

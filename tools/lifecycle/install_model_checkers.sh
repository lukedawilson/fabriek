#!/usr/bin/env bash
# Install the external model checkers used by tools/lifecycle.
#
# TLC is required by the TLC adapter test. Apalache is optional; the adapter
# raises MissingToolError when it is absent. Nothing is silently skipped.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TOOLS="$ROOT/.tools"
mkdir -p "$TOOLS"

TLC_URL="https://github.com/tlaplus/tlaplus/releases/download/v1.7.4/tla2tools.jar"
TLC_JAR="$TOOLS/tla2tools.jar"
echo "downloading TLC to $TLC_JAR"
curl --fail --location --max-time 300 "$TLC_URL" --output "$TLC_JAR"
if ! java -version >/dev/null 2>&1; then
    echo "TLC needs a Java runtime; java was not found on PATH" >&2
    exit 1
fi

if [[ "${1:-}" == "--with-apalache" ]]; then
    APALACHE_VERSION="0.63.0"
    APALACHE_ARCHIVE="$TOOLS/apalache-${APALACHE_VERSION}.tgz"
    APALACHE_URL="https://github.com/apalache-mc/apalache/releases/download/v${APALACHE_VERSION}/apalache-${APALACHE_VERSION}.tgz"
    echo "downloading Apalache to $APALACHE_ARCHIVE"
    curl --fail --location --max-time 300 "$APALACHE_URL" --output "$APALACHE_ARCHIVE"
    tar -xzf "$APALACHE_ARCHIVE" -C "$TOOLS"
    echo "Apalache unpacked under $TOOLS"
fi

echo "model-checker tools installed under $TOOLS"

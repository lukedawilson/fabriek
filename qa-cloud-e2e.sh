#!/usr/bin/env bash
#
# qa-cloud-e2e.sh - L2 cloud end-to-end driver.
#
# Applies the control plane to AKS, creates disposable private repos, submits
# one real LLM agent run per repo, and verifies the pushed artifact.
#
# This is separate from qa-e2e.sh: that script is the local Docker mechanical
# demo. This driver requires an AKS cluster, an ACR image, GitHub access, and a
# real OPENAI_API_KEY. Use --dry-run to prepare and inspect both repos without
# touching the cloud.
#
# Usage:
#   ./qa-cloud-e2e.sh --dry-run
#   ./qa-cloud-e2e.sh
#   ./qa-cloud-e2e.sh --engine-image <acr>/fabriek-engine@sha256:...
#
# Environment:
#   OPENAI_API_KEY                 real key, written to the tenant Secret
#   GITHUB_PERSONAL_ACCESS_TOKEN   private repo clone/push token
#   PYTHON                         interpreter with fabriek dependencies
#
# See `./qa-cloud-e2e.sh --help` for cluster, ACR, storage, and timeout options.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ -n "${PYTHON:-}" ]]; then
  :
elif [[ -x "$ROOT/.venv/bin/python" ]]; then
  PYTHON="$ROOT/.venv/bin/python"
elif [[ -x "$ROOT/.venv-sandbox/bin/python" ]]; then
  PYTHON="$ROOT/.venv-sandbox/bin/python"
else
  PYTHON="python3"
fi

export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
exec "$PYTHON" "$ROOT/qa_cloud_e2e.py" "$@"

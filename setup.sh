#!/usr/bin/env bash
# End-to-end idempotent bootstrap for the eBPF-Powered Agentic Network Steering environment.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

"${SCRIPT_DIR}/scripts/preflight.sh"
"${SCRIPT_DIR}/scripts/create-cluster.sh"
"${SCRIPT_DIR}/scripts/install-cilium.sh"
"${SCRIPT_DIR}/scripts/install-gateway.sh"
"${SCRIPT_DIR}/scripts/deploy-swarm.sh"

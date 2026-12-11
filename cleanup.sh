#!/usr/bin/env bash
# Idempotently tear down the agentic-steering kind cluster.
set -euo pipefail

# shellcheck source=scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/scripts/lib.sh"

if kind get clusters 2>/dev/null | grep -qx "${CLUSTER_NAME}"; then
  log "Deleting kind cluster '${CLUSTER_NAME}'..."
  kind delete cluster --name "${CLUSTER_NAME}"
  log "Cluster '${CLUSTER_NAME}' deleted."
else
  log "kind cluster '${CLUSTER_NAME}' does not exist; nothing to delete."
fi

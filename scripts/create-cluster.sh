#!/usr/bin/env bash
# Idempotently create the kind cluster with CNI and kube-proxy disabled for Cilium.
#
# CLUSTER_NAME, GATEWAY_HOST_PORT and HUBBLE_UI_HOST_PORT (see scripts/lib.sh) select the
# cluster name and the two host ports, so a second cluster can run next to the default one:
#   CLUSTER_NAME=agentic-steering-v2 GATEWAY_HOST_PORT=28080 HUBBLE_UI_HOST_PORT=28120 ./setup.sh
# With the defaults the rendered configuration is identical to cluster/kind-config.yaml.
set -euo pipefail

# shellcheck source=scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

if kind get clusters 2>/dev/null | grep -qx "${CLUSTER_NAME}"; then
  log "kind cluster '${CLUSTER_NAME}' already exists; skipping creation."
else
  log "Creating kind cluster '${CLUSTER_NAME}' (disableDefaultCNI=true, kubeProxyMode=none)..."
  sed \
    -e "s/^name: .*/name: ${CLUSTER_NAME}/" \
    -e "s/hostPort: 18080/hostPort: ${GATEWAY_HOST_PORT}/" \
    -e "s/hostPort: 18120/hostPort: ${HUBBLE_UI_HOST_PORT}/" \
    "${REPO_ROOT}/cluster/kind-config.yaml" |
    kind create cluster --name "${CLUSTER_NAME}" --config -
fi

kctl cluster-info >/dev/null 2>&1 || die "Cannot reach Kubernetes API for ${KUBE_CONTEXT}."
log "Cluster '${CLUSTER_NAME}' API is reachable."

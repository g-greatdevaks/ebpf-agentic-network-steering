#!/usr/bin/env bash
# Create the single-node kind clusters. Idempotent.
# Usage: 01-create-clusters.sh [dataplane ...]   (default: all in DATAPLANES)
# cilium-kpr and cilium-bpfhost share the cluster dp-cilium, so it is created once.
set -euo pipefail

# shellcheck source=experiments/dataplane/scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

mkdir -p "$(dirname "${DP_KUBECONFIG}")"

targets=("$@")
[[ ${#targets[@]} -gt 0 ]] || targets=("${DATAPLANES[@]}")

seen=" "
for dp in "${targets[@]}"; do
  name="$(cluster_name "${dp}")"
  [[ "${seen}" == *" ${name} "* ]] && continue
  seen+="${name} "

  if is_cilium "${dp}"; then
    config="${DP_DIR}/kind/cilium.yaml"
  else
    config="${DP_DIR}/kind/baseline.yaml"
  fi

  if kind get clusters 2>/dev/null | grep -qx "${name}"; then
    log "kind cluster '${name}' already exists; skipping creation."
  else
    log "Creating kind cluster '${name}' from ${config##*/} ..."
    kind create cluster \
      --name "${name}" \
      --config "${config}" \
      --image "${NODE_IMAGE}" \
      --kubeconfig "${DP_KUBECONFIG}" \
      --wait 0s
  fi

  # Make sure the dedicated kubeconfig has the context even if the cluster pre-existed.
  kind export kubeconfig --name "${name}" --kubeconfig "${DP_KUBECONFIG}" >/dev/null 2>&1
  kctl "${dp}" cluster-info >/dev/null 2>&1 || die "Cannot reach the Kubernetes API of ${name}."
  log "Cluster '${name}' API is reachable."
done

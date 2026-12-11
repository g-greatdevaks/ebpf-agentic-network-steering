#!/usr/bin/env bash
# Delete the dp-* kind clusters of this experiment and the dedicated kubeconfig. Idempotent.
# Only cluster names produced by cluster_name() (dp-baseline, dp-cilium) are ever deleted.
set -euo pipefail

# shellcheck source=experiments/dataplane/scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

mkdir -p "$(dirname "${DP_KUBECONFIG}")"
for dp in baseline cilium; do
  name="$(cluster_name "${dp}")"
  [[ "${name}" == dp-* ]] || die "refusing to delete '${name}'"
  if kind get clusters 2>/dev/null | grep -qx "${name}"; then
    log "Deleting kind cluster '${name}' ..."
    kind delete cluster --name "${name}" --kubeconfig "${DP_KUBECONFIG}"
  else
    log "kind cluster '${name}' does not exist; nothing to delete."
  fi
done
rm -f "${DP_KUBECONFIG}"
log "Cleanup done."

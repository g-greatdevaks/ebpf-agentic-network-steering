#!/usr/bin/env bash
# Deploy the fortio server, its ClusterIP Service and the fortio client Pod. Idempotent.
# Usage: 03-deploy-workload.sh [dataplane ...]   (default: all in DATAPLANES)
set -euo pipefail

# shellcheck source=experiments/dataplane/scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

targets=("$@")
[[ ${#targets[@]} -gt 0 ]] || targets=("${DATAPLANES[@]}")

for dp in "${targets[@]}"; do
  log "Deploying fortio workload into $(cluster_name "${dp}") ..."
  kctl "${dp}" wait --for=condition=Ready node --all --timeout=180s
  kctl "${dp}" apply -f "${DP_DIR}/manifests/fortio.yaml"
  kctl "${dp}" -n "${BENCH_NS}" wait --for=condition=Ready pod/fortio-server pod/fortio-client --timeout=240s

  # Sanity check: both Pods on the same Node, and one request through the Service works.
  kctl "${dp}" -n "${BENCH_NS}" get pods -o wide
  svc="$(service_ip "${dp}")"
  kctl "${dp}" -n "${BENCH_NS}" exec fortio-client -- \
    fortio curl -quiet "http://${svc}:8080/echo?size=16" >/dev/null
  log "Service ${svc}:8080 answers from fortio-client in $(cluster_name "${dp}")."
done

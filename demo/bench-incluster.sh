#!/usr/bin/env bash
# Run the interleaved benchmark with the swarm client INSIDE the cluster.
#
# Usage: ./demo/bench-incluster.sh [OUT_DIR]
#
# The driver (demo/bench/bench_steering.py, Python standard library only) is piped into
# the swarm-client Pod and runs there, so every request is Pod-to-Pod traffic that
# enters the gateway through its ClusterIP Service. Besides the four scenarios of
# ./demo/bench-all.sh it runs the two deadline scenarios, which use the deadline routes
# (manifests/gateway/httproute-deadline.yaml).
#
# OUT_DIR defaults to results/runs/<UTC timestamp>-incluster, which git ignores. The
# container memory snapshot is taken from the workstation after the run, because it
# reads crictl statistics from the kind Node containers.
#
# Requires ./scripts/deploy-swarm-client.sh to have been run against the cluster.
set -euo pipefail

# shellcheck source=scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/scripts/lib.sh"

ROUNDS="${ROUNDS:-3}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_DIR="${1:-${REPO_ROOT}/results/runs/${STAMP}-incluster}"
mkdir -p "${OUT_DIR}"
OUT_DIR="$(cd "${OUT_DIR}" && pwd)"
REMOTE_DIR="/tmp/bench-out"
DRIVER="${REPO_ROOT}/demo/bench/bench_steering.py"

CLIENT_POD="$(kctl -n "${SWARM_NS}" get pod -l app=swarm-client \
  --field-selector=status.phase=Running -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || true)"
[[ -n "${CLIENT_POD}" ]] || die "No running swarm-client Pod in '${SWARM_NS}'. Run ./scripts/deploy-swarm-client.sh first."

# Both deadline routes must carry the same timeouts.request; the value is recorded in meta.json.
STATIC_TIMEOUT="$(kctl -n "${SWARM_NS}" get httproute static-deadline-route -o jsonpath='{.spec.rules[0].timeouts.request}')"
DYNAMIC_TIMEOUT="$(kctl -n "${SWARM_NS}" get httproute dynamic-deadline-route -o jsonpath='{.spec.rules[0].timeouts.request}')"
[[ -n "${STATIC_TIMEOUT}" && "${STATIC_TIMEOUT}" == "${DYNAMIC_TIMEOUT}" ]] ||
  die "Deadline routes disagree on timeouts.request (static='${STATIC_TIMEOUT}', steered='${DYNAMIC_TIMEOUT}')."

log "Swarm client Pod: ${CLIENT_POD}; gateway URL: ${GATEWAY_SVC_URL}; deadline routes: timeouts.request=${STATIC_TIMEOUT}"
kctl -n "${SWARM_NS}" get pods -o wide >"${OUT_DIR}/pod-placement.txt"

log "Running ${ROUNDS}-round interleaved benchmark inside the cluster..."
kctl -n "${SWARM_NS}" exec "${CLIENT_POD}" -- rm -rf "${REMOTE_DIR}"
kctl -n "${SWARM_NS}" exec -i "${CLIENT_POD}" -- python3 - \
  --mode benchmark \
  --rounds "${ROUNDS}" \
  --in-cluster \
  --deadline-scenarios \
  --route-timeout "${STATIC_TIMEOUT}" \
  --cluster-name "${CLUSTER_NAME}" \
  --namespace "${SWARM_NS}" \
  --gateway-url "${GATEWAY_SVC_URL}" \
  --out-dir "${REMOTE_DIR}" <"${DRIVER}"

log "Copying result files out of the Pod -> ${OUT_DIR}"
kctl -n "${SWARM_NS}" exec "${CLIENT_POD}" -- tar -C "${REMOTE_DIR}" -cf - . | tar -C "${OUT_DIR}" -xf -

log "Collecting the container memory snapshot from the kind Nodes..."
python3 "${DRIVER}" --mode memory --context "${KUBE_CONTEXT}" --cluster-name "${CLUSTER_NAME}" --out-dir "${OUT_DIR}"

log "Rendering HTML report -> ${OUT_DIR}/report.html"
python3 "${REPO_ROOT}/demo/report_incluster.py" --in "${OUT_DIR}" --out "${OUT_DIR}/report.html"

log "Benchmark complete. Raw data: ${OUT_DIR}  Report: ${OUT_DIR}/report.html"

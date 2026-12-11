#!/usr/bin/env bash
# Run the context-window scenario with the swarm client inside the cluster.
#
# Usage: ./demo/bench-context-window.sh [OUT_DIR]
#
# Sends long prompts (fit only the 8192-token replica) and short prompts (fit both
# replicas) through static-context.swarm.local and steered-context.swarm.local, counts
# the HTTP status codes per route, and writes OUT_DIR/context_window_requests.csv.
# When OUT_DIR already holds a benchmark run (meta.json), its report is rendered again
# so that it includes this scenario.
#
# OUT_DIR defaults to results/runs/<UTC timestamp>-context-window, which git ignores.
# Requires ./scripts/deploy-swarm-client.sh and ./scripts/deploy-context-window.sh.
set -euo pipefail

# shellcheck source=scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/scripts/lib.sh"

ROUNDS="${ROUNDS:-3}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_DIR="${1:-${REPO_ROOT}/results/runs/${STAMP}-context-window}"
mkdir -p "${OUT_DIR}"
OUT_DIR="$(cd "${OUT_DIR}" && pwd)"
REMOTE_DIR="/tmp/context-window-out"

CLIENT_POD="$(kctl -n "${SWARM_NS}" get pod -l app=swarm-client \
  --field-selector=status.phase=Running -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || true)"
[[ -n "${CLIENT_POD}" ]] || die "No running swarm-client Pod in '${SWARM_NS}'. Run ./scripts/deploy-swarm-client.sh first."
kctl -n "${SWARM_NS}" get httproute dynamic-context-route >/dev/null 2>&1 ||
  die "Context-window routes not found. Run ./scripts/deploy-context-window.sh first."

kctl -n "${SWARM_NS}" get pods -l app=ctx-sim -L llm-d.ai/context-length-range -o wide >"${OUT_DIR}/context-window-pods.txt"

log "Running the ${ROUNDS}-round context-window scenario inside the cluster..."
kctl -n "${SWARM_NS}" exec "${CLIENT_POD}" -- rm -rf "${REMOTE_DIR}"
kctl -n "${SWARM_NS}" exec -i "${CLIENT_POD}" -- python3 - \
  --mode context-window \
  --rounds "${ROUNDS}" \
  --in-cluster \
  --namespace "${SWARM_NS}" \
  --gateway-url "${GATEWAY_SVC_URL}" \
  --out-dir "${REMOTE_DIR}" <"${REPO_ROOT}/demo/bench/bench_steering.py"

kctl -n "${SWARM_NS}" exec "${CLIENT_POD}" -- tar -C "${REMOTE_DIR}" -cf - . | tar -C "${OUT_DIR}" -xf -

if [[ -f "${OUT_DIR}/meta.json" ]]; then
  log "Rendering HTML report again -> ${OUT_DIR}/report.html"
  python3 "${REPO_ROOT}/demo/report_incluster.py" --in "${OUT_DIR}" --out "${OUT_DIR}/report.html"
fi

log "Context-window scenario complete. Raw data: ${OUT_DIR}/context_window_requests.csv"

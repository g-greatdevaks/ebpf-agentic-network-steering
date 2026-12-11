#!/usr/bin/env bash
# Live demo with the swarm client INSIDE the cluster: saturates vllm-sim-0, then fires
# the same multi-agent burst through the Envoy default route and the steered route.
#
# Usage: ./demo/show-steering-incluster.sh             # default routes (timeouts.request 120s)
#        ./demo/show-steering-incluster.sh --deadline  # deadline routes, prints HTTP status counts
#
# Requires ./scripts/deploy-swarm-client.sh to have been run against the cluster.
set -euo pipefail

# shellcheck source=scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/scripts/lib.sh"

EXTRA_ARGS=()
if [[ "${1:-}" == "--deadline" ]]; then
  ROUTE_TIMEOUT="$(kctl -n "${SWARM_NS}" get httproute static-deadline-route -o jsonpath='{.spec.rules[0].timeouts.request}')"
  EXTRA_ARGS+=(--deadline-routes --route-timeout "${ROUTE_TIMEOUT}")
elif [[ -n "${1:-}" ]]; then
  die "Unknown argument '${1}'. Usage: $0 [--deadline]"
fi

CLIENT_POD="$(kctl -n "${SWARM_NS}" get pod -l app=swarm-client \
  --field-selector=status.phase=Running -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || true)"
[[ -n "${CLIENT_POD}" ]] || die "No running swarm-client Pod in '${SWARM_NS}'. Run ./scripts/deploy-swarm-client.sh first."

kctl -n "${SWARM_NS}" exec -i "${CLIENT_POD}" -- python3 - \
  --mode live-demo \
  --in-cluster \
  --namespace "${SWARM_NS}" \
  --gateway-url "${GATEWAY_SVC_URL}" \
  "${EXTRA_ARGS[@]}" <"${REPO_ROOT}/demo/bench/bench_steering.py"

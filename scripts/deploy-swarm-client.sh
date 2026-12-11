#!/usr/bin/env bash
# Deploy the in-cluster swarm client Pod and the two deadline HTTPRoutes.
#
# Kept separate from setup.sh so that an existing cluster changes only when this script
# is run against it. Idempotent: every step is a kubectl apply or a wait.
set -euo pipefail

# shellcheck source=scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

log "Applying the swarm client Deployment (namespace '${SWARM_NS}', sidecarless, worker Node)..."
kctl apply -f "${REPO_ROOT}/manifests/swarm/swarm-client.yaml"
kctl -n "${SWARM_NS}" rollout status "deployment/${SWARM_CLIENT_DEPLOY}" --timeout=180s

log "Applying the deadline HTTPRoutes (same backends, short timeouts.request on both)..."
kctl apply -f "${REPO_ROOT}/manifests/gateway/httproute-deadline.yaml"
for route in static-deadline-route dynamic-deadline-route; do
  kctl -n "${SWARM_NS}" wait "httproute/${route}" \
    --for=jsonpath='{.status.parents[0].conditions[?(@.type=="Accepted")].status}'=True \
    --timeout=60s
done

CLIENT_NODE="$(kctl -n "${SWARM_NS}" get pod -l app=swarm-client -o jsonpath='{.items[0].spec.nodeName}')"
GATEWAY_NODE="$(kctl -n "${SWARM_NS}" get pod -l gateway.networking.k8s.io/gateway-name=agent-gateway -o jsonpath='{.items[0].spec.nodeName}')"
log "Swarm client Pod runs on Node '${CLIENT_NODE}'; gateway proxy Pod runs on Node '${GATEWAY_NODE}'."
log "In-cluster gateway URL used by the swarm client: ${GATEWAY_SVC_URL}"

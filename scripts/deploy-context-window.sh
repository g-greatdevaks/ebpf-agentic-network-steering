#!/usr/bin/env bash
# Deploy the optional context-window scenario: a second model pool whose two replicas
# have different context windows (--max-model-len 1024 and 8192), a second Endpoint
# Picker with the context-length-aware plugin, and two routes over that pool.
#
# Adds three Pods to the cluster. Idempotent. Requires ./setup.sh and
# ./scripts/deploy-swarm-client.sh to have been run against the cluster.
set -euo pipefail

# shellcheck source=scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

MANIFESTS="${REPO_ROOT}/manifests/context-window"

log "Applying the heterogeneous ctx-sim pool (context windows 1024 and 8192 tokens)..."
kctl apply -f "${MANIFESTS}/ctx-sims.yaml"
kctl -n "${SWARM_NS}" rollout status deployment/ctx-sim-small --timeout=180s
kctl -n "${SWARM_NS}" rollout status deployment/ctx-sim-large --timeout=180s

log "Installing the second Endpoint Picker + InferencePool 'ctx-model-pool' (${LLMD_ROUTER_VERSION}, context-length-aware plugin)..."
hctl upgrade --install ctx-model-pool \
  oci://ghcr.io/llm-d/charts/llm-d-router-gateway \
  --version "${LLMD_ROUTER_VERSION}" \
  --namespace "${SWARM_NS}" \
  -f "${MANIFESTS}/epp-values.yaml" \
  --wait \
  --timeout 5m

log "Applying the context-window HTTPRoutes..."
kctl apply -f "${MANIFESTS}/httproutes.yaml"
for route in static-context-route dynamic-context-route; do
  kctl -n "${SWARM_NS}" wait "httproute/${route}" \
    --for=jsonpath='{.status.parents[0].conditions[?(@.type=="Accepted")].status}'=True \
    --timeout=60s
done

kctl -n "${SWARM_NS}" get pods -l app=ctx-sim -L llm-d.ai/context-length-range -o wide
log "Context-window scenario is deployed. Run ./demo/bench-context-window.sh to measure it."

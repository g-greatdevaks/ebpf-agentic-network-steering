#!/usr/bin/env bash
# Deploy the 3-replica vLLM simulator pool, llm-d Router EPP + InferencePool,
# sidecarless Gateway + dual HTTPRoutes (Envoy default vs. steered), and sidecar RSS comparison pod.
set -euo pipefail

# shellcheck source=scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

log "Applying namespaces and vLLM simulator StatefulSet (3 replicas, sidecarless)..."
kctl apply -f "${REPO_ROOT}/manifests/inference/namespace.yaml"
kctl apply -f "${REPO_ROOT}/manifests/inference/vllm-sim-deployment.yaml"

log "Waiting for vllm-sim replicas..."
kctl -n "${SWARM_NS}" rollout status statefulset/vllm-sim --timeout=240s

log "Installing llm-d Router Endpoint Picker (EPP) + InferencePool (${LLMD_ROUTER_VERSION})..."
hctl upgrade --install agent-model-pool \
  oci://ghcr.io/llm-d/charts/llm-d-router-gateway \
  --version "${LLMD_ROUTER_VERSION}" \
  --namespace "${SWARM_NS}" \
  -f "${REPO_ROOT}/manifests/inference/epp-values.yaml" \
  --wait \
  --timeout 5m

log "Applying Gateway and baseline vs. steered HTTPRoutes..."
kctl apply -f "${REPO_ROOT}/manifests/gateway/gateway.yaml"
kctl apply -f "${REPO_ROOT}/manifests/gateway/httproute-static.yaml"
kctl apply -f "${REPO_ROOT}/manifests/gateway/httproute-steered.yaml"

log "Waiting for Envoy gateway proxy pod (agent-gateway-istio) to become ready..."
for _ in $(seq 1 60); do
  if kctl -n "${SWARM_NS}" get deployment agent-gateway-istio >/dev/null 2>&1; then
    break
  fi
  sleep 2
done
kctl -n "${SWARM_NS}" rollout status deployment/agent-gateway-istio --timeout=180s

log "Deploying 1-replica sidecar-injected comparison pod in '${SIDECAR_COMPARE_NS}' (for memory overhead benchmark)..."
kctl apply -f "${REPO_ROOT}/manifests/inference/sidecar-comparison.yaml"
kctl -n "${SIDECAR_COMPARE_NS}" rollout status deployment/vllm-sim-sidecar --timeout=180s

log "All multi-agent swarm components are ready."
log "  Envoy default route: http://127.0.0.1:${GATEWAY_HOST_PORT}/v1/chat/completions  (Host: static.swarm.local)"
log "  Dynamic EPP route: http://127.0.0.1:${GATEWAY_HOST_PORT}/v1/chat/completions  (Host: steered.swarm.local)"
log "  Hubble UI:        http://127.0.0.1:${HUBBLE_UI_HOST_PORT}"

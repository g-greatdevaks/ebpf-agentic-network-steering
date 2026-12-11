#!/usr/bin/env bash
# Install Kubernetes Gateway API CRDs, Gateway API Inference Extension (GAIE) v1 CRDs,
# and Istio (gateway-only control plane for Envoy; zero per-pod sidecars in agent-swarm).
set -euo pipefail

# shellcheck source=scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

log "Installing Kubernetes Gateway API CRDs (${GATEWAY_API_VERSION})..."
kctl apply --server-side -f "https://github.com/kubernetes-sigs/gateway-api/releases/download/${GATEWAY_API_VERSION}/standard-install.yaml"

log "Installing Gateway API Inference Extension (GAIE) CRDs (${GAIE_VERSION})..."
kctl apply --server-side -f "https://github.com/kubernetes-sigs/gateway-api-inference-extension/releases/download/${GAIE_VERSION}/v1-manifests.yaml"

# Istio Helm charts are pulled as OCI artifacts from ghcr.io/istio/release/charts.
# The former locations (istio-release.storage.googleapis.com and gcr.io/istio-release)
# are being decommissioned on 2026-12-16; see
# https://istio.io/latest/blog/2026/retirement-of-gcp/
ISTIO_CHARTS="oci://ghcr.io/istio/release/charts"

log "Installing Istio base (${ISTIO_VERSION})..."
hctl upgrade --install istio-base "${ISTIO_CHARTS}/base" \
  --version "${ISTIO_VERSION}" \
  --namespace istio-system \
  --create-namespace \
  --wait \
  --timeout 3m

log "Installing Istiod (${ISTIO_VERSION}) with ENABLE_GATEWAY_API_INFERENCE_EXTENSION=true..."
hctl upgrade --install istiod "${ISTIO_CHARTS}/istiod" \
  --version "${ISTIO_VERSION}" \
  --namespace istio-system \
  --set pilot.env.ENABLE_GATEWAY_API_INFERENCE_EXTENSION=true \
  --set pilot.resources.requests.cpu=100m \
  --set pilot.resources.requests.memory=256Mi \
  --set global.proxy.resources.requests.cpu=50m \
  --set global.proxy.resources.requests.memory=64Mi \
  --wait \
  --timeout 5m

kctl -n istio-system rollout status deployment/istiod --timeout=180s
log "Gateway API + GAIE + Istio (gateway control plane for Envoy) ready."

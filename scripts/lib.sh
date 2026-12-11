#!/usr/bin/env bash
# Shared constants and helpers for ebpf-agentic-network-steering.
set -euo pipefail

export CLUSTER_NAME="${CLUSTER_NAME:-agentic-steering}"
export KUBE_CONTEXT="kind-${CLUSTER_NAME}"

# Pinned upstream versions (all verified CNCF / Kubernetes SIG-Network releases).
export CILIUM_VERSION="${CILIUM_VERSION:-1.20.5}"
export GATEWAY_API_VERSION="${GATEWAY_API_VERSION:-v1.7.0}"
export GAIE_VERSION="${GAIE_VERSION:-v1.6.2}"
export ISTIO_VERSION="${ISTIO_VERSION:-1.30.9}"
export LLMD_ROUTER_VERSION="${LLMD_ROUTER_VERSION:-v1.1.0}"
export LLMD_SIM_VERSION="${LLMD_SIM_VERSION:-v1.1.0}"

export SWARM_NS="${SWARM_NS:-agent-swarm}"
export SIDECAR_COMPARE_NS="${SIDECAR_COMPARE_NS:-sidecar-compare}"
export GATEWAY_HOST_PORT="${GATEWAY_HOST_PORT:-18080}"
export HUBBLE_UI_HOST_PORT="${HUBBLE_UI_HOST_PORT:-18120}"
# Set to "true" to request eBPF masquerading (precondition for eBPF host routing).
export CILIUM_BPF_MASQUERADE="${CILIUM_BPF_MASQUERADE:-false}"
# Set to "none" to report every socket-LB translation event (empty: Cilium chart default).
export CILIUM_MONITOR_AGGREGATION="${CILIUM_MONITOR_AGGREGATION:-}"

# In-cluster swarm client (manifests/swarm/swarm-client.yaml) and the gateway Service it calls.
export SWARM_CLIENT_DEPLOY="${SWARM_CLIENT_DEPLOY:-swarm-client}"
export GATEWAY_SVC_NAME="${GATEWAY_SVC_NAME:-agent-gateway-istio}"
export GATEWAY_SVC_URL="http://${GATEWAY_SVC_NAME}.${SWARM_NS}.svc.cluster.local"

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export REPO_ROOT

log() {
  printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*"
}

die() {
  printf '[ERROR] %s\n' "$*" >&2
  exit 1
}

kctl() {
  kubectl --context "${KUBE_CONTEXT}" "$@"
}

hctl() {
  helm --kube-context "${KUBE_CONTEXT}" "$@"
}

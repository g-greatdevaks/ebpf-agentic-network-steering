#!/usr/bin/env bash
# Install CNCF Cilium CNI with eBPF kube-proxy replacement, socketLB, and Hubble UI.
set -euo pipefail

# shellcheck source=scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

log "Adding Cilium Helm repository..."
helm repo add cilium https://helm.cilium.io/ --force-update >/dev/null
helm repo update cilium >/dev/null

# Determine the kind control-plane internal IP so Cilium kubeProxyReplacement talks directly to API server.
API_SERVER_IP="$(kctl get node "${CLUSTER_NAME}-control-plane" -o jsonpath='{.status.addresses[?(@.type=="InternalIP")].address}')"
[[ -n "${API_SERVER_IP}" ]] || die "Could not resolve control-plane InternalIP."

# Optional settings. With none of them set, the Helm values are exactly the ones below
# and the default cluster is unchanged.
#   CILIUM_BPF_MASQUERADE=true      masquerade in eBPF, the precondition for eBPF host
#                                   routing ("Host: BPF" in cilium-dbg status).
#   CILIUM_MONITOR_AGGREGATION=none emit every datapath trace event. At the chart default
#                                   (medium) Cilium rate-limits socket-LB trace events to
#                                   one per aggregation interval (bpf/lib/trace_sock.h),
#                                   so most translations of a burst are not reported.
# When an optional setting is used, rollOutCiliumPods=true makes the agents restart
# whenever the rendered configuration changes.
EXTRA_SETS=()
if [[ "${CILIUM_BPF_MASQUERADE}" == "true" ]]; then
  EXTRA_SETS+=(--set bpf.masquerade=true)
fi
if [[ -n "${CILIUM_MONITOR_AGGREGATION}" ]]; then
  EXTRA_SETS+=(--set "bpf.monitorAggregation=${CILIUM_MONITOR_AGGREGATION}")
fi
if [[ "${#EXTRA_SETS[@]}" -gt 0 ]]; then
  EXTRA_SETS+=(--set rollOutCiliumPods=true)
fi

log "Installing Cilium v${CILIUM_VERSION} (kubeProxyReplacement=true, socketLB=true, Hubble enabled, bpf.masquerade=${CILIUM_BPF_MASQUERADE}, monitorAggregation=${CILIUM_MONITOR_AGGREGATION:-chart default})..."
hctl upgrade --install cilium cilium/cilium \
  --version "${CILIUM_VERSION}" \
  --namespace kube-system \
  --set kubeProxyReplacement=true \
  --set k8sServiceHost="${API_SERVER_IP}" \
  --set k8sServicePort=6443 \
  --set socketLB.enabled=true \
  --set socketLB.hostNamespaceOnly=false \
  --set routingMode=tunnel \
  --set tunnelProtocol=vxlan \
  --set operator.replicas=1 \
  --set hubble.enabled=true \
  --set hubble.relay.enabled=true \
  --set hubble.ui.enabled=true \
  --set hubble.metrics.enabled="{dns,drop,tcp,flow,icmp,httpV2:exemplars=true;labelsContext=source_ip\,source_namespace\,source_workload\,destination_ip\,destination_namespace\,destination_workload\,traffic_direction}" \
  --set ipam.mode=kubernetes \
  --set image.pullPolicy=IfNotPresent \
  "${EXTRA_SETS[@]}" \
  --wait \
  --timeout 5m

log "Exposing Hubble UI on fixed NodePort 31235 (host http://127.0.0.1:${HUBBLE_UI_HOST_PORT})..."
kctl apply -f "${REPO_ROOT}/manifests/observability/hubble-ui-nodeport.yaml"

log "Waiting for Cilium and Hubble Relay pods..."
kctl -n kube-system rollout status daemonset/cilium --timeout=240s
kctl -n kube-system rollout status deployment/hubble-relay --timeout=180s
kctl -n kube-system rollout status deployment/hubble-ui --timeout=180s

log "Cilium v${CILIUM_VERSION} + Hubble ready."

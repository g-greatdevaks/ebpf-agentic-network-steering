#!/usr/bin/env bash
# Install Cilium into dp-cilium, or switch it to another profile. Idempotent.
# Usage: 02-install-cilium.sh <cilium-kpr|cilium-bpfhost>
#
# cilium-kpr     mirrors scripts/install-cilium.sh of the lab (datapath-relevant values only;
#                Hubble Relay and UI are left out because they are not on the packet path).
# cilium-bpfhost adds bpf.masquerade=true, which the Cilium 1.20 tuning guide lists, together
#                with kubeProxyReplacement=true, as the requirement for eBPF host routing.
#
# The chart does not restart the agent when only the ConfigMap changes, so the DaemonSet is
# restarted explicitly whenever the rendered cilium-config differs from the one in the cluster.
#
# CILIUM_MONITOR_AGGREGATION (default: medium, the chart default) is only set to "none" by
# 04-capture-evidence.sh while it records socket-LB trace events; with "medium" the datapath
# rate-limits those events to about one per monitor interval. Benchmarks always run on "medium".
set -euo pipefail

# shellcheck source=experiments/dataplane/scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

profile="${1:?usage: 02-install-cilium.sh <cilium-kpr|cilium-bpfhost>}"
is_cilium "${profile}" || die "'${profile}' is not a Cilium dataplane."

api_ip="$(kctl "${profile}" get node "$(node_name "${profile}")" \
  -o jsonpath='{.status.addresses[?(@.type=="InternalIP")].address}')"
[[ -n "${api_ip}" ]] || die "Could not resolve the control-plane InternalIP."

sets=(
  --set kubeProxyReplacement=true
  --set "k8sServiceHost=${api_ip}"
  --set k8sServicePort=6443
  --set socketLB.enabled=true
  --set socketLB.hostNamespaceOnly=false
  --set routingMode=tunnel
  --set tunnelProtocol=vxlan
  --set operator.replicas=1
  --set ipam.mode=kubernetes
  --set image.pullPolicy=IfNotPresent
  --set hubble.enabled=true
  --set hubble.relay.enabled=false
  --set hubble.ui.enabled=false
  --set "bpf.monitorAggregation=${CILIUM_MONITOR_AGGREGATION:-medium}"
)
case "${profile}" in
  cilium-kpr) ;;
  cilium-bpfhost) sets+=(--set bpf.masquerade=true) ;;
  *) die "No Helm values defined for '${profile}'." ;;
esac

config_hash() {
  # The ConfigMap does not exist before the first install; hash an empty string then.
  { kctl "${profile}" -n kube-system get configmap cilium-config -o jsonpath='{.data}' 2>/dev/null || true; } | sha256sum
}

before="$(config_hash)"
log "Applying Cilium v${CILIUM_VERSION} profile '${profile}' to $(cluster_name "${profile}") ..."
hctl "${profile}" upgrade --install cilium cilium \
  --repo "${CILIUM_HELM_REPO}" \
  --version "${CILIUM_VERSION}" \
  --namespace kube-system \
  "${sets[@]}" \
  --wait \
  --timeout 10m >/dev/null
after="$(config_hash)"

if [[ "${before}" != "${after}" ]]; then
  log "cilium-config changed; restarting the cilium DaemonSet."
  kctl "${profile}" -n kube-system rollout restart daemonset/cilium >/dev/null
fi
kctl "${profile}" -n kube-system rollout status daemonset/cilium --timeout=300s >/dev/null
kctl "${profile}" wait --for=condition=Ready node --all --timeout=180s >/dev/null

# Wait until the agent answers, then print the lines that identify the active profile.
for _ in $(seq 1 60); do
  if cilium_exec "${profile}" cilium-dbg status --brief >/dev/null 2>&1; then break; fi
  sleep 2
done
# The agent answers before the per-endpoint programs are reloaded; wait for those as well.
wait_for_endpoint_programs "${profile}"
cilium_exec "${profile}" cilium-dbg status | grep -E '^(KubeProxyReplacement|Routing|Masquerading|Cilium):' >&2
log "Cilium profile '${profile}' active in $(cluster_name "${profile}")."

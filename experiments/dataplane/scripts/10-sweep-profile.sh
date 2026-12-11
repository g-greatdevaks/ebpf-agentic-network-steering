#!/usr/bin/env bash
# Follow-up sweep: install Cilium into dp-sweep or switch it to another profile. Idempotent.
# Usage: 10-sweep-profile.sh <asis|nometrics|nohubble|native|bpfhost|netkit>
#
#   asis       the lab's values from scripts/install-cilium.sh: kubeProxyReplacement, socketLB,
#              VXLAN tunnel, Hubble with the lab's metrics list. Hubble Relay and UI are left
#              out (Deployments that are not on the packet path).
#   nometrics  asis without the Hubble metrics list (hubble.metrics.enabled unset)
#   nohubble   asis with hubble.enabled=false
#   native     asis with routingMode=native, ipv4NativeRoutingCIDR=10.244.0.0/16 and
#              autoDirectNodeRoutes=true instead of the VXLAN tunnel
#   bpfhost    asis plus bpf.masquerade=true (eBPF host routing)
#   netkit     bpfhost plus bpf.datapathMode=netkit
#
# The agent DaemonSet is restarted when the rendered cilium-config changes, and the script
# returns only after every endpoint is ready and all per-Pod programs have been reloaded.
# Cilium cannot change the Pod device type of existing Pods, so when the profile changes
# between veth and netkit all Pods on the Pod network are removed before the switch and
# recreated after it (bench Pods, CoreDNS, local-path-provisioner).
set -euo pipefail

export DP_CILIUM_CLUSTER="${DP_CILIUM_CLUSTER:-dp-sweep}"
# shellcheck source=experiments/dataplane/scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

profile="${1:?usage: 10-sweep-profile.sh <asis|nometrics|nohubble|native|bpfhost|netkit>}"
dp=cilium

api_ip="$(kctl "${dp}" get node "$(node_name "${dp}")" \
  -o jsonpath='{.status.addresses[?(@.type=="InternalIP")].address}')"
[[ -n "${api_ip}" ]] || die "Could not resolve the control-plane InternalIP."

# The lab's Hubble metrics list, copied from scripts/install-cilium.sh.
HUBBLE_METRICS='{dns,drop,tcp,flow,icmp,httpV2:exemplars=true;labelsContext=source_ip\,source_namespace\,source_workload\,destination_ip\,destination_namespace\,destination_workload\,traffic_direction}'

sets=(
  --set kubeProxyReplacement=true
  --set "k8sServiceHost=${api_ip}"
  --set k8sServicePort=6443
  --set socketLB.enabled=true
  --set socketLB.hostNamespaceOnly=false
  --set operator.replicas=1
  --set ipam.mode=kubernetes
  --set image.pullPolicy=IfNotPresent
  --set hubble.relay.enabled=false
  --set hubble.ui.enabled=false
)
tunnel=(--set routingMode=tunnel --set tunnelProtocol=vxlan)
hubble=(--set hubble.enabled=true --set "hubble.metrics.enabled=${HUBBLE_METRICS}")
want_mode=veth
case "${profile}" in
  asis) sets+=("${tunnel[@]}" "${hubble[@]}") ;;
  nometrics) sets+=("${tunnel[@]}" --set hubble.enabled=true) ;;
  nohubble) sets+=("${tunnel[@]}" --set hubble.enabled=false) ;;
  native)
    sets+=("${hubble[@]}" --set routingMode=native --set ipv4NativeRoutingCIDR=10.244.0.0/16
      --set autoDirectNodeRoutes=true)
    ;;
  bpfhost) sets+=("${tunnel[@]}" "${hubble[@]}" --set bpf.masquerade=true) ;;
  netkit)
    sets+=("${tunnel[@]}" "${hubble[@]}" --set bpf.masquerade=true --set bpf.datapathMode=netkit)
    want_mode=netkit
    ;;
  *) die "unknown profile '${profile}'" ;;
esac

config_value() {
  { kctl "${dp}" -n kube-system get configmap cilium-config -o "jsonpath={.data.$1}" 2>/dev/null || true; }
}
config_hash() {
  { kctl "${dp}" -n kube-system get configmap cilium-config -o jsonpath='{.data}' 2>/dev/null || true; } | sha256sum
}
program_ids() {
  { cilium_exec "${dp}" bpftool net show 2>/dev/null || true; } |
    { grep cil_from_container || true; } | sed -E 's/.*prog_id ([0-9]+).*/\1/' | sort -u | tr '\n' ' '
}

before_hash="$(config_hash)"
before_mode="$(config_value datapath-mode)"
before_ids=""
drained=0
if [[ -n "${before_mode}" ]]; then
  before_ids="$(program_ids)"
  if [[ "${before_mode}" != "${want_mode}" ]]; then
    log "Pod device mode changes (${before_mode} -> ${want_mode}); removing Pods on the Pod network first."
    kctl "${dp}" delete namespace dlp-system --ignore-not-found --wait=true >/dev/null 2>&1 || true
    kctl "${dp}" -n "${BENCH_NS}" delete pod --all --wait=true --timeout=120s >/dev/null 2>&1 || true
    kctl "${dp}" -n kube-system scale deployment coredns --replicas=0 >/dev/null
    kctl "${dp}" -n local-path-storage scale deployment local-path-provisioner --replicas=0 >/dev/null
    kctl "${dp}" -n kube-system wait --for=delete pod -l k8s-app=kube-dns --timeout=120s >/dev/null 2>&1 || true
    kctl "${dp}" -n local-path-storage wait --for=delete pod --all --timeout=120s >/dev/null 2>&1 || true
    drained=1
  fi
fi

log "Applying Cilium v${CILIUM_VERSION} sweep profile '${profile}' to $(cluster_name "${dp}") ..."
hctl "${dp}" upgrade --install cilium cilium \
  --repo "${CILIUM_HELM_REPO}" \
  --version "${CILIUM_VERSION}" \
  --namespace kube-system \
  "${sets[@]}" \
  --wait \
  --timeout 10m >/dev/null
after_hash="$(config_hash)"

restarted=0
if [[ "${before_hash}" != "${after_hash}" ]]; then
  log "cilium-config changed; restarting the cilium DaemonSet."
  kctl "${dp}" -n kube-system rollout restart daemonset/cilium >/dev/null
  restarted=1
fi
if ! kctl "${dp}" -n kube-system rollout status daemonset/cilium --timeout=180s >/dev/null; then
  kctl "${dp}" -n kube-system logs daemonset/cilium -c cilium-agent --tail=40 >&2 || true
  die "The cilium DaemonSet did not become ready with profile '${profile}'."
fi
kctl "${dp}" wait --for=condition=Ready node --all --timeout=180s >/dev/null

for _ in $(seq 1 60); do
  if cilium_exec "${dp}" cilium-dbg status --brief >/dev/null 2>&1; then break; fi
  sleep 2
done

# Wait until all endpoints are ready and (after a restart) no per-Pod program of the
# previous agent is left attached.
reloaded=0
for _ in $(seq 1 90); do
  not_ready="$(cilium_exec "${dp}" cilium-dbg endpoint list -o jsonpath='{[*].status.state}' 2>/dev/null |
    tr ' ' '\n' | grep -c -v -x 'ready' || true)"
  ids="$(program_ids)"
  stale=0
  if [[ "${restarted}" == 1 ]]; then
    for id in ${before_ids}; do
      if [[ " ${ids}" == *" ${id} "* ]]; then stale=1; fi
    done
  fi
  if [[ "${not_ready}" == "0" && "${stale}" == 0 ]]; then
    reloaded=1
    break
  fi
  sleep 2
done
[[ "${reloaded}" == 1 ]] || die "Endpoints of profile '${profile}' were not reloaded within 180s."

if [[ "${drained}" == 1 ]]; then
  kctl "${dp}" -n kube-system scale deployment coredns --replicas=2 >/dev/null
  kctl "${dp}" -n local-path-storage scale deployment local-path-provisioner --replicas=1 >/dev/null
  "${DP_DIR}/scripts/09-sweep-deploy.sh"
fi

cilium_exec "${dp}" cilium-dbg status | grep -E '^(KubeProxyReplacement|Routing|Masquerading|Device Mode|Hubble|Cilium):' >&2
log "Sweep profile '${profile}' active in $(cluster_name "${dp}")."

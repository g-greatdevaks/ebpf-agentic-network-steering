#!/usr/bin/env bash
# Live verification of Cilium eBPF dataplane (kubeProxyReplacement, socketLB, zero kube-proxy, Hubble).
set -euo pipefail

# shellcheck source=scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/scripts/lib.sh"

CILIUM_POD="$(kctl -n kube-system get pod -l k8s-app=cilium -o jsonpath='{.items[0].metadata.name}')"
[[ -n "${CILIUM_POD}" ]] || die "No Cilium pod found in kube-system."

echo "=== 1. Confirm zero kube-proxy DaemonSet / Pods ==="
kctl -n kube-system get pods -l k8s-app=kube-proxy 2>&1 || true

echo ""
echo "=== 2. Cilium eBPF Status (KubeProxyReplacement, SocketLB, Hubble) ==="
kctl -n kube-system exec "${CILIUM_POD}" -- cilium-dbg status --brief || kctl -n kube-system exec "${CILIUM_POD}" -- cilium status --brief
kctl -n kube-system exec "${CILIUM_POD}" -- cilium-dbg status --verbose | grep -E '^KubeProxyReplacement:|Socket LB|^Routing:|^Masquerading:|^Hubble:' || true
echo "Note: Socket LB translates Service addresses for connections opened by pods and by the node."
echo "      The demo client runs on the workstation and enters through a NodePort, and the Envoy"
echo "      gateway proxy dials pod IP addresses, so Socket LB is not on the demo request path."

echo ""
echo "=== 3. Sidecarless Pods in '${SWARM_NS}' vs. Sidecar Comparison in '${SIDECAR_COMPARE_NS}' ==="
echo "--- agent-swarm (1/1 container per model pod; zero per-pod sidecars) ---"
kctl -n "${SWARM_NS}" get pods -o custom-columns='NAME:.metadata.name,READY:.status.containerStatuses[*].ready,CONTAINERS:.spec.containers[*].name,NODE:.spec.nodeName'
echo "--- sidecar-compare (2/2 containers; includes native istio-proxy Envoy sidecar) ---"
kctl -n "${SIDECAR_COMPARE_NS}" get pods -o custom-columns='NAME:.metadata.name,READY:.status.containerStatuses[*].ready,APP:.spec.containers[*].name,SIDECAR:.spec.initContainers[*].name,NODE:.spec.nodeName'

echo ""
echo "=== 4. Gateway API + GAIE InferencePool + Dual HTTPRoutes ==="
kctl -n "${SWARM_NS}" get gateway,httproute,inferencepool
echo "Note: On local kind without a LoadBalancer controller, Gateway.Programmed=False (AddressNotAssigned) is expected; traffic enters via Service/agent-gateway-nodeport:30080."
kctl -n "${SWARM_NS}" get gateway agent-gateway -o jsonpath='Listener http: attachedRoutes={.status.listeners[0].attachedRoutes}, conditions={.status.listeners[0].conditions[*].type}={.status.listeners[0].conditions[*].status}{"\n"}'

echo ""
echo "=== 5. Sample eBPF Service Load-Balancing Map Entries (cilium-dbg service list) ==="
kctl -n kube-system exec "${CILIUM_POD}" -- cilium-dbg service list | grep -E 'ID|10\.96\.|agent-gateway|vllm-sim|epp' | head -n 20 || true

echo ""
echo "=== 6. Live Hubble eBPF Flows in '${SWARM_NS}' (last 10 flows) ==="
kctl -n kube-system exec "${CILIUM_POD}" -- hubble observe --namespace "${SWARM_NS}" --last 10 2>/dev/null || echo "(Send traffic first to populate Hubble flows.)"

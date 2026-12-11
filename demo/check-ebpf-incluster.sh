#!/usr/bin/env bash
# Evidence that the in-cluster swarm client's traffic takes the Cilium eBPF path.
#
# Usage: ./demo/check-ebpf-incluster.sh [OUT_FILE]
#
# Prints (and, with OUT_FILE, also saves) the Cilium status lines of the agent on the
# swarm client's Node, the cgroup socket programs, the load-balancing map entry of the
# gateway Service, the socket-LB translation events and the Hubble flows of requests
# that the swarm client sends while the script runs, and a request through the
# sidecar-injected comparison Pod.
#
# Socket-LB translation events are read in two ways: `cilium-dbg monitor -v -t trace-sock`
# (numeric addresses) and `hubble observe --type trace-sock` (Pod and Service names).
# Three things decide whether they are visible:
#   - They are emitted by the agent on the Node where the connecting socket lives, so
#     the script asks the agent on the swarm client's Node.
#   - `cilium-dbg monitor -t trace-sock` printed no events in this lab without `-v`;
#     the Cilium documentation uses `-v` as well.
#   - At the Cilium default monitor aggregation (medium) they are rate-limited to one
#     per aggregation interval (bpf/lib/trace_sock.h in Cilium v1.20.5), so after a
#     burst only a few pre-translation events appear. Installing Cilium with
#     CILIUM_MONITOR_AGGREGATION=none (scripts/install-cilium.sh) reports every one.
#
# Requires ./scripts/deploy-swarm-client.sh to have been run against the cluster.
set -euo pipefail

# shellcheck source=scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/scripts/lib.sh"

if [[ -n "${1:-}" ]]; then
  mkdir -p "$(dirname "$1")"
  exec > >(tee "$1") 2>&1
fi

CLIENT_POD="$(kctl -n "${SWARM_NS}" get pod -l app=swarm-client \
  --field-selector=status.phase=Running -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || true)"
[[ -n "${CLIENT_POD}" ]] || die "No running swarm-client Pod in '${SWARM_NS}'. Run ./scripts/deploy-swarm-client.sh first."
CLIENT_NODE="$(kctl -n "${SWARM_NS}" get pod "${CLIENT_POD}" -o jsonpath='{.spec.nodeName}')"
CLIENT_IP="$(kctl -n "${SWARM_NS}" get pod "${CLIENT_POD}" -o jsonpath='{.status.podIP}')"
GATEWAY_POD="$(kctl -n "${SWARM_NS}" get pod -l gateway.networking.k8s.io/gateway-name=agent-gateway -o jsonpath='{.items[0].metadata.name}')"
GATEWAY_NODE="$(kctl -n "${SWARM_NS}" get pod "${GATEWAY_POD}" -o jsonpath='{.spec.nodeName}')"
GATEWAY_POD_IP="$(kctl -n "${SWARM_NS}" get pod "${GATEWAY_POD}" -o jsonpath='{.status.podIP}')"
GATEWAY_CLUSTER_IP="$(kctl -n "${SWARM_NS}" get service "${GATEWAY_SVC_NAME}" -o jsonpath='{.spec.clusterIP}')"
CILIUM_POD="$(kctl -n kube-system get pod -l k8s-app=cilium \
  --field-selector="spec.nodeName=${CLIENT_NODE}" -o jsonpath='{.items[0].metadata.name}')"
[[ -n "${CILIUM_POD}" ]] || die "No Cilium agent Pod found on Node '${CLIENT_NODE}'."

cilium_exec() {
  kctl -n kube-system exec "${CILIUM_POD}" -c cilium-agent -- "$@"
}

echo "=== 1. Who talks to whom ==="
echo "Captured (UTC):        $(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "Cluster:               ${CLUSTER_NAME}"
echo "Swarm client Pod:      ${SWARM_NS}/${CLIENT_POD}  IP ${CLIENT_IP}  Node ${CLIENT_NODE}"
echo "Gateway proxy Pod:     ${SWARM_NS}/${GATEWAY_POD}  IP ${GATEWAY_POD_IP}  Node ${GATEWAY_NODE}"
echo "Gateway Service:       ${SWARM_NS}/${GATEWAY_SVC_NAME}  ClusterIP ${GATEWAY_CLUSTER_IP}:80"
echo "Cilium agent queried:  kube-system/${CILIUM_POD} (the agent on the swarm client's Node)"
echo "Containers in the swarm client Pod: $(kctl -n "${SWARM_NS}" get pod "${CLIENT_POD}" -o jsonpath='{.spec.containers[*].name}') (init containers: $(kctl -n "${SWARM_NS}" get pod "${CLIENT_POD}" -o jsonpath='{.spec.initContainers[*].name}'))"

echo ""
echo "=== 2. No kube-proxy; Cilium status on Node ${CLIENT_NODE} ==="
echo "kube-proxy Pods: $(kctl -n kube-system get pods -l k8s-app=kube-proxy --no-headers 2>/dev/null | wc -l)"
cilium_exec cilium-dbg status --verbose |
  grep -E '^KubeProxyReplacement:|^Routing:|^Masquerading:|^Cilium:|Socket LB' || true
cilium_exec cilium-dbg config -a | grep -E '^MonitorAggregationLevel' || true

echo ""
echo "=== 3. Socket-LB programs attached to the cgroup root (connect-time translation hooks) ==="
cilium_exec bpftool cgroup tree /run/cilium/cgroupv2 | grep -E 'cil_sock4_(connect|getpeername|sendmsg)' || true

echo ""
echo "=== 4. eBPF load-balancing map entry of the gateway Service (frontend -> backend) ==="
cilium_exec cilium-dbg bpf lb list | grep -F "${GATEWAY_CLUSTER_IP}:80/" || true

echo ""
echo "=== 5. Four requests from the swarm client Pod through the gateway Service ==="
echo "(The peer address stays the ClusterIP because Cilium's getpeername hook translates it back.)"
MONITOR_OUT="$(mktemp)"
trap 'rm -f "${MONITOR_OUT}"' EXIT
# Record raw socket-LB events on the client's Node while the requests are sent.
cilium_exec timeout -s INT 8 cilium-dbg monitor -v -t trace-sock >"${MONITOR_OUT}" 2>&1 &
MONITOR_PID=$!
sleep 2
kctl -n "${SWARM_NS}" exec -i "${CLIENT_POD}" -- python3 - "${GATEWAY_SVC_NAME}.${SWARM_NS}.svc.cluster.local" <<'PY'
import http.client
import json
import sys

body = json.dumps(
    {
        "model": "Qwen/Qwen2.5-7B-Instruct",
        "messages": [{"role": "user", "content": "Agent worker ping: report queue depth."}],
        "max_tokens": 4,
    }
)
for host in ("static.swarm.local", "steered.swarm.local") * 2:
    conn = http.client.HTTPConnection(sys.argv[1], 80, timeout=10)
    conn.request("POST", "/v1/chat/completions", body=body, headers={"Host": host, "Content-Type": "application/json"})
    resp = conn.getresponse()
    resp.read()
    local = "%s:%d" % conn.sock.getsockname()
    peer = "%s:%d" % conn.sock.getpeername()
    print(f"Host={host:20s} HTTP {resp.status}  socket {local} -> {peer}  served by {resp.getheader('x-inference-pod')}")
    conn.close()
PY
# Query Hubble right away: with monitor aggregation "none" every packet is an event, so
# the default Hubble ring buffer (4095 flows) only reaches back a few seconds.
sleep 1
HUBBLE_SOCK="$(cilium_exec hubble observe --type trace-sock --from-pod "${SWARM_NS}/${CLIENT_POD}" --protocol tcp --last 16 2>&1 || true)"
HUBBLE_FLOWS="$(cilium_exec hubble observe --type trace --from-pod "${SWARM_NS}/${CLIENT_POD}" --to-pod "${SWARM_NS}/${GATEWAY_POD}" --last 12 2>&1 || true)"
wait "${MONITOR_PID}" || true

echo ""
echo "=== 6a. Socket-LB translation events, numeric (cilium-dbg monitor -v -t trace-sock, TCP port 80) ==="
echo "pre-xlate-fwd = destination before translation (ClusterIP ${GATEWAY_CLUSTER_IP}); post-xlate-fwd = after (gateway Pod IP ${GATEWAY_POD_IP})."
grep -E "xlate-fwd\] .*dst \[(${GATEWAY_CLUSTER_IP//./\\.}|${GATEWAY_POD_IP//./\\.})\]:80 " "${MONITOR_OUT}" ||
  echo "(no trace-sock events captured by cilium-dbg monitor)"

echo ""
echo "=== 6b. The same events with Pod and Service names (hubble observe --type trace-sock) ==="
echo "${HUBBLE_SOCK:-(no trace-sock events returned by Hubble)}"

echo ""
echo "=== 7. Hubble packet flows from the swarm client to the gateway Pod (last 12) ==="
echo "${HUBBLE_FLOWS:-(no flows returned by Hubble)}"
cilium_exec cilium-dbg status | grep -E '^Hubble:' || true

echo ""
echo "=== 8. Connection-tracking entries created for the swarm client ==="
CT_DUMP="$(cilium_exec cilium-dbg bpf ct list global 2>/dev/null | grep -F "${CLIENT_IP}:" || true)"
echo "Entries from ${CLIENT_IP} to the gateway Pod IP ${GATEWAY_POD_IP}:80:      $(grep -cF "${GATEWAY_POD_IP}:80" <<<"${CT_DUMP}" || true)"
echo "Entries from ${CLIENT_IP} to the Service ClusterIP ${GATEWAY_CLUSTER_IP}:80: $(grep -cF "${GATEWAY_CLUSTER_IP}:80" <<<"${CT_DUMP}" || true)"
echo "(Zero ClusterIP entries is what connect-time translation produces: no packet addressed to the ClusterIP reaches the packet path.)"

echo ""
echo "=== 9. Request to the sidecar-injected comparison Pod (inbound through its Envoy sidecar) ==="
SIDECAR_POD_IP="$(kctl -n "${SIDECAR_COMPARE_NS}" get pod -l app=vllm-sim-sidecar -o jsonpath='{.items[0].status.podIP}' 2>/dev/null || true)"
if [[ -n "${SIDECAR_POD_IP}" ]]; then
  kctl -n "${SIDECAR_COMPARE_NS}" get pod -l app=vllm-sim-sidecar \
    -o custom-columns='POD:.metadata.name,READY:.status.containerStatuses[*].ready,CONTAINERS:.spec.containers[*].name,INIT:.spec.initContainers[*].name,RESTARTS:.status.containerStatuses[*].restartCount'
  kctl -n "${SWARM_NS}" exec -i "${CLIENT_POD}" -- python3 - "${SIDECAR_POD_IP}" <<'PY'
import http.client
import json
import sys

conn = http.client.HTTPConnection(sys.argv[1], 8000, timeout=10)
conn.request(
    "POST",
    "/v1/chat/completions",
    body=json.dumps({"model": "Qwen/Qwen2.5-7B-Instruct", "messages": [{"role": "user", "content": "ping"}], "max_tokens": 4}),
    headers={"Content-Type": "application/json"},
)
resp = conn.getresponse()
resp.read()
print(f"HTTP {resp.status}  server={resp.getheader('server')}  x-envoy-upstream-service-time={resp.getheader('x-envoy-upstream-service-time')}  x-envoy-decorator-operation={resp.getheader('x-envoy-decorator-operation')}")
PY
else
  echo "(no sidecar comparison Pod found in '${SIDECAR_COMPARE_NS}')"
fi

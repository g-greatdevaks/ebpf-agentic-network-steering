#!/usr/bin/env bash
# Capture evidence of what is on the path of the client -> ClusterIP -> server hop.
# Usage: 04-capture-evidence.sh <baseline|cilium-kpr|cilium-bpfhost>
# Output: results/evidence/<dataplane>/ (overwritten on every call).
#
# The same two probes are sent in every dataplane:
#   probe A: 20 requests, a new TCP connection for each request  (20 connect() calls)
#   probe B: 20 requests on one keep-alive connection            (1 connect() call)
#
# baseline: kube-proxy mode, the iptables NAT rules of the Service with packet counters
#           before/after each probe, and conntrack entries (ClusterIP -> Pod IP DNAT).
# cilium-*: agent status, Service table, attached cgroup and tc programs, the host-routing
#           flag compiled into the endpoint programs, socket-LB trace events for both
#           probes, a packet trace, and the conntrack view.
#
# For the Cilium profiles the socket-LB trace events are recorded with
# bpf.monitorAggregation=none, because the default (medium) rate-limits them. The profile
# is put back to the default aggregation before the script returns, and the rest of the
# evidence is taken in that benchmark configuration.
set -euo pipefail

# shellcheck source=experiments/dataplane/scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

dp="${1:?usage: 04-capture-evidence.sh <baseline|cilium-kpr|cilium-bpfhost>}"
out="${RESULTS_DIR}/evidence/${dp}"
rm -rf "${out}"
mkdir -p "${out}"

PROBE_REQUESTS=20

# Strip the distribution-specific kernel suffix and carriage returns from captured text.
scrub() {
  sed -E -e 's/\r$//' -e "s/$(uname -r | sed -E 's/[.]/\\./g')/$(uname -r | sed -E 's/-.*//')/g"
}

probe() {
  # probe <new-conn|keep-alive>: prints fortio's summary lines.
  local keepalive=true
  [[ "$1" == new-conn ]] && keepalive=false
  kctl "${dp}" -n "${BENCH_NS}" exec fortio-client -- \
    fortio load -quiet -qps 0 -c 1 -n "${PROBE_REQUESTS}" -keepalive="${keepalive}" \
    "http://${svc}:8080/echo?size=64" 2>&1 | grep -E 'Sockets used|Code |All done' || true
}

svc="$(service_ip "${dp}")"
server_ip="$(pod_ip "${dp}" fortio-server)"
client_ip="$(pod_ip "${dp}" fortio-client)"

{
  printf 'dataplane=%s\ncluster=%s\n' "${dp}" "$(cluster_name "${dp}")"
  printf 'captured_utc=%s\n' "$(date -u +%FT%TZ)"
  printf 'service_cluster_ip=%s\nserver_pod_ip=%s\nclient_pod_ip=%s\n' "${svc}" "${server_ip}" "${client_ip}"
} >"${out}/00-context.txt"

kctl "${dp}" get nodes -o wide | scrub >"${out}/01-nodes.txt"
kctl "${dp}" -n "${BENCH_NS}" get pods,svc -o wide | scrub >"${out}/02-workload.txt"
kctl "${dp}" -n kube-system get daemonsets | scrub >"${out}/03-kube-system-daemonsets.txt"

if ! is_cilium "${dp}"; then
  # ---------------------------------------------------------------- baseline
  kctl "${dp}" -n kube-system get configmap kube-proxy -o jsonpath='{.data.config\.conf}' |
    grep -E '^mode:' >"${out}/04-kube-proxy-mode.txt"

  nat_rules() {
    node_exec "${dp}" iptables-save -t nat -c | grep -F "${BENCH_NS}/fortio-server" || true
  }

  {
    echo "# iptables-save -t nat -c, rules of ${BENCH_NS}/fortio-server; [packets:bytes] counters"
    echo "## before the probes"
    nat_rules
    echo
    echo "## probe A: ${PROBE_REQUESTS} requests, new connection each"
    probe new-conn
    echo "## after probe A"
    nat_rules
    echo
    echo "## probe B: ${PROBE_REQUESTS} requests on one keep-alive connection"
    probe keep-alive
    echo "## after probe B"
    nat_rules
  } | scrub >"${out}/05-iptables-nat-service-rules.txt"

  {
    echo "# conntrack -L -p tcp --orig-dst ${svc} (first 5 entries and total)"
    node_exec "${dp}" conntrack -L -p tcp --orig-dst "${svc}" 2>/dev/null | head -n 5 || true
    printf 'total entries with original destination %s: ' "${svc}"
    node_exec "${dp}" conntrack -L -p tcp --orig-dst "${svc}" 2>/dev/null | wc -l || true
  } | scrub >"${out}/06-conntrack-clusterip.txt"

  log "Baseline evidence written to ${out}"
  exit 0
fi

# ------------------------------------------------------------------- cilium
monitor_capture() {
  # monitor_capture <outfile> <seconds> <monitor args...>: runs in the background.
  local file="$1" secs="$2"
  shift 2
  cilium_exec "${dp}" timeout -s INT "${secs}" cilium-dbg monitor "$@" >"${file}" 2>&1 || true
}

# 1. Socket-LB trace events, recorded without monitor aggregation.
CILIUM_MONITOR_AGGREGATION=none "${DP_DIR}/scripts/02-install-cilium.sh" "${dp}"
raw_sock="${out}/10-trace-sock-unaggregated.raw.txt"
monitor_capture "${raw_sock}" 16 -v -t trace-sock &
mon_pid=$!
sleep 5
{
  echo "## probe A: ${PROBE_REQUESTS} requests, new connection each"
  probe new-conn
  sleep 2
  echo "## probe B: ${PROBE_REQUESTS} requests on one keep-alive connection"
  probe keep-alive
} | scrub >"${out}/10-trace-sock-probes.txt"
wait "${mon_pid}" || true
{
  echo "# cilium-dbg monitor -v -t trace-sock (bpf.monitorAggregation=none), events for ${svc}:8080 and ${server_ip}:8080"
  grep -E "\[(${svc}|${server_ip})\]:8080" "${raw_sock}" || true
  echo
  printf 'pre-xlate-fwd events with dst %s:8080 (ClusterIP): ' "${svc}"
  grep -c -E "pre-xlate-fwd.*\[${svc}\]:8080" "${raw_sock}" || true
  printf 'post-xlate-fwd events with dst %s:8080 (server Pod IP): ' "${server_ip}"
  grep -c -E "post-xlate-fwd.*\[${server_ip}\]:8080" "${raw_sock}" || true
  echo "expected from the probes: ${PROBE_REQUESTS} connections (probe A) + 1 connection (probe B)"
} | scrub >"${out}/10-trace-sock-unaggregated.txt"
scrub <"${raw_sock}" >"${raw_sock}.tmp" && mv "${raw_sock}.tmp" "${raw_sock}"

# 2. Back to the benchmark configuration (default monitor aggregation).
"${DP_DIR}/scripts/02-install-cilium.sh" "${dp}"

cilium_exec "${dp}" cilium-dbg status --verbose | scrub >"${out}/11-cilium-status-verbose.txt"
grep -E '^(KubeProxyReplacement|Cilium|Routing|Attach Mode|Device Mode|Masquerading):|^  (Status|Socket LB|Socket LB Tracing|Socket LB Coverage|Mode):' \
  "${out}/11-cilium-status-verbose.txt" >"${out}/11-cilium-status-key-lines.txt"
kctl "${dp}" -n kube-system get configmap cilium-config -o yaml |
  grep -E '^  (bpf-lb-sock|bpf-lb-sock-hostns-only|enable-bpf-masquerade|kube-proxy-replacement|monitor-aggregation|routing-mode|tunnel-protocol|datapath-mode):' \
    >"${out}/12-cilium-config-key-lines.txt"
hctl "${dp}" -n kube-system get values cilium | scrub >"${out}/12-helm-values.txt"
cilium_exec "${dp}" cilium-dbg service list | scrub >"${out}/13-cilium-service-list.txt"

# Socket-LB programs attached to the cgroup root that Cilium mounted for this node.
cilium_exec "${dp}" bpftool cgroup show /run/cilium/cgroupv2 | scrub >"${out}/14-bpftool-cgroup-show.txt"
# tc/tcx programs in the node's network namespace (one cil_from_container per Pod veth).
cilium_exec "${dp}" bpftool net show | scrub >"${out}/15-bpftool-net-show.txt"

# Host-routing flag compiled into the loaded per-endpoint programs (.rodata.config).
endpoint_flags "${dp}" | scrub >"${out}/16-endpoint-program-config-flags.txt"

# kube-proxy is absent: no KUBE-SVC chains on the node.
{
  printf 'KUBE-SVC/KUBE-SEP rule lines in iptables-save on the node: '
  node_exec "${dp}" iptables-save 2>/dev/null | grep -c -E 'KUBE-(SVC|SEP)' || true
} >"${out}/17-node-iptables-kube-svc-count.txt"

# 3. Benchmark configuration: packet trace and socket trace (rate-limited) for probe A/B.
raw_pkt="${out}/18-monitor-trace-default-aggregation.raw.txt"
monitor_capture "${raw_pkt}" 14 -t trace -t trace-sock &
mon_pid=$!
sleep 5
{
  echo "## probe A: ${PROBE_REQUESTS} requests, new connection each"
  probe new-conn
  echo "## probe B: ${PROBE_REQUESTS} requests on one keep-alive connection"
  probe keep-alive
} | scrub >"${out}/18-monitor-trace-probes.txt"
wait "${mon_pid}" || true
{
  echo "# cilium-dbg monitor -t trace -t trace-sock (bpf.monitorAggregation=medium)"
  echo "## first 12 packet events of client ${client_ip}"
  { grep -F "${client_ip}:" "${raw_pkt}" || true; } | head -n 12 || true
  echo
  printf 'packet events from the client with destination %s:8080 (ClusterIP): ' "${svc}"
  grep -c -E "${client_ip}:[0-9]+ -> ${svc}:8080" "${raw_pkt}" || true
  printf 'packet events from the client with destination %s:8080 (server Pod IP): ' "${server_ip}"
  grep -c -E "${client_ip}:[0-9]+ -> ${server_ip}:8080" "${raw_pkt}" || true
  printf 'SYN packets from the client delivered to the server endpoint ("-> endpoint" events, dst %s:8080): ' "${server_ip}"
  grep -E "^-> endpoint [0-9]+ .*${client_ip}:[0-9]+ -> ${server_ip}:8080 tcp SYN\$" "${raw_pkt}" | wc -l || true
  echo "expected from the probes: ${PROBE_REQUESTS} connections (probe A) + 1 connection (probe B)"
  echo
  echo "## socket trace events (rate-limited at this aggregation level)"
  grep -E 'xlate' "${raw_pkt}" | grep -E "\[(${svc}|${server_ip})\]:8080" || true
} | scrub >"${out}/18-monitor-trace-default-aggregation.txt"
# Keep only the events of the two bench Pods and the socket events in the raw file.
{ grep -E "xlate|${client_ip}:|${server_ip}:|^Listening" "${raw_pkt}" || true; } | scrub >"${raw_pkt}.tmp"
mv "${raw_pkt}.tmp" "${raw_pkt}"

{
  echo "# cilium-dbg bpf ct list global"
  printf 'entries that mention the ClusterIP %s: ' "${svc}"
  cilium_exec "${dp}" cilium-dbg bpf ct list global | grep -c -F "${svc}" || true
  printf 'entries %s -> %s:8080 (client Pod -> server Pod): ' "${client_ip}" "${server_ip}"
  cilium_exec "${dp}" cilium-dbg bpf ct list global | grep -c -E "${client_ip}:[0-9]+ -> ${server_ip}:8080" || true
  echo "## first 3 such entries"
  cilium_exec "${dp}" cilium-dbg bpf ct list global | grep -E "${client_ip}:[0-9]+ -> ${server_ip}:8080" | head -n 3 || true
} | scrub >"${out}/19-cilium-conntrack.txt"

log "Cilium evidence for ${dp} written to ${out}"

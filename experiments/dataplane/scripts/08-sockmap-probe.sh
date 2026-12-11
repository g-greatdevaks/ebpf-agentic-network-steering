#!/usr/bin/env bash
# Probe whether the socket-map redirect of the edge-dlp-agent engages, through the ClusterIP
# and through the server Pod IP, and record the agent's counters as evidence.
#
# Usage: 08-sockmap-probe.sh <baseline|cilium-kpr>
# Output: results/evidence/sockmap-probe-<dataplane>/probe.txt (overwritten on every call).
#
# The agent runs with -mode=observe -redirect=true. Four probes of 20 requests each:
#   ClusterIP, new connection per request     ClusterIP, one keep-alive connection
#   Pod IP,    new connection per request     Pod IP,    one keep-alive connection
# The counters (dlp_enrolled, dlp_runs, dlp_redirected, ...) are read after every probe.
# The agent is removed again at the end.
set -euo pipefail

# shellcheck source=experiments/dataplane/scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

dp="${1:?usage: 08-sockmap-probe.sh <baseline|cilium-kpr>}"
AGENT_IMAGE="${AGENT_IMAGE:-edge-dlp-agent:0.13}"
AGENT_NS="dlp-system"
PROBE_REQUESTS=20
out="${RESULTS_DIR}/evidence/sockmap-probe-${dp}"
rm -rf "${out}"
mkdir -p "${out}"

if ! node_exec "${dp}" crictl images 2>/dev/null | grep -q 'edge-dlp-agent'; then
  docker image inspect "${AGENT_IMAGE}" >/dev/null 2>&1 || die "Image ${AGENT_IMAGE} is not in the local image store."
  kind load docker-image "${AGENT_IMAGE}" --name "$(cluster_name "${dp}")" >/dev/null
fi

svc="$(service_ip "${dp}")"
server_ip="$(pod_ip "${dp}" fortio-server)"
client_ip="$(pod_ip "${dp}" fortio-client)"

sed "s/__DLP_REDIRECT__/true/" "${DP_DIR}/manifests/sockmap-agent.yaml" | kctl "${dp}" apply -f - >/dev/null
if ! kctl "${dp}" -n "${AGENT_NS}" rollout status daemonset/dlp-agent --timeout=120s >/dev/null; then
  kctl "${dp}" -n "${AGENT_NS}" logs daemonset/dlp-agent >"${out}/agent-log-on-failure.txt" 2>&1 || true
  kctl "${dp}" -n "${AGENT_NS}" describe pod -l app=dlp-agent >>"${out}/agent-log-on-failure.txt" 2>&1 || true
  die "The agent did not become ready; see ${out}/agent-log-on-failure.txt"
fi
sleep 3
agent_ip="$(kctl "${dp}" -n "${AGENT_NS}" get pod -l app=dlp-agent -o jsonpath='{.items[0].status.podIP}')"

counters() {
  kctl "${dp}" -n "${BENCH_NS}" exec fortio-client -- \
    fortio curl -quiet "http://${agent_ip}:9100/" 2>/dev/null |
    grep -E '^dlp_(enrolled|runs|redirected|bytes|matches) ' | tr '\n' ' ' || true
  echo
}

probe() {
  # probe <ip> <new-conn|keep-alive>
  local keepalive=true
  [[ "$2" == new-conn ]] && keepalive=false
  kctl "${dp}" -n "${BENCH_NS}" exec fortio-client -- \
    fortio load -quiet -qps 0 -c 1 -n "${PROBE_REQUESTS}" -keepalive="${keepalive}" \
    "http://$1:8080/echo?size=64" 2>&1 | grep -E 'Sockets used|Code |All done' || true
}

{
  printf 'dataplane=%s cluster=%s captured_utc=%s\n' "${dp}" "$(cluster_name "${dp}")" "$(date -u +%FT%TZ)"
  printf 'service_cluster_ip=%s server_pod_ip=%s client_pod_ip=%s\n' "${svc}" "${server_ip}" "${client_ip}"
  echo "## agent log"
  kctl "${dp}" -n "${AGENT_NS}" logs daemonset/dlp-agent 2>&1 | grep -E 'attached:|loaded and verified|WARNING|rules: loaded' || true
  echo
  echo "## counters before the probes (kubelet readiness probes to port 8080 are enrolled too)"
  counters
  for target in "ClusterIP ${svc}" "PodIP ${server_ip}"; do
    name="${target%% *}"
    ip="${target##* }"
    for kind in new-conn keep-alive; do
      echo
      echo "## probe: ${PROBE_REQUESTS} requests to ${name} ${ip}:8080, ${kind}"
      probe "${ip}" "${kind}"
      echo "counters after: $(counters)"
    done
  done
} | sed -e 's/\r$//' >"${out}/probe.txt"

kctl "${dp}" -n "${AGENT_NS}" delete daemonset dlp-agent --ignore-not-found >/dev/null
kctl "${dp}" -n "${AGENT_NS}" wait --for=delete pod -l app=dlp-agent --timeout=60s >/dev/null 2>&1 || true
cat "${out}/probe.txt"

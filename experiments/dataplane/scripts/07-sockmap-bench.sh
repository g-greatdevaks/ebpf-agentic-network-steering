#!/usr/bin/env bash
# Optional experiment: socket-map (sockops + sk_msg redirect) bypass for the same-node hop,
# using the node agent of the open-source "ebpf-driven-dlp" project (edge-dlp-agent:0.13).
#
# Usage: 07-sockmap-bench.sh <baseline|cilium-kpr> [run-id]
#   the first argument selects the cluster (dp-baseline or dp-cilium) the agent runs in.
#
# Variants, alternated inside every repetition (order rotates with the repetition):
#   sockmap-none      no agent                                   (a)
#   sockmap-scan      agent, -mode=observe -redirect=false       (b) sk_msg program only
#   sockmap-redirect  agent, -mode=observe -redirect=true        (c) socket-map bypass
# In observe mode the sk_msg program still scans every byte against the rules, so
# (b) - (a) is the cost of the scan and (c) - (b) isolates the bypass.
#
# TARGET=service (default) sends to the ClusterIP, TARGET=pod to the server Pod IP.
# Same fortio settings and modes as 05-run-bench.sh. The agent's counters are read from its
# metrics endpoint before and after every block of measurements.
# Raw output: results/raw/<run-id>/<variant>/...
set -euo pipefail

# shellcheck source=experiments/dataplane/scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

dp="${1:?usage: 07-sockmap-bench.sh <baseline|cilium-kpr> [run-id]}"
RUN_ID="${2:-sockmap-$(date -u +%Y%m%dT%H%M%SZ)}"
TARGET="${TARGET:-service}"
REPS="${REPS:-3}"
DURATION="${DURATION:-15s}"
WARMUP="${WARMUP:-2s}"
CONNS="${CONNS:-8}"
KA_QPS="${KA_QPS:-4000}"
NC_QPS="${NC_QPS:-1500}"
PAYLOAD_BYTES="${PAYLOAD_BYTES:-64}"
AGENT_IMAGE="${AGENT_IMAGE:-edge-dlp-agent:0.13}"
AGENT_NS="dlp-system"
read -r -a MODES <<<"${MODES:-ka-fixed nc-fixed ka-max nc-max}"
read -r -a VARIANTS <<<"${VARIANTS:-sockmap-none sockmap-scan sockmap-redirect}"

out_root="${RESULTS_DIR}/raw/${RUN_ID}"
[[ ! -e "${out_root}" ]] || die "Run directory already exists: ${out_root} (pick another run-id)"
mkdir -p "${out_root}"

case "${TARGET}" in
  service) target_ip="$(service_ip "${dp}")" ;;
  pod) target_ip="$(pod_ip "${dp}" fortio-server)" ;;
  *) die "TARGET must be 'service' or 'pod'" ;;
esac

# The agent image only exists in the local image store; copy it into the kind node.
if ! node_exec "${dp}" crictl images 2>/dev/null | grep -q 'edge-dlp-agent'; then
  docker image inspect "${AGENT_IMAGE}" >/dev/null 2>&1 || die "Image ${AGENT_IMAGE} is not in the local image store."
  kind load docker-image "${AGENT_IMAGE}" --name "$(cluster_name "${dp}")" >/dev/null
fi

agent_pod_ip() {
  kctl "${dp}" -n "${AGENT_NS}" get pod -l app=dlp-agent -o jsonpath='{.items[0].status.podIP}'
}

set_variant() {
  # set_variant <variant>: bring the agent into the state the variant needs.
  local variant="$1" redirect
  case "${variant}" in
    sockmap-none)
      kctl "${dp}" -n "${AGENT_NS}" delete daemonset dlp-agent --ignore-not-found >/dev/null 2>&1 || true
      kctl "${dp}" -n "${AGENT_NS}" wait --for=delete pod -l app=dlp-agent --timeout=60s >/dev/null 2>&1 || true
      return 0
      ;;
    sockmap-scan) redirect=false ;;
    sockmap-redirect) redirect=true ;;
    *) die "unknown variant '${variant}'" ;;
  esac
  sed "s/__DLP_REDIRECT__/${redirect}/" "${DP_DIR}/manifests/sockmap-agent.yaml" |
    kctl "${dp}" apply -f - >/dev/null
  kctl "${dp}" -n "${AGENT_NS}" rollout status daemonset/dlp-agent --timeout=120s >/dev/null
  # The rollout is only complete once the Pod of the new revision is the only one left.
  for _ in $(seq 1 30); do
    [[ "$(kctl "${dp}" -n "${AGENT_NS}" get pod -l app=dlp-agent --no-headers 2>/dev/null | wc -l)" == "1" ]] && break
    sleep 1
  done
  kctl "${dp}" -n "${AGENT_NS}" logs daemonset/dlp-agent 2>/dev/null | grep -q "redirect=${redirect}" ||
    die "Agent log does not show redirect=${redirect}"
}

counters() {
  # counters <variant>: the agent's counters as "name value" lines (empty without agent).
  if [[ "$1" == sockmap-none ]]; then
    echo "no agent"
  else
    kctl "${dp}" -n "${BENCH_NS}" exec fortio-client -- \
      fortio curl -quiet "http://$(agent_pod_ip):9100/" 2>/dev/null | grep -E '^dlp_' || true
  fi
}

fortio_load() {
  local mode="$1" duration="$2" keepalive qps
  case "${mode}" in
    ka-fixed) keepalive=true qps="${KA_QPS}" ;;
    nc-fixed) keepalive=false qps="${NC_QPS}" ;;
    ka-max) keepalive=true qps=0 ;;
    nc-max) keepalive=false qps=0 ;;
    *) die "unknown mode '${mode}'" ;;
  esac
  kctl "${dp}" -n "${BENCH_NS}" exec fortio-client -- \
    fortio load -quiet -json - \
    -qps "${qps}" -c "${CONNS}" -t "${duration}" \
    -keepalive="${keepalive}" \
    -r 0.00001 -p 50,90,99,99.9 -timeout 5s \
    "http://${target_ip}:8080/echo?size=${PAYLOAD_BYTES}"
}

{
  printf 'run_id=%s\n' "${RUN_ID}"
  printf 'started_utc=%s\n' "$(date -u +%FT%TZ)"
  printf 'cluster=%s cluster_dataplane=%s target=%s target_ip=%s\n' "$(cluster_name "${dp}")" "${dp}" "${TARGET}" "${target_ip}"
  printf 'agent_image=%s\n' "${AGENT_IMAGE}"
  printf 'variants=%s\n' "${VARIANTS[*]}"
  printf 'modes=%s\n' "${MODES[*]}"
  printf 'reps=%s duration=%s warmup=%s conns=%s ka_qps=%s nc_qps=%s payload_bytes=%s\n' \
    "${REPS}" "${DURATION}" "${WARMUP}" "${CONNS}" "${KA_QPS}" "${NC_QPS}" "${PAYLOAD_BYTES}"
  printf 'kernel=%s cpus=%s\n' "$(uname -r | sed -E 's/-.*//')" "$(nproc)"
  printf 'loadavg_start=%s\n' "$(cut -d' ' -f1-3 /proc/loadavg)"
} >"${out_root}/run-info.txt"

nv="${#VARIANTS[@]}"
for rep in $(seq 1 "${REPS}"); do
  for i in $(seq 0 $((nv - 1))); do
    variant="${VARIANTS[$(((i + rep - 1) % nv))]}"
    mkdir -p "${out_root}/${variant}"
    set_variant "${variant}"
    sleep 3
    if [[ "${variant}" != sockmap-none ]]; then
      kctl "${dp}" -n "${AGENT_NS}" logs daemonset/dlp-agent 2>/dev/null |
        grep -E 'attached:|loaded and verified|WARNING' >"${out_root}/${variant}/rep${rep}-agent-log.txt" || true
    fi
    counters "${variant}" >"${out_root}/${variant}/rep${rep}-counters-before.txt"
    for mode in "${MODES[@]}"; do
      out="${out_root}/${variant}/${mode}-rep${rep}.json"
      log "rep=${rep} variant=${variant} mode=${mode}"
      fortio_load "${mode}" "${WARMUP}" >/dev/null 2>&1 || true
      fortio_load "${mode}" "${DURATION}" >"${out}" 2>"${out%.json}.log"
      printf '%s rep=%s variant=%s mode=%s file=%s loadavg1=%s\n' \
        "$(date -u +%FT%TZ)" "${rep}" "${variant}" "${mode}" "$(basename "${out}")" \
        "$(cut -d' ' -f1 /proc/loadavg)" >>"${out_root}/sockmap-sequence.log"
    done
    counters "${variant}" >"${out_root}/${variant}/rep${rep}-counters-after.txt"
  done
done

# Leave the cluster without the agent.
set_variant sockmap-none
printf 'finished_utc=%s\nloadavg_end=%s\n' "$(date -u +%FT%TZ)" "$(cut -d' ' -f1-3 /proc/loadavg)" \
  >>"${out_root}/run-info.txt"
log "Raw results in ${out_root}"

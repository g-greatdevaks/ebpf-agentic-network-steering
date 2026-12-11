#!/usr/bin/env bash
# Follow-up sweep, part B: socket-map (sockops + sk_msg redirect) bypass on top of Cilium
# socketLB, through the ClusterIP, with the edge-dlp-agent and a MINIMAL rule set
# (manifests/sockmap-agent-minrule.yaml).
#
# Usage: 11-sweep-sockmap.sh [run-id]        (cluster: dp-sweep, any Cilium profile active)
#
# Variants, rotated inside every repetition:
#   sockmap-none      no agent
#   sockmap-scan      agent -mode=observe -redirect=false   (sk_msg program runs, no bypass)
#   sockmap-redirect  agent -mode=observe -redirect=true    (socket-map bypass)
#
# CELLS selects what is measured in every variant block (default "b1 b3"):
#   b1     payload sweep: keep-alive, 8 connections, max rate, GET /echo?size=N, so the
#          RESPONSE (server -> client) carries the payload: 64 B ... 10 MiB
#   b1req  the same with the payload in the REQUEST (client -> server, POST, -payload-size)
#   b2     concurrency sweep at 1 KiB: 1, 8, 64 connections, keep-alive and new-connection
#   b3     streamed traffic (tools/stream.py): 2,000 frames of 64..256 bytes per stream on
#          one connection; "burst" = as fast as possible, "paced" = one frame every 200 us
#
# Path proof: the agent's counters are read before and after EVERY cell, and before every
# block a census of the guard's eBPF programs and sockhash maps in the kernel is written to
# bpf-guard-check.log (must be 0/0 in sockmap-none blocks).
# Raw output: results/raw/<run-id>/<variant>/<cell>-rep<N>.*
set -euo pipefail

export DP_CILIUM_CLUSTER="${DP_CILIUM_CLUSTER:-dp-sweep}"
# shellcheck source=experiments/dataplane/scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

dp=cilium
RUN_ID="${1:-sweep-sockmap-$(date -u +%Y%m%dT%H%M%SZ)}"
REPS="${REPS:-3}"
DUR_SMALL="${DUR_SMALL:-6s}"
DUR_LARGE="${DUR_LARGE:-5s}"
WARMUP="${WARMUP:-1s}"
AGENT_NS="dlp-system"
read -r -a CELLS <<<"${CELLS:-b1 b3}"
read -r -a VARIANTS <<<"${VARIANTS:-sockmap-none sockmap-scan sockmap-redirect}"

out_root="${RESULTS_DIR}/raw/${RUN_ID}"
[[ ! -e "${out_root}" ]] || die "Run directory already exists: ${out_root} (pick another run-id)"
mkdir -p "${out_root}"

svc="$(service_ip "${dp}")"
stream_svc="$(kctl "${dp}" -n "${BENCH_NS}" get svc stream-server -o jsonpath='{.spec.clusterIP}')"

census() {
  # Kernel-wide: programs named enroll_sockets / guard_prompt and maps of type sockhash.
  # shellcheck disable=SC2016
  cilium_exec "${dp}" sh -c '
    p=$(bpftool prog show 2>/dev/null | grep -c -E "name (enroll_sockets|guard_prompt) ")
    m=$(bpftool map show 2>/dev/null | grep -c ": sockhash ")
    echo "guard_programs=$p sockhash_maps=$m"' | tr -d '\r'
}

agent_pod_ip() {
  kctl "${dp}" -n "${AGENT_NS}" get pod -l app=dlp-agent -o jsonpath='{.items[0].status.podIP}'
}

set_variant() {
  local variant="$1" redirect
  case "${variant}" in
    sockmap-none)
      kctl "${dp}" -n "${AGENT_NS}" delete daemonset dlp-agent --ignore-not-found >/dev/null 2>&1 || true
      kctl "${dp}" -n "${AGENT_NS}" wait --for=delete pod -l app=dlp-agent --timeout=60s >/dev/null 2>&1 || true
      for _ in $(seq 1 30); do
        [[ "$(census)" == "guard_programs=0 sockhash_maps=0" ]] && break
        sleep 1
      done
      return 0
      ;;
    sockmap-scan) redirect=false ;;
    sockmap-redirect) redirect=true ;;
    *) die "unknown variant '${variant}'" ;;
  esac
  sed "s/__DLP_REDIRECT__/${redirect}/" "${DP_DIR}/manifests/sockmap-agent-minrule.yaml" |
    kctl "${dp}" apply -f - >/dev/null
  kctl "${dp}" -n "${AGENT_NS}" rollout status daemonset/dlp-agent --timeout=120s >/dev/null
  for _ in $(seq 1 30); do
    [[ "$(kctl "${dp}" -n "${AGENT_NS}" get pod -l app=dlp-agent --no-headers 2>/dev/null | wc -l)" == "1" ]] && break
    sleep 1
  done
  kctl "${dp}" -n "${AGENT_NS}" logs daemonset/dlp-agent 2>/dev/null | grep -q "redirect=${redirect}" ||
    die "Agent log does not show redirect=${redirect}"
}

counters() {
  if [[ "${variant}" == sockmap-none ]]; then
    echo "no agent"
  else
    kctl "${dp}" -n "${BENCH_NS}" exec fortio-client -- \
      fortio curl -quiet "http://${agent_ip}:9100/" 2>/dev/null | grep -E '^dlp_' | tr -d '\r' | tr '\n' ' ' || true
    echo
  fi
}

note() {
  printf '%s rep=%s variant=%s cell=%s loadavg1=%s\n' "$(date -u +%FT%TZ)" "${rep}" "${variant}" "$1" \
    "$(cut -d' ' -f1 /proc/loadavg)" >>"${out_root}/sweep-sequence.log"
}

fortio_cell() {
  # fortio_cell <cell> <connections> <keepalive> <duration> <url> [extra fortio flags...]
  local cell="$1" conns="$2" keepalive="$3" duration="$4" url="$5"
  shift 5
  local out="${vdir}/${cell}-rep${rep}.json"
  local cmd=(fortio load -quiet -json - -qps 0 -c "${conns}" -keepalive="${keepalive}"
    -r 0.00001 -p 50,90,99,99.9 -timeout 30s "$@")
  log "rep=${rep} variant=${variant} cell=${cell}"
  kctl "${dp}" -n "${BENCH_NS}" exec fortio-client -- "${cmd[@]}" -t "${WARMUP}" "${url}" >/dev/null 2>&1 || true
  { printf 'before: '; counters; } >"${out%.json}.counters.txt"
  kctl "${dp}" -n "${BENCH_NS}" exec fortio-client -- "${cmd[@]}" -t "${duration}" "${url}" \
    >"${out}" 2>"${out%.json}.log"
  { printf 'after:  '; counters; } >>"${out%.json}.counters.txt"
  note "${cell}"
}

stream_cell() {
  # stream_cell <cell> <streams> <chunks> <interval_us>
  local cell="$1" out="${vdir}/$1-rep${rep}.stream.json"
  log "rep=${rep} variant=${variant} cell=${cell}"
  { printf 'before: '; counters; } >"${out%.stream.json}.counters.txt"
  kctl "${dp}" -n "${BENCH_NS}" exec stream-client -- \
    python3 /app/stream.py client "${stream_svc}" 8080 "$2" "$3" "$4" >"${out}"
  { printf 'after:  '; counters; } >>"${out%.stream.json}.counters.txt"
  note "${cell}"
}

run_cells() {
  local group
  for group in "${CELLS[@]}"; do
    case "${group}" in
      b1)
        local big=(-httpbufferkb 10304)
        fortio_cell b1-resp-1-64B 8 true "${DUR_SMALL}" "http://${svc}:8080/echo?size=64" "${big[@]}"
        fortio_cell b1-resp-2-1KiB 8 true "${DUR_SMALL}" "http://${svc}:8080/echo?size=1024" "${big[@]}"
        fortio_cell b1-resp-3-16KiB 8 true "${DUR_SMALL}" "http://${svc}:8080/echo?size=16384" "${big[@]}"
        fortio_cell b1-resp-4-128KiB 8 true "${DUR_SMALL}" "http://${svc}:8080/echo?size=131072" "${big[@]}"
        fortio_cell b1-resp-5-256KiB 8 true "${DUR_SMALL}" "http://${svc}:8080/echo?size=262144" "${big[@]}"
        fortio_cell b1-resp-6-1MiB 8 true "${DUR_LARGE}" "http://${svc}:8080/echo?size=1048576" "${big[@]}"
        fortio_cell b1-resp-7-5MiB 8 true "${DUR_LARGE}" "http://${svc}:8080/echo?size=5242880" "${big[@]}"
        fortio_cell b1-resp-8-10MiB 8 true "${DUR_LARGE}" "http://${svc}:8080/echo?size=10485760" "${big[@]}"
        ;;
      b1req)
        local req=(-maxpayloadsizekb 16384)
        fortio_cell b1-req-3-16KiB 8 true "${DUR_SMALL}" "http://${svc}:8080/echo?size=64" "${req[@]}" -payload-size 16384
        fortio_cell b1-req-6-1MiB 8 true "${DUR_LARGE}" "http://${svc}:8080/echo?size=64" "${req[@]}" -payload-size 1048576
        fortio_cell b1-req-8-10MiB 8 true "${DUR_LARGE}" "http://${svc}:8080/echo?size=64" "${req[@]}" -payload-size 10485760
        ;;
      b2)
        fortio_cell b2-1KiB-c01-ka 1 true "${DUR_SMALL}" "http://${svc}:8080/echo?size=1024"
        fortio_cell b2-1KiB-c01-nc 1 false "${DUR_SMALL}" "http://${svc}:8080/echo?size=1024"
        fortio_cell b2-1KiB-c08-ka 8 true "${DUR_SMALL}" "http://${svc}:8080/echo?size=1024"
        fortio_cell b2-1KiB-c08-nc 8 false "${DUR_SMALL}" "http://${svc}:8080/echo?size=1024"
        fortio_cell b2-1KiB-c64-ka 64 true "${DUR_SMALL}" "http://${svc}:8080/echo?size=1024"
        fortio_cell b2-1KiB-c64-nc 64 false "${DUR_SMALL}" "http://${svc}:8080/echo?size=1024"
        ;;
      b3)
        stream_cell b3-stream-burst 100 2000 0
        stream_cell b3-stream-paced 8 2000 200
        ;;
      *) die "unknown cell group '${group}'" ;;
    esac
  done
}

{
  printf 'run_id=%s\nstarted_utc=%s\n' "${RUN_ID}" "$(date -u +%FT%TZ)"
  printf 'cluster=%s fortio_service=%s stream_service=%s\n' "$(cluster_name "${dp}")" "${svc}" "${stream_svc}"
  printf 'cells=%s variants=%s reps=%s\n' "${CELLS[*]}" "${VARIANTS[*]}" "${REPS}"
  printf 'dur_small=%s dur_large=%s warmup=%s rate=max(-qps 0)\n' "${DUR_SMALL}" "${DUR_LARGE}" "${WARMUP}"
  printf 'agent_image=edge-dlp-agent:0.13 rules=NoMatch:~~~ mode=observe stats=false\n'
  printf 'kernel=%s cpus=%s loadavg_start=%s\n' "$(uname -r | sed -E 's/-.*//')" "$(nproc)" "$(cut -d' ' -f1-3 /proc/loadavg)"
  cilium_exec "${dp}" cilium-dbg status | grep -E '^(KubeProxyReplacement|Routing|Masquerading|Device Mode|Hubble):' | tr -d '\r'
} >"${out_root}/run-info.txt"

nv="${#VARIANTS[@]}"
for rep in $(seq 1 "${REPS}"); do
  for i in $(seq 0 $((nv - 1))); do
    variant="${VARIANTS[$(((i + rep - 1) % nv))]}"
    vdir="${out_root}/${variant}"
    mkdir -p "${vdir}"
    set_variant "${variant}"
    sleep 2
    agent_ip=""
    expected="absent"
    if [[ "${variant}" != sockmap-none ]]; then
      agent_ip="$(agent_pod_ip)"
      expected="present"
      kctl "${dp}" -n "${AGENT_NS}" logs daemonset/dlp-agent 2>/dev/null |
        grep -E 'attached:|loaded and verified|WARNING|rules: loaded' >"${vdir}/rep${rep}-agent-log.txt" || true
    fi
    printf '%s rep=%s variant=%s expected=%s %s\n' "$(date -u +%FT%TZ)" "${rep}" "${variant}" "${expected}" "$(census)" \
      >>"${out_root}/bpf-guard-check.log"
    run_cells
  done
done

variant=sockmap-none
set_variant sockmap-none
printf '%s end-of-run expected=absent %s\n' "$(date -u +%FT%TZ)" "$(census)" >>"${out_root}/bpf-guard-check.log"
printf 'finished_utc=%s loadavg_end=%s\n' "$(date -u +%FT%TZ)" "$(cut -d' ' -f1-3 /proc/loadavg)" >>"${out_root}/run-info.txt"
log "Raw results in ${out_root}"

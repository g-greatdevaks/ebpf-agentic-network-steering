#!/usr/bin/env bash
# Run the fortio load tests, alternating between dataplanes.
#
# Usage: 05-run-bench.sh [run-id]
#
# Layout of one run (REPS repetitions):
#   for every repetition:
#     for every Cilium profile (order flips with the repetition number):
#       switch dp-cilium to that profile and record `cilium-dbg status` + the host-routing
#       flag of the loaded endpoint programs                      -> one "phase"
#       for every mode:
#         measure baseline and the Cilium profile back to back (order flips with every
#         mode and phase)
#
# So every Cilium profile is measured REPS times and the baseline 2 x REPS times, each
# baseline measurement directly next to a Cilium measurement of the same mode. The two
# Cilium profiles cannot run at the same moment because they share the cluster dp-cilium.
#
# Modes (all: client Pod -> ClusterIP Service -> server Pod on the same Node):
#   ka-fixed  keep-alive connections, fixed request rate KA_QPS
#   nc-fixed  new TCP connection per request, fixed request rate NC_QPS
#   ka-max    keep-alive connections, as fast as possible (-qps 0)
#   nc-max    new TCP connection per request, as fast as possible (-qps 0)
#
# Raw fortio JSON goes to results/raw/<run-id>/<dataplane>/<mode>-rep<N>.json.
set -euo pipefail

# shellcheck source=experiments/dataplane/scripts/lib.sh
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"

RUN_ID="${1:-$(date -u +%Y%m%dT%H%M%SZ)}"
REPS="${REPS:-4}"
DURATION="${DURATION:-15s}"
WARMUP="${WARMUP:-2s}"
CONNS="${CONNS:-8}"
KA_QPS="${KA_QPS:-4000}"
NC_QPS="${NC_QPS:-1500}"
PAYLOAD_BYTES="${PAYLOAD_BYTES:-64}"
read -r -a MODES <<<"${MODES:-ka-fixed nc-fixed ka-max nc-max}"

out_root="${RESULTS_DIR}/raw/${RUN_ID}"
[[ ! -e "${out_root}" ]] || die "Run directory already exists: ${out_root} (pick another run-id)"
mkdir -p "${out_root}"

fortio_load() {
  # fortio_load <dataplane> <mode> <duration>: JSON on stdout, fortio log on stderr.
  local dp="$1" mode="$2" duration="$3"
  local keepalive qps
  case "${mode}" in
    ka-fixed) keepalive=true qps="${KA_QPS}" ;;
    nc-fixed) keepalive=false qps="${NC_QPS}" ;;
    ka-max) keepalive=true qps=0 ;;
    nc-max) keepalive=false qps=0 ;;
    *) die "unknown mode '${mode}'" ;;
  esac
  local svc
  svc="$(service_ip "${dp}")"
  kctl "${dp}" -n "${BENCH_NS}" exec fortio-client -- \
    fortio load -quiet -json - \
    -qps "${qps}" -c "${CONNS}" -t "${duration}" \
    -keepalive="${keepalive}" \
    -r 0.00001 -p 50,90,99,99.9 -timeout 5s \
    "http://${svc}:8080/echo?size=${PAYLOAD_BYTES}"
}

measure() {
  # measure <dataplane> <mode> <rep-number-for-file-name> <label>
  local dp="$1" mode="$2" rep="$3" label="$4"
  mkdir -p "${out_root}/${dp}"
  local out="${out_root}/${dp}/${mode}-rep${rep}.json"
  log "${label} mode=${mode} dataplane=${dp} -> $(basename "${out}")"
  fortio_load "${dp}" "${mode}" "${WARMUP}" >/dev/null 2>&1 || true
  fortio_load "${dp}" "${mode}" "${DURATION}" >"${out}" 2>"${out%.json}.log"
  printf '%s %s mode=%s dataplane=%s file=%s loadavg1=%s\n' \
    "$(date -u +%FT%TZ)" "${label}" "${mode}" "${dp}" "$(basename "${out}")" \
    "$(cut -d' ' -f1 /proc/loadavg)" >>"${out_root}/sequence.log"
}

record_cilium_state() {
  # record_cilium_state <profile> <file>: proof of the active profile for this phase.
  local profile="$1" file="$2"
  {
    printf 'recorded_utc=%s profile=%s\n' "$(date -u +%FT%TZ)" "${profile}"
    cilium_exec "${profile}" cilium-dbg status --verbose |
      grep -E '^(KubeProxyReplacement|Cilium|Routing|Attach Mode|Device Mode|Masquerading):|^  (Socket LB|Socket LB Coverage):'
    kctl "${profile}" -n kube-system get configmap cilium-config \
      -o jsonpath='monitor-aggregation={.data.monitor-aggregation}{"\n"}'
    endpoint_flags "${profile}"
  } | sed -e 's/\r$//' >"${file}"
}

{
  printf 'run_id=%s\n' "${RUN_ID}"
  printf 'started_utc=%s\n' "$(date -u +%FT%TZ)"
  printf 'cilium_profiles=%s\n' "${CILIUM_PROFILES[*]}"
  printf 'modes=%s\n' "${MODES[*]}"
  printf 'reps=%s duration=%s warmup=%s conns=%s ka_qps=%s nc_qps=%s payload_bytes=%s\n' \
    "${REPS}" "${DURATION}" "${WARMUP}" "${CONNS}" "${KA_QPS}" "${NC_QPS}" "${PAYLOAD_BYTES}"
  printf 'kernel=%s cpus=%s\n' "$(uname -r | sed -E 's/-.*//')" "$(nproc)"
  printf 'loadavg_start=%s\n' "$(cut -d' ' -f1-3 /proc/loadavg)"
} >"${out_root}/run-info.txt"

np="${#CILIUM_PROFILES[@]}"
phase=0
stopped=0
for rep in $(seq 1 "${REPS}"); do
  for i in $(seq 0 $((np - 1))); do
    # A file named STOP in the run directory ends the run cleanly before the next phase.
    if [[ -e "${out_root}/STOP" ]]; then
      log "STOP file found; ending the run after phase ${phase}."
      printf 'stopped_after_phase=%s\n' "${phase}" >>"${out_root}/run-info.txt"
      stopped=1
      break 2
    fi
    # Flip the profile order with the repetition number.
    profile="${CILIUM_PROFILES[$(((i + rep - 1) % np))]}"
    phase=$((phase + 1))
    label="phase=${phase} rep=${rep} profile=${profile}"

    "${DP_DIR}/scripts/02-install-cilium.sh" "${profile}"
    mkdir -p "${out_root}/${profile}"
    record_cilium_state "${profile}" "${out_root}/${profile}/phase${phase}-rep${rep}-cilium-state.txt"
    # 02-install-cilium.sh already waited for the endpoint programs of this profile; check
    # that what was just recorded matches (no program with the other value), then settle.
    state_file="${out_root}/${profile}/phase${phase}-rep${rep}-cilium-state.txt"
    want="$(expected_host_routing "${profile}")"
    grep -q "\"__config_enable_bpf_host_routing\": ${want}" "${state_file}" ||
      die "Endpoint programs do not match profile ${profile}"
    if grep '__config_enable_bpf_host_routing' "${state_file}" | grep -q -v ": ${want}"; then
      die "Some endpoint programs still carry the other profile's host-routing flag"
    fi
    sleep 5
    kctl "${profile}" -n "${BENCH_NS}" exec fortio-client -- \
      fortio curl -quiet "http://$(service_ip "${profile}"):8080/echo?size=16" >/dev/null 2>&1 ||
      die "Service not reachable after switching to ${profile}"

    m=0
    for mode in "${MODES[@]}"; do
      m=$((m + 1))
      if (((phase + m) % 2 == 0)); then
        measure baseline "${mode}" "${phase}" "${label}"
        measure "${profile}" "${mode}" "${rep}" "${label}"
      else
        measure "${profile}" "${mode}" "${rep}" "${label}"
        measure baseline "${mode}" "${phase}" "${label}"
      fi
    done
  done
done

printf 'finished_utc=%s stopped_early=%s\nloadavg_end=%s\n' "$(date -u +%FT%TZ)" "${stopped}" "$(cut -d' ' -f1-3 /proc/loadavg)" \
  >>"${out_root}/run-info.txt"
log "Raw results in ${out_root}"
